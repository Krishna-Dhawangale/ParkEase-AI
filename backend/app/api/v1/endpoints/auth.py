from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.core.database import get_db
from app.core.security import SlidingWindowRateLimiter
from app.schemas.user import FirebaseLoginRequest, RefreshTokenRequest, TokenResponse
from app.services.auth_service import AuthService

router = APIRouter()
auth_ip_limiter = SlidingWindowRateLimiter(
    max_requests=settings.AUTH_RATE_LIMIT_MAX_REQUESTS,
    window_seconds=60,
)


def _check_auth_rate_limit(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    if not auth_ip_limiter.check_and_record(ip):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many authentication attempts. Try again shortly.",
        )


@router.post("/firebase-login", response_model=TokenResponse)
async def firebase_login(
    payload: FirebaseLoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    _check_auth_rate_limit(request)
    service = AuthService(db)
    return await service.authenticate_firebase_token(
        id_token=payload.id_token,
        default_role=payload.role or "CUSTOMER",
        tenant_id=payload.tenant_id,
        first_name=payload.first_name,
        last_name=payload.last_name,
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(
    payload: RefreshTokenRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    _check_auth_rate_limit(request)
    service = AuthService(db)
    return await service.refresh_access_token(payload.refresh_token)
