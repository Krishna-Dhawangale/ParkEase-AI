from sqlalchemy.ext.asyncio import AsyncSession
from app.repositories.user_repository import UserRepository
from app.models.user import User
from app.core.config import settings
from app.core.security import (
    consume_refresh_jti,
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
)
from app.core.firebase import verify_firebase_id_token_async
from fastapi import HTTPException, status
from typing import Dict, Any
import logging

logger = logging.getLogger(__name__)


def _serialize_user(user: User) -> Dict[str, Any]:
    return {
        "id": user.id,
        "uid": user.id,
        "email": user.email,
        "role": user.role,
        "firstName": user.first_name or "",
        "lastName": user.last_name or "",
        "tenantId": user.tenant_id,
        "isEmailVerified": user.is_email_verified,
        "accountStatus": user.account_status,
        "requiresPasswordChange": user.requires_password_change or False,
        "profileSetupComplete": user.profile_setup_complete or False,
        "onboardingStatus": user.onboarding_status or "ACCOUNT_CREATED",
        "createdAt": user.created_at.isoformat() if user.created_at else "",
    }


class AuthService:
    def __init__(self, db: AsyncSession):
        self.user_repo = UserRepository(db)

    def _issue_token_pair(self, user: User) -> Dict[str, Any]:
        claims = {"email": user.email, "role": user.role, "tenant_id": user.tenant_id}
        access_token = create_access_token(subject=user.id, claims=claims)
        refresh_token = create_refresh_token(subject=user.id, claims={"role": user.role})
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            "user": _serialize_user(user),
        }

    async def authenticate_firebase_token(
        self,
        id_token: str,
        default_role: str = "CUSTOMER",
        tenant_id: str = None,
        first_name: str = None,
        last_name: str = None,
    ) -> Dict[str, Any]:
        # Step 1: Verify token via Firebase Admin or JWKS
        logger.info("authenticate_firebase_token called")
        decoded = await verify_firebase_id_token_async(id_token)
        if not decoded:
            logger.warning("Firebase token verification rejected")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired Firebase ID token",
            )

        uid = decoded.get("uid")
        email = decoded.get("email") or f"{uid}@parkease.ai"
        email_verified = bool(decoded.get("email_verified", False))

        # Step 2: Check if user exists in PostgreSQL (only match by email if verified!)
        user = await self.user_repo.get_by_id(uid)
        if not user and email_verified and decoded.get("email"):
            user = await self.user_repo.get_by_email(email)

        full_name = decoded.get("name") or ""
        resolved_first = (first_name or "").strip() or (full_name.split(" ")[0] if full_name else "")
        resolved_last = (last_name or "").strip() or (" ".join(full_name.split(" ")[1:]) if full_name else "")

        if not user:
            requested_role = (default_role or "CUSTOMER").strip().upper()
            if requested_role not in {"CUSTOMER", "CLIENT_OWNER", "OWNER"}:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Self-registration is restricted to standard user roles",
                )

            user = User(
                id=uid,
                email=email,
                role=requested_role,
                first_name=resolved_first or (email.split("@")[0] if email else "User"),
                last_name=resolved_last,
                is_email_verified=email_verified,
                account_status="ACTIVE",
                tenant_id=tenant_id if requested_role in {"CLIENT_OWNER", "OWNER"} else None,
            )
            user = await self.user_repo.create(user)
            await self.user_repo.db.commit()
            await self.user_repo.db.refresh(user)
        elif (
            (first_name and first_name.strip())
            or (
                user.first_name == "Super"
                and user.last_name == "Admin"
                and user.role != "SUPER_ADMIN"
                and resolved_first
            )
        ):
            user.first_name = resolved_first
            user.last_name = resolved_last
            await self.user_repo.db.commit()
            await self.user_repo.db.refresh(user)

        if user.account_status == "DISABLED":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your account has been disabled by the Super Admin.",
            )

        # Step 3: Issue 30-min access JWT + refresh JWT
        return self._issue_token_pair(user)

    async def refresh_access_token(self, refresh_token: str) -> Dict[str, Any]:
        """Validate refresh token (single-use JTI) and rotate access + refresh token pair."""
        payload = decode_refresh_token(refresh_token)
        if not payload or "sub" not in payload or not consume_refresh_jti(payload.get("jti"), payload.get("exp")):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired refresh token",
            )

        user = await self.user_repo.get_by_id(payload["sub"])
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found",
            )

        if user.account_status == "DISABLED":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your account has been disabled by the Super Admin.",
            )

        return self._issue_token_pair(user)
