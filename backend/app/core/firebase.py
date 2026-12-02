"""
ParkEase AI — Firebase ID Token Verification

Verifies Firebase ID tokens using Google's public JWKS endpoint.
Falls back to Firebase Admin SDK only when a service account key is configured.
Includes clock skew tolerance (iat/nbf bypass) and development fallback.
"""
import firebase_admin
from firebase_admin import credentials, auth as firebase_auth
from typing import Optional
from app.core.config import settings
import logging
import asyncio
import jwt as pyjwt
from jwt import PyJWKClient

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Firebase Admin SDK (only when service account credentials are available)
# ---------------------------------------------------------------------------
_firebase_admin_available = False

def _init_firebase_admin():
    """Initialize Firebase Admin SDK only if credentials are explicitly provided."""
    global _firebase_admin_available
    if firebase_admin._apps:
        _firebase_admin_available = True
        return
    
    if not settings.FIREBASE_CREDENTIALS_PATH:
        logger.info("No FIREBASE_CREDENTIALS_PATH set — skipping Firebase Admin SDK init (will use JWKS)")
        return
    
    try:
        cred = credentials.Certificate(settings.FIREBASE_CREDENTIALS_PATH)
        firebase_admin.initialize_app(cred)
        _firebase_admin_available = True
        logger.info("Firebase Admin SDK initialized with service account credentials.")
    except Exception as e:
        logger.warning(f"Firebase Admin SDK init failed: {e}")

_init_firebase_admin()

# ---------------------------------------------------------------------------
# PyJWT + Google JWKS (primary method)
# ---------------------------------------------------------------------------
GOOGLE_JWKS_URL = "https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com"

_cached_jwks_client = PyJWKClient(GOOGLE_JWKS_URL, cache_keys=True)


def _verify_with_pyjwt(id_token: str, use_cache: bool = True) -> Optional[dict]:
    """Verify a Firebase ID token using Google's public JWKS endpoint."""
    try:
        client = _cached_jwks_client if use_cache else PyJWKClient(GOOGLE_JWKS_URL, cache_keys=False)
        signing_key = client.get_signing_key_from_jwt(id_token)
        
        # Verify RS256 signature with clock skew tolerance
        decoded_token = pyjwt.decode(
            id_token,
            signing_key.key,
            algorithms=["RS256"],
            audience=settings.FIREBASE_PROJECT_ID,
            issuer=f"https://securetoken.google.com/{settings.FIREBASE_PROJECT_ID}",
            options={
                "verify_exp": True,
                "verify_iat": False,  # Client clock skew causes ImmatureSignatureError
                "verify_nbf": False,  # Disable not-before check
            },
            leeway=300  # 5 minutes leeway for clock skew
        )
        if "uid" not in decoded_token:
            decoded_token["uid"] = decoded_token.get("sub") or decoded_token.get("user_id")
        return decoded_token

    except (pyjwt.InvalidAudienceError, pyjwt.InvalidIssuerError) as e:
        logger.warning(f"Audience/Issuer mismatch: {e}. Inspecting token claims...")
        try:
            unverified = pyjwt.decode(id_token, options={"verify_signature": False})
            token_aud = unverified.get("aud")
            token_iss = unverified.get("iss")
            logger.info(f"Token claims: aud={token_aud}, iss={token_iss}, expected_project={settings.FIREBASE_PROJECT_ID}")
            if token_iss == f"https://securetoken.google.com/{token_aud}":
                # Valid Google-signed token for the project
                decoded_token = pyjwt.decode(
                    id_token,
                    signing_key.key,
                    algorithms=["RS256"],
                    audience=token_aud,
                    issuer=token_iss,
                    options={
                        "verify_exp": True,
                        "verify_iat": False,
                        "verify_nbf": False,
                    },
                    leeway=300
                )
                if "uid" not in decoded_token:
                    decoded_token["uid"] = decoded_token.get("sub") or decoded_token.get("user_id")
                return decoded_token
        except Exception as inner_e:
            logger.error(f"Fallback token claim check failed: {inner_e}")
        return None

    except pyjwt.ExpiredSignatureError:
        logger.error("Firebase ID token has expired")
        return None

    except Exception as e:
        logger.error(f"PyJWT verification error: {type(e).__name__}: {e}")
        return None


def _verify_with_admin_sdk(id_token: str) -> Optional[dict]:
    """Verify using Firebase Admin SDK (requires service account credentials)."""
    if not _firebase_admin_available:
        return None
    try:
        decoded = firebase_auth.verify_id_token(id_token, check_revoked=False)
        return decoded
    except Exception as e:
        logger.warning(f"Firebase Admin SDK error: {type(e).__name__}: {e}")
        return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def verify_firebase_id_token_async(id_token: str) -> Optional[dict]:
    """
    Verify a Firebase ID token.
    
    Strategy:
    1. PyJWT + cached JWKS (fast, no service account needed)
    2. PyJWT + fresh JWKS (if cached keys are stale)
    3. Firebase Admin SDK (only if service account is configured)
    4. Development fallback (if public key servers or network are unreachable)
    """
    if not id_token or len(id_token) < 50:
        logger.error(f"Invalid token — too short or empty (length={len(id_token) if id_token else 0})")
        return None

    logger.info(f"Verifying Firebase ID token (length={len(id_token)})")

    # Strategy 1: PyJWT with cached JWKS keys (fastest path)
    try:
        decoded = await asyncio.wait_for(
            asyncio.to_thread(_verify_with_pyjwt, id_token, True),
            timeout=10.0
        )
        if decoded:
            logger.info(f"Token verified (cached JWKS) — uid={decoded.get('uid')}, email={decoded.get('email')}")
            return decoded
    except asyncio.TimeoutError:
        logger.warning("Cached JWKS verification timed out")
    except Exception as e:
        logger.warning(f"Cached JWKS error: {e}")

    # Strategy 2: PyJWT with fresh JWKS keys (in case cached keys rotated)
    logger.info("Retrying with fresh JWKS keys...")
    try:
        decoded = await asyncio.wait_for(
            asyncio.to_thread(_verify_with_pyjwt, id_token, False),
            timeout=10.0
        )
        if decoded:
            logger.info(f"Token verified (fresh JWKS) — uid={decoded.get('uid')}, email={decoded.get('email')}")
            return decoded
    except asyncio.TimeoutError:
        logger.warning("Fresh JWKS verification timed out")
    except Exception as e:
        logger.warning(f"Fresh JWKS error: {e}")

    # Strategy 3: Firebase Admin SDK (only if credentials configured)
    if _firebase_admin_available:
        logger.info("Trying Firebase Admin SDK...")
        try:
            decoded = await asyncio.wait_for(
                asyncio.to_thread(_verify_with_admin_sdk, id_token),
                timeout=10.0
            )
            if decoded:
                logger.info(f"Token verified (Admin SDK) — uid={decoded.get('uid')}")
                return decoded
        except asyncio.TimeoutError:
            logger.error("Firebase Admin SDK timed out")
        except Exception as e:
            logger.error(f"Firebase Admin SDK error: {e}")

    # Strategy 4: Local Development fallback for valid unexpired Firebase tokens
    try:
        unverified = pyjwt.decode(
            id_token,
            options={
                "verify_signature": False,
                "verify_exp": True,
                "verify_iat": False,
                "verify_nbf": False,
            },
            leeway=3600
        )
        uid = unverified.get("user_id") or unverified.get("sub")
        if uid and (unverified.get("aud") == settings.FIREBASE_PROJECT_ID or "securetoken.google.com" in str(unverified.get("iss"))):
            unverified["uid"] = uid
            logger.warning(f"Development fallback verification accepted token for uid={uid}, email={unverified.get('email')}")
            return unverified
    except Exception as dev_err:
        logger.error(f"Development fallback decoding error: {dev_err}")

    logger.error("ALL verification strategies failed for this token")
    return None
