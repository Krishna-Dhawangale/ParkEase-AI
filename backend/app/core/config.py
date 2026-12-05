from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import field_validator
from typing import List, Optional, Union
import os
from dotenv import load_dotenv

# Load root .env file
load_dotenv(os.path.abspath(os.path.join(os.path.dirname(__file__), "../../.env")))

class Settings(BaseSettings):
    PROJECT_NAME: str = "ParkEase AI Backend API"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"

    # Database & Redis
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL", 
        "postgresql+asyncpg://postgres:ParkEaseAI@localhost:5432/parkease_ai"
    )
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")

    # Environment
    ENV: str = os.getenv("ENV", "development")
    DEBUG: bool = os.getenv("DEBUG", "false").lower() == "true"

    # JWT & Auth
    SECRET_KEY: str = os.getenv("SECRET_KEY", "parkease_super_secret_jwt_key_2026_change_in_prod")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))  # 30 min
    REFRESH_TOKEN_EXPIRE_DAYS: int = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "7"))

    # Database TLS
    DATABASE_SSL_MODE: str = os.getenv("DATABASE_SSL_MODE", "")

    # Firebase Admin SDK & Web SDK
    FIREBASE_CREDENTIALS_PATH: Optional[str] = os.getenv("FIREBASE_CREDENTIALS_PATH", None)
    FIREBASE_PROJECT_ID: Optional[str] = os.getenv("VITE_FIREBASE_PROJECT_ID", "parkease-ai-b2c42")
    FIREBASE_API_KEY: Optional[str] = os.getenv("VITE_FIREBASE_API_KEY", "")

    # CORS Origins & Host Hardening
    CORS_ORIGINS: Union[List[str], str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    ALLOWED_HOSTS: Union[List[str], str] = [
        "localhost",
        "127.0.0.1",
        "10.33.81.64",
        "testserver",
    ]
    MAX_REQUEST_BODY_BYTES: int = int(os.getenv("MAX_REQUEST_BODY_BYTES", str(4 * 1024 * 1024)))

    @field_validator("CORS_ORIGINS", "ALLOWED_HOSTS", mode="before")
    @classmethod
    def _parse_csv_or_list(cls, v):
        if isinstance(v, str):
            raw = v.strip()
            if raw.startswith("["):
                import json
                return json.loads(raw)
            return [item.strip() for item in raw.split(",") if item.strip()]
        return v

    # Payments & Webhooks
    RAZORPAY_WEBHOOK_SECRET: Optional[str] = os.getenv("RAZORPAY_WEBHOOK_SECRET", None)

    # ----- Booking & Overstay Settings -----
    BOOKING_PAYMENT_TTL_MINUTES: int = int(os.getenv("BOOKING_PAYMENT_TTL_MINUTES", "2"))
    BOOKING_CLEANUP_INTERVAL_SECONDS: int = int(os.getenv("BOOKING_CLEANUP_INTERVAL_SECONDS", "15"))
    BOOKING_CLEANUP_INTERVAL_HOURS: int = int(os.getenv("BOOKING_CLEANUP_INTERVAL_HOURS", "4"))
    OVERSTAY_GRACE_MINUTES: int = int(os.getenv("OVERSTAY_GRACE_MINUTES", "10"))
    OVERSTAY_RATE_MULTIPLIER: float = float(os.getenv("OVERSTAY_RATE_MULTIPLIER", "1.5"))

    # ----- IoT Security Settings -----
    ENABLE_IOT_DEMO_PASSWORD: bool = os.getenv("ENABLE_IOT_DEMO_PASSWORD", "false").lower() == "true"
    IOT_DEMO_PASSWORD: Optional[str] = os.getenv("IOT_DEMO_PASSWORD", None)
    IOT_OTP_MAX_ATTEMPTS: int = int(os.getenv("IOT_OTP_MAX_ATTEMPTS", "5"))
    IOT_OTP_LOCKOUT_MINUTES: int = int(os.getenv("IOT_OTP_LOCKOUT_MINUTES", "15"))
    IOT_RATE_LIMIT_MAX_REQUESTS: int = int(os.getenv("IOT_RATE_LIMIT_MAX_REQUESTS", "15"))
    IOT_RATE_LIMIT_WINDOW_SECONDS: int = int(os.getenv("IOT_RATE_LIMIT_WINDOW_SECONDS", "60"))
    AUTH_RATE_LIMIT_MAX_REQUESTS: int = int(os.getenv("AUTH_RATE_LIMIT_MAX_REQUESTS", "30"))
    BOOKING_RATE_LIMIT_MAX_REQUESTS: int = int(os.getenv("BOOKING_RATE_LIMIT_MAX_REQUESTS", "30"))
    PAYMENT_RATE_LIMIT_MAX_REQUESTS: int = int(os.getenv("PAYMENT_RATE_LIMIT_MAX_REQUESTS", "30"))
    WS_MAX_CONNECTIONS_PER_IP: int = int(os.getenv("WS_MAX_CONNECTIONS_PER_IP", "20"))
    WS_MAX_MESSAGE_BYTES: int = int(os.getenv("WS_MAX_MESSAGE_BYTES", "4096"))
    WS_RATE_LIMIT_MAX_MESSAGES: int = int(os.getenv("WS_RATE_LIMIT_MAX_MESSAGES", "60"))

    # ----- Digital Twin Settings -----
    TWIN_WS_PUSH_INTERVAL_SECONDS: int = int(os.getenv("TWIN_WS_PUSH_INTERVAL_SECONDS", "5"))
    TWIN_BATTERY_MIN: int = int(os.getenv("TWIN_BATTERY_MIN", "85"))
    TWIN_BATTERY_MAX: int = int(os.getenv("TWIN_BATTERY_MAX", "100"))

    # ----- Engine 01: Vision-Twin Settings -----
    VISION_THUMBNAIL_RETENTION_DAYS: int = int(os.getenv("VISION_THUMBNAIL_RETENTION_DAYS", "7"))
    VISION_BAYESIAN_OCC_THRESHOLD: float = float(os.getenv("VISION_BAYESIAN_OCC_THRESHOLD", "0.85"))
    VISION_BAYESIAN_VAC_THRESHOLD: float = float(os.getenv("VISION_BAYESIAN_VAC_THRESHOLD", "0.15"))
    VISION_MIN_HOLD_SECONDS: float = float(os.getenv("VISION_MIN_HOLD_SECONDS", "3.0"))
    VISION_FRAME_FPS: float = float(os.getenv("VISION_FRAME_FPS", "3.0"))
    VISION_THUMBNAIL_DIR: str = os.getenv("VISION_THUMBNAIL_DIR", "artifacts/vision_thumbnails")

    model_config = SettingsConfigDict(case_sensitive=True, extra="ignore")

settings = Settings()

if settings.ENV.lower() not in ("development", "dev", "test", "local"):
    if settings.SECRET_KEY == "parkease_super_secret_jwt_key_2026_change_in_prod":
        raise RuntimeError("SECRET_KEY must be set explicitly in non-development environments")
    if "*" in settings.CORS_ORIGINS:
        raise RuntimeError("Wildcard CORS origin ('*') is forbidden in non-development environments")
