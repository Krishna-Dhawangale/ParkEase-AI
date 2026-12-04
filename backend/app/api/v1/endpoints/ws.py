"""
ParkEase AI — Hardened WebSocket Endpoint
Authenticates connections, validates Origin, enforces message rate/size limits,
and scopes facility & Digital Twin subscriptions by user/tenant ownership.
"""
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from app.services.websocket_manager import manager
from app.services.digital_twin_service import DigitalTwinService
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.firebase import verify_firebase_id_token_async
from app.core.security import SlidingWindowRateLimiter, decode_access_token
from app.api.deps import STAFF_ROLES
from app.models.booking import Booking
from app.models.facility import Facility
from app.models.user import User
import asyncio
import json
import logging

router = APIRouter()
logger = logging.getLogger(__name__)
twin_service = DigitalTwinService()
ws_connect_limiter = SlidingWindowRateLimiter(
    max_requests=settings.WS_MAX_CONNECTIONS_PER_IP,
    window_seconds=60,
)


async def _resolve_token_user(token: str) -> User | None:
    if not token:
        return None
    user_id = None
    payload = decode_access_token(token)
    if payload and payload.get("sub"):
        user_id = payload["sub"]
    else:
        fb = await verify_firebase_id_token_async(token)
        if fb:
            user_id = fb.get("uid") or fb.get("sub")
    if not user_id:
        return None

    async with AsyncSessionLocal() as db:
        user = await db.get(User, user_id)
        if not user or str(getattr(user, "account_status", "ACTIVE")).upper() == "DISABLED":
            return None
        return user


async def _authenticate_ws_user(websocket: WebSocket) -> User | None:
    token = websocket.query_params.get("token")
    if not token:
        auth_header = websocket.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()
    if not token:
        return None
    return await _resolve_token_user(token)


async def _can_subscribe_facility(user: User, facility_id: str) -> bool:
    if facility_id == "global":
        return True
    if str(user.role) == "SUPER_ADMIN":
        return True
    async with AsyncSessionLocal() as db:
        facility = await db.get(Facility, facility_id)
        if not facility:
            return False
        if str(user.role) in STAFF_ROLES and str(user.tenant_id or "") == str(facility.tenant_id):
            return True
        stmt = select(Booking.id).where(
            Booking.facility_id == facility_id,
            Booking.user_id == user.id,
            Booking.deleted_at.is_(None),
        )
        return (await db.execute(stmt)).first() is not None


async def _can_subscribe_twin(user: User, slot_id: str, booking_id: str) -> bool:
    async with AsyncSessionLocal() as db:
        booking = await db.get(Booking, booking_id)
        if not booking or booking.deleted_at is not None:
            return False
        if str(booking.slot_id or "") != str(slot_id):
            return False
        if str(booking.user_id) == str(user.id):
            return True
        if str(user.role) == "SUPER_ADMIN":
            return True
        if str(user.role) in STAFF_ROLES and user.tenant_id:
            facility = await db.get(Facility, booking.facility_id)
            return bool(facility and str(facility.tenant_id) == str(user.tenant_id))
        return False


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket, facility_id: str = "global"):
    origin = websocket.headers.get("origin")
    if origin and origin not in settings.CORS_ORIGINS:
        await websocket.close(code=1008)
        return

    client_ip = websocket.client.host if websocket.client else "unknown"
    if not ws_connect_limiter.check_and_record(client_ip):
        await websocket.close(code=1008)
        return

    user = await _authenticate_ws_user(websocket)
    if not user:
        await websocket.accept()
        try:
            first_raw = await asyncio.wait_for(websocket.receive_text(), timeout=5.0)
            if len(first_raw.encode("utf-8")) <= settings.WS_MAX_MESSAGE_BYTES:
                first_data = json.loads(first_raw)
                if isinstance(first_data, dict) and first_data.get("type") == "AUTH":
                    user = await _resolve_token_user(str(first_data.get("token") or ""))
        except Exception:
            user = None
        if not user or not await _can_subscribe_facility(user, facility_id):
            await websocket.close(code=1008)
            return
        # Connection already accepted; register in manager without re-accepting
        manager.active_connections.append(websocket)
        manager.facility_channels.setdefault(facility_id, []).append(websocket)
    else:
        if not await _can_subscribe_facility(user, facility_id):
            await websocket.close(code=1008)
            return
        await manager.connect(websocket, facility_id)
    twin_task = None
    msg_limiter = SlidingWindowRateLimiter(
        max_requests=settings.WS_RATE_LIMIT_MAX_MESSAGES,
        window_seconds=60,
    )

    try:
        while True:
            raw = await websocket.receive_text()
            if len(raw.encode("utf-8")) > settings.WS_MAX_MESSAGE_BYTES:
                await websocket.send_json({"type": "ERROR", "message": "Message too large"})
                await websocket.close(code=1009)
                break

            if not msg_limiter.check_and_record(user.id):
                await websocket.send_json({"type": "ERROR", "message": "Rate limit exceeded"})
                continue

            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send_json({"type": "ERROR", "message": "Invalid JSON frame"})
                continue

            msg_type = data.get("type", "")

            if msg_type == "SUBSCRIBE_DIGITAL_TWIN":
                slot_id = str(data.get("slot_id") or "")
                booking_id = str(data.get("booking_id") or "")

                if not slot_id or not booking_id:
                    await websocket.send_json({
                        "type": "ERROR",
                        "message": "slot_id and booking_id are required",
                    })
                    continue

                if not await _can_subscribe_twin(user, slot_id, booking_id):
                    await websocket.send_json({
                        "type": "ERROR",
                        "message": "Not authorized to subscribe to this slot",
                    })
                    continue

                if twin_task and not twin_task.done():
                    twin_task.cancel()

                logger.info(f"TwinSubscribed: slot={slot_id} booking={booking_id}")

                async def push_twin_updates(sid: str):
                    try:
                        while True:
                            update = await twin_service.get_live_update(sid)
                            await websocket.send_json(update)
                            await asyncio.sleep(settings.TWIN_WS_PUSH_INTERVAL_SECONDS)
                    except asyncio.CancelledError:
                        logger.info(f"TwinUnsubscribed: slot={sid}")
                    except Exception as e:
                        logger.error(f"Twin push error: {type(e).__name__}")

                twin_task = asyncio.create_task(push_twin_updates(slot_id))

            elif msg_type == "UNSUBSCRIBE_DIGITAL_TWIN":
                if twin_task and not twin_task.done():
                    twin_task.cancel()
                    twin_task = None
                logger.info("TwinClosed: client unsubscribed")
                await websocket.send_json({
                    "type": "TWIN_UNSUBSCRIBED",
                    "message": "Digital Twin stream stopped",
                })

            elif msg_type == "PING":
                await websocket.send_json({"type": "PONG"})

            elif msg_type == "AUTH":
                continue

            else:
                await websocket.send_json({"type": "ACK", "message_type": str(msg_type)[:64]})

    except WebSocketDisconnect:
        pass
    finally:
        if twin_task and not twin_task.done():
            twin_task.cancel()
        manager.disconnect(websocket, facility_id)
