from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.middleware.trustedhost import TrustedHostMiddleware
from contextlib import asynccontextmanager
import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import engine, Base, AsyncSessionLocal, get_db
from app.api.deps import get_current_user, ApiResponse
from app.api.v1.endpoints import auth, facilities, ws, tenants, users, bookings, slots, vehicles, payments, iot
from app.ml.overstay_forecaster import retrain_from_real_bookings
from app.models.user import User
from app.repositories.booking_repository import BookingRepository
from app.services.vision_twin_provider import cleanup_old_thumbnails, vision_twin_provider
from app.services.websocket_manager import manager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


async def run_stale_cleanup_once() -> int:
    """Execute one stale-booking cleanup sweep in an isolated DB session."""
    async with AsyncSessionLocal() as db:
        repo = BookingRepository(db)
        cleaned = await repo.cleanup_stale()
        await db.commit()
        if cleaned > 0:
            logger.info(f"TTL cleanup: {cleaned} stale bookings processed")
        return cleaned


async def _ttl_cleanup_loop(interval_seconds: int) -> None:
    """Periodic asyncio loop running BookingRepository.cleanup_stale() every 60s."""
    while True:
        try:
            await asyncio.sleep(interval_seconds)
            await run_stale_cleanup_once()
        except asyncio.CancelledError:
            logger.info("TTL cleanup loop cancelled cleanly.")
            raise
        except Exception as exc:
            logger.warning(f"Periodic TTL cleanup error: {exc}")


is_prod = settings.ENV.lower() in ("production", "prod")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: in dev/test keep create_all convenience; in production Alembic owns DDL migrations.
    if not is_prod:
        logger.info("Initializing database tables (non-production mode)...")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        logger.info("Database tables initialized successfully.")

    # Startup cleanup: expire stale PENDING_PAYMENT holds and auto-complete past bookings
    try:
        await run_stale_cleanup_once()
    except Exception as e:
        logger.warning(f"Startup cleanup skipped: {e}")

    # Periodic 60s TTL cleanup background loop
    cleanup_task = asyncio.create_task(
        _ttl_cleanup_loop(settings.BOOKING_CLEANUP_INTERVAL_SECONDS)
    )

    try:
        removed_thumbs = cleanup_old_thumbnails()
        if removed_thumbs > 0:
            logger.info(f"Vision cleanup: deleted {removed_thumbs} expired thumbnails")
    except Exception as exc:
        logger.warning(f"Vision thumbnail cleanup skipped: {exc}")

    try:
        yield
    finally:
        await vision_twin_provider.stop_all()
        await manager.close_all()
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass
        logger.info("Shutting down database engine...")
        await engine.dispose()


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    debug=False if is_prod else settings.DEBUG,
    docs_url=None if is_prod else "/docs",
    redoc_url=None if is_prod else "/redoc",
    openapi_url=None if is_prod else f"{settings.API_V1_STR}/openapi.json",
    lifespan=lifespan,
)

# Trusted hosts, GZip compression & strict CORS allow-list
app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.ALLOWED_HOSTS)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Device-Key", "X-Razorpay-Signature"],
    expose_headers=["X-Request-ID"],
)


@app.middleware("http")
async def security_and_size_middleware(request: Request, call_next):
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > settings.MAX_REQUEST_BODY_BYTES:
        return JSONResponse(
            status_code=413,
            content={"success": False, "message": "Request payload too large", "data": None},
        )

    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(self), geolocation=(self), microphone=()")
    if not request.url.path.startswith(("/docs", "/redoc")):
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'",
        )
    if is_prod or request.url.scheme == "https":
        response.headers.setdefault(
            "Strict-Transport-Security",
            "max-age=31536000; includeSubDomains",
        )
    return response


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled error on {request.method} {request.url.path}: {type(exc).__name__}")
    return JSONResponse(
        status_code=500,
        content={"success": False, "message": "Internal server error", "data": None},
    )

# Include Routers
app.include_router(auth.router, prefix=f"{settings.API_V1_STR}/auth", tags=["Authentication"])
app.include_router(facilities.router, prefix=f"{settings.API_V1_STR}/facilities", tags=["Facilities"])
app.include_router(tenants.router, prefix=f"{settings.API_V1_STR}/tenants", tags=["Tenants"])
app.include_router(users.router, prefix=f"{settings.API_V1_STR}/users", tags=["Users"])
app.include_router(bookings.router, prefix=f"{settings.API_V1_STR}/bookings", tags=["Bookings"])
app.include_router(slots.router, prefix=f"{settings.API_V1_STR}/slots", tags=["Slots"])
app.include_router(vehicles.router, prefix=f"{settings.API_V1_STR}/vehicles", tags=["Vehicles"])
app.include_router(payments.router, prefix=f"{settings.API_V1_STR}/payments", tags=["Payments"])
app.include_router(iot.router, prefix=f"{settings.API_V1_STR}/iot", tags=["IoT Prototype"])
app.include_router(ws.router, tags=["WebSockets"])


@app.post("/admin/ml/retrain", tags=["Engine 03 ML"])
@app.post(f"{settings.API_V1_STR}/admin/ml/retrain", tags=["Engine 03 ML"])
async def retrain_overstay_model(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Engine 03 Retrain Hook: rebuilds LightGBM classifier + quantile regressor + conformal
    calibrator from completed real bookings when >= 500 rows exist; otherwise retains synthetic model.
    """
    allowed = {"CLIENT_OWNER", "CLIENT_ADMIN", "PARKING_MANAGER", "SUPER_ADMIN"}
    if str(current_user.role) not in allowed:
        raise HTTPException(status_code=403, detail="Admin role required to retrain ML model")
    result = await retrain_from_real_bookings(db)
    return ApiResponse.ok(data=result, message=result.get("message", "ML retrain completed"))


@app.get("/health", tags=["Health Check"])
async def health_check(db: AsyncSession = Depends(get_db)):
    try:
        await db.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse(
            status_code=503,
            content={"status": "unhealthy", "project": settings.PROJECT_NAME, "version": settings.VERSION},
        )
    return {"status": "healthy", "project": settings.PROJECT_NAME, "version": settings.VERSION}
