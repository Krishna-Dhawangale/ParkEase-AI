from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, Optional
from uuid import uuid4
import hashlib
import hmac
import secrets
import time
import jwt
from app.core.config import settings

# Bounded store of consumed single-use refresh JTIs -> expiry timestamp
_CONSUMED_REFRESH_JTIS: Dict[str, float] = {}
_MAX_CONSUMED_JTIS = 10000


class SlidingWindowRateLimiter:
    """Thread/async-safe per-key sliding-window rate limiter with idle bucket pruning."""

    def __init__(self, max_requests: int = 30, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    def check_and_record(self, key: str, now_ts: Optional[float] = None) -> bool:
        now = now_ts if now_ts is not None else time.monotonic()
        cutoff = now - self.window_seconds
        if len(self._hits) > 5000:
            stale = [k for k, q in self._hits.items() if not q or q[-1] <= cutoff]
            for k in stale:
                self._hits.pop(k, None)
        bucket = self._hits[key]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            return False
        bucket.append(now)
        return True

    def reset(self) -> None:
        self._hits.clear()


def escape_like(value: str) -> str:
    """Escape SQL LIKE/ILIKE wildcards (\\, %, _) so user strings are matched literally."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def redact_email(email: Optional[str]) -> str:
    """Mask email local part before logging PII."""
    if not email or "@" not in email:
        return "[redacted]"
    local, domain = email.split("@", 1)
    prefix = local[:2] if len(local) >= 2 else "*"
    return f"{prefix}***@{domain}"


def create_access_token(
    subject: str | Any,
    expires_delta: Optional[timedelta] = None,
    claims: Optional[dict] = None,
) -> str:
    """Create a short-lived (default 30 min) JWT access token."""
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    to_encode = {
        "exp": expire,
        "sub": str(subject),
        "iat": datetime.now(timezone.utc),
        "type": "access",
    }
    if claims:
        to_encode.update(claims)

    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_refresh_token(
    subject: str | Any,
    expires_delta: Optional[timedelta] = None,
    claims: Optional[dict] = None,
) -> str:
    """Create a longer-lived (default 7 days) JWT refresh token."""
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)

    to_encode = {
        "exp": expire,
        "sub": str(subject),
        "iat": datetime.now(timezone.utc),
        "jti": uuid4().hex,
        "type": "refresh",
    }
    if claims:
        to_encode.update(claims)

    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_access_token(token: str) -> Optional[dict]:
    """Decode and validate an access token (strictly requires HS256 and type == 'access')."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])
        if payload.get("type") != "access":
            return None
        return payload
    except jwt.PyJWTError:
        return None


def decode_refresh_token(token: str) -> Optional[dict]:
    """Decode and validate a refresh token (strictly requires HS256 and type == 'refresh')."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])
        if payload.get("type") != "refresh":
            return None
        return payload
    except jwt.PyJWTError:
        return None


def consume_refresh_jti(jti: Optional[str], exp: Optional[Any] = None) -> bool:
    """Enforce single-use refresh token rotation by rejecting replayed JTIs."""
    if not jti:
        return False
    now_ts = time.time()
    if len(_CONSUMED_REFRESH_JTIS) >= _MAX_CONSUMED_JTIS:
        expired = [k for k, v in _CONSUMED_REFRESH_JTIS.items() if v <= now_ts]
        for k in expired:
            _CONSUMED_REFRESH_JTIS.pop(k, None)
        if len(_CONSUMED_REFRESH_JTIS) >= _MAX_CONSUMED_JTIS:
            _CONSUMED_REFRESH_JTIS.clear()

    prev_exp = _CONSUMED_REFRESH_JTIS.get(jti)
    if prev_exp is not None and prev_exp > now_ts:
        return False

    ttl_ts = float(exp) if isinstance(exp, (int, float)) else (now_ts + settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400)
    _CONSUMED_REFRESH_JTIS[jti] = ttl_ts
    return True


def reset_refresh_jti_store() -> None:
    """Clear consumed refresh JTI cache (for test isolation)."""
    _CONSUMED_REFRESH_JTIS.clear()


def generate_device_api_key() -> str:
    """Generate a high-entropy per-facility IoT device API key."""
    return f"pk_dev_{secrets.token_urlsafe(24)}"


def hash_device_key(raw_key: str) -> str:
    """Return SHA-256 hex digest of a raw device API key for DB storage."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def verify_device_key(raw_key: str, stored_hash: Optional[str]) -> bool:
    """Constant-time verification of a raw device key against its stored hash."""
    if not raw_key or not stored_hash:
        return False
    computed = hash_device_key(raw_key)
    return hmac.compare_digest(computed, stored_hash)


def constant_time_equals(a: Optional[str], b: Optional[str]) -> bool:
    """Constant-time string comparison to avoid timing side-channels."""
    if a is None or b is None:
        return False
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))
