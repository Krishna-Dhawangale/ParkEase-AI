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


async def get_current_user_id(token: str = Depends(oauth2_scheme)) -> str:
    """
    Decode Bearer token (ParkEase JWT or Firebase ID token) and return the authenticated User ID.
    """
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_access_token(token)
    if payload and "sub" in payload:
        return payload["sub"]

    # Fallback: check if the client passed a Firebase ID token
    from app.core.firebase import verify_firebase_id_token_async
    fb_decoded = await verify_firebase_id_token_async(token)
    if fb_decoded and (fb_decoded.get("uid") or fb_decoded.get("sub")):
        return fb_decoded.get("uid") or fb_decoded.get("sub")

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

async def get_current_user(
    token: Optional[str] = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    Decode Bearer token (ParkEase JWT or Firebase ID token) and return the authenticated User.
    If the user exists in JWT/Firebase but not yet in PostgreSQL, auto-provisions the User record.
    """
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = None
    email = None
    role = "CUSTOMER"
    first_name = "User"
    last_name = ""

    payload = decode_access_token(token)
    if payload and "sub" in payload:
        user_id = payload["sub"]
        email = payload.get("email", f"{user_id}@parkease.com")
        role = payload.get("role", "CUSTOMER")
        first_name = payload.get("first_name", "User")
        last_name = payload.get("last_name", "")
    else:
        # Fallback: verify as Firebase ID token directly
        from app.core.firebase import verify_firebase_id_token_async
        fb_decoded = await verify_firebase_id_token_async(token)
        if fb_decoded and (fb_decoded.get("uid") or fb_decoded.get("sub")):
            user_id = fb_decoded.get("uid") or fb_decoded.get("sub")
            email = fb_decoded.get("email") or f"{user_id}@parkease.ai"
            name = fb_decoded.get("name") or "User"
            name_parts = name.split(" ")
            first_name = name_parts[0] if name_parts else "User"
            last_name = " ".join(name_parts[1:]) if len(name_parts) > 1 else ""
            if email == "admin.parkease.ai@gmail.com":
                role = "SUPER_ADMIN"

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
        user = await repo.get_by_email(email)
        if not user:
            # Auto-provision user record in PostgreSQL for logged-in user
            user = User(
                id=user_id,
                email=email,
                role=role,
                first_name=first_name,
                last_name=last_name,
                is_email_verified=True,
                profile_setup_complete=True,
            )
            db.add(user)
            await db.flush()
            logger.info(f"UserAutoProvisioned: id={user_id} email={email}")

    return user

def require_role(role: str):
    async def role_checker(user: User = Depends(get_current_user)) -> User:
        if user.role != role:
            raise HTTPException(status_code=403, detail="Not enough permissions")
        return user
    return role_checker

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
