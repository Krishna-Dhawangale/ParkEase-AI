"""
ParkEase AI — API Dependencies & Response Envelope
Shared across all protected endpoints.
Auto-provisions User record in PostgreSQL on first JWT authentication.
"""
from typing import Any, Optional
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
import logging

from app.core.database import get_db
from app.core.security import decode_access_token
from app.models.user import User

logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/firebase-login", auto_error=False)


async def get_current_user_id(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> str:
    """
    Decode Bearer token (ParkEase JWT or Firebase ID token) and verify user is active.
    """
    user = await get_current_user(token=token, db=db)
    return user.id

async def get_current_user(
    token: Optional[str] = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    Decode Bearer token (ParkEase JWT or Firebase ID token) and return the active User.
    Auto-provisions CUSTOMER record in PostgreSQL only after verified token checks.
    """
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = None
    email = None
    email_verified = False
    first_name = "User"
    last_name = ""

    payload = decode_access_token(token)
    if payload and "sub" in payload:
        user_id = payload["sub"]
        email = payload.get("email", f"{user_id}@parkease.com")
        email_verified = True
        first_name = payload.get("first_name", "User")
        last_name = payload.get("last_name", "")
    else:
        # Fallback: verify as Firebase ID token directly
        from app.core.firebase import verify_firebase_id_token_async
        fb_decoded = await verify_firebase_id_token_async(token)
        if fb_decoded and (fb_decoded.get("uid") or fb_decoded.get("sub")):
            user_id = fb_decoded.get("uid") or fb_decoded.get("sub")
            email = fb_decoded.get("email") or f"{user_id}@parkease.ai"
            email_verified = bool(fb_decoded.get("email_verified", False))
            name = fb_decoded.get("name") or "User"
            name_parts = name.split(" ")
            first_name = name_parts[0] if name_parts else "User"
            last_name = " ".join(name_parts[1:]) if len(name_parts) > 1 else ""

    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = await db.get(User, user_id)
    if not user:
        from app.repositories.user_repository import UserRepository
        repo = UserRepository(db)
        if email_verified and email:
            user = await repo.get_by_email(email)
        if not user:
            # Auto-provision non-privileged CUSTOMER record (roles must never come from unverified fallback)
            user = User(
                id=user_id,
                email=email,
                role="CUSTOMER",
                first_name=first_name,
                last_name=last_name,
                is_email_verified=email_verified,
                profile_setup_complete=True,
            )
            db.add(user)
            await db.flush()
            logger.info(f"UserAutoProvisioned: id={user_id}")

    if str(getattr(user, "account_status", "ACTIVE")).upper() == "DISABLED":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled",
        )

    return user

async def get_optional_current_user(
    token: Optional[str] = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> Optional[User]:
    """
    Like get_current_user, but returns None instead of raising 401 when no
    valid token is supplied. Used by /verify-qr so public scanners still work.
    """
    if not token:
        return None
    try:
        return await get_current_user(token=token, db=db)
    except HTTPException:
        return None

def require_role(role: str):
    async def role_checker(user: User = Depends(get_current_user)) -> User:
        if user.role != role:
            raise HTTPException(status_code=403, detail="Not enough permissions")
        return user
    return role_checker


def require_roles(*roles: str):
    allowed = set(roles)

    async def roles_checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(status_code=403, detail="Not enough permissions")
        return user

    return roles_checker


STAFF_ROLES = {
    "CLIENT_OWNER",
    "CLIENT_ADMIN",
    "PARKING_MANAGER",
    "SECURITY_GUARD",
    "CASHIER",
    "ATTENDANT",
    "SUPER_ADMIN",
}


def require_tenant_facility_access(facility, user: User) -> None:
    """Enforce facility staff role AND owning tenant isolation (SUPER_ADMIN exempt)."""
    if str(user.role) == "SUPER_ADMIN":
        return
    if str(user.role) not in STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Admin or facility staff role required")
    if not getattr(user, "tenant_id", None) or str(user.tenant_id) != str(facility.tenant_id):
        raise HTTPException(status_code=403, detail="Facility belongs to a different organization")

# ---------------------------------------------------------------------------
# Standardized API Response Envelope
# ---------------------------------------------------------------------------

class ApiResponse(BaseModel):
    """
    All endpoints return this envelope:
      { "success": true, "message": "...", "data": { ... } }
    """
    success: bool
    message: str
    data: Any = None

    @staticmethod
    def ok(data: Any = None, message: str = "Success") -> dict:
        return {"success": True, "message": message, "data": data}

    @staticmethod
    def created(data: Any = None, message: str = "Created") -> dict:
        return {"success": True, "message": message, "data": data}

    @staticmethod
    def error(message: str = "Error", data: Any = None) -> dict:
        return {"success": False, "message": message, "data": data}
