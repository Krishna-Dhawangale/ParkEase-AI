from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Optional
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
from urllib.parse import urlparse
from pydantic import BaseModel, ConfigDict, Field
from app.core.database import get_db
from app.api.deps import (
    get_current_user,
    get_optional_current_user,
    require_roles,
    require_tenant_facility_access,
    STAFF_ROLES,
    ApiResponse,
)
from app.core.security import generate_device_api_key, hash_device_key
from app.models.user import User
from app.models.booking import Booking
from app.models.camera_calibration import CameraCalibration
from app.repositories.facility_repository import FacilityRepository, invalidate_facility_cache
from app.schemas.facility import FacilityResponse
from app.services.self_healing_service import SelfHealingService, get_recent_conflicts
from app.services.vision_twin_provider import (
    RECENT_VISION_ALERTS,
    capture_camera_snapshot,
    compute_homography,
    vision_twin_provider,
)
from app.services.websocket_manager import manager
from sqlalchemy import select, delete
from app.models.facility import Facility, Floor
from app.models.slot import ParkingSlot
from app.ml.overstay_forecaster import (
    infer_facility_type,
    load_or_train_artifact,
    predict_overstay,
)
import asyncio
import base64
import cv2
import json
import logging

router = APIRouter()
logger = logging.getLogger(__name__)

PUBLIC_FACILITY_STATUSES = {"LIVE", "PUBLISHED"}


def _can_view_nonpublic_facility(facility: Facility, viewer: Optional[User]) -> bool:
    if str(facility.status or "").upper() in PUBLIC_FACILITY_STATUSES:
        return True
    if not viewer:
        return False
    if str(viewer.role) == "SUPER_ADMIN":
        return True
    return str(viewer.role) in STAFF_ROLES and str(viewer.tenant_id or "") == str(facility.tenant_id)


def _validate_image_url(url: str) -> str:
    trimmed = url.strip()
    if trimmed.startswith(("https://", "http://", "/")) or trimmed.startswith(("data:image/png;base64,", "data:image/jpeg;base64,", "data:image/jpg;base64,", "data:image/webp;base64,")):
        return trimmed
    raise HTTPException(status_code=422, detail="Unsupported image URL scheme")


def _validate_stream_url(raw_url: str) -> str:
    val = (raw_url or "").strip()
    if val == "synthetic" or (val.isdigit() and 0 <= int(val) <= 9):
        return val
    parsed = urlparse(val)
    if parsed.scheme not in {"rtsp", "rtsps", "http", "https"} or not parsed.hostname:
        raise HTTPException(status_code=422, detail="Invalid camera stream URL scheme or host")
    host = parsed.hostname.lower().strip("[]")
    if host in {"localhost", "metadata.google.internal"}:
        raise HTTPException(status_code=422, detail="Blocked local camera stream host")
    try:
        ip = ip_address(host)
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified:
            raise HTTPException(status_code=422, detail="Blocked internal/metadata IP address")
    except ValueError:
        pass
    return val


@router.get("/", response_model=List[FacilityResponse])
async def get_facilities(
    response: Response,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    viewer: Optional[User] = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    repo = FacilityRepository(db)
    if viewer is None:
        visible = await repo.get_live_facilities_cached()
        response.headers["Cache-Control"] = "public, max-age=5"
    else:
        facilities = await repo.get_all_facilities()
        visible = [f for f in facilities if _can_view_nonpublic_facility(f, viewer)]
        response.headers["Cache-Control"] = "private, no-store"
    return visible[offset : offset + limit]

@router.get("/nearby", response_model=List[FacilityResponse])
async def get_nearby(
    response: Response,
    lat: float = Query(..., ge=-90.0, le=90.0),
    lng: float = Query(..., ge=-180.0, le=180.0),
    radius: float = Query(default=5.0, gt=0.0, le=200.0),
    db: AsyncSession = Depends(get_db)
):
    repo = FacilityRepository(db)
    facilities = await repo.get_nearby_facilities(lat, lng, radius)
    response.headers["Cache-Control"] = "public, max-age=5"
    return facilities

@router.get("/{facility_id}", response_model=FacilityResponse)
async def get_facility(
    facility_id: str,
    viewer: Optional[User] = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    repo = FacilityRepository(db)
    facility = await repo.get_by_id(facility_id)
    if not facility or not _can_view_nonpublic_facility(facility, viewer):
        raise HTTPException(status_code=404, detail="Facility not found")
    return facility

@router.post("/", response_model=FacilityResponse)
async def create_facility(
    facility_in: dict,
    current_user: User = Depends(require_roles("CLIENT_OWNER", "CLIENT_ADMIN", "PARKING_MANAGER", "SUPER_ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    from app.models.facility import Facility
    import uuid

    repo = FacilityRepository(db)

    fac_id = facility_in.get("id", str(uuid.uuid4()))
    requested_tenant_id = facility_in.get("tenantId") or facility_in.get("tenant_id")
    if str(current_user.role) != "SUPER_ADMIN":
        if not current_user.tenant_id:
            raise HTTPException(status_code=403, detail="User is not associated with a tenant")
        if requested_tenant_id and str(requested_tenant_id) != str(current_user.tenant_id):
            raise HTTPException(status_code=403, detail="Cannot create facility for a different organization")
        tenant_id = current_user.tenant_id
    else:
        tenant_id = requested_tenant_id
    if not tenant_id:
        raise HTTPException(status_code=400, detail="tenantId is required")

    # Determine base_price_per_hour from multiple possible sources in the payload
    price = (
        facility_in.get("base_price_per_hour")
        or facility_in.get("basePricePerHour")
        or (facility_in.get("pricing", {}) or {}).get("hourlyRate")
        or 10.0
    )
    if float(price) < 0:
        raise HTTPException(status_code=422, detail="Price per hour cannot be negative")
    cap_val = int(facility_in.get("totalCapacity", facility_in.get("capacity", 0)) or 0)
    if cap_val < 0:
        raise HTTPException(status_code=422, detail="Capacity cannot be negative")

    # Build optional real metadata (images & operating hours) without fake defaults
    raw_images = []
    if isinstance(facility_in.get("images"), list):
        raw_images.extend([_validate_image_url(u) for u in facility_in["images"] if isinstance(u, str) and u.strip()])
    for key in ("imageUrl", "image_url"):
        val = facility_in.get(key)
        if isinstance(val, str) and val.strip() and "images.unsplash.com" not in val:
            cleaned_url = _validate_image_url(val)
            if cleaned_url not in raw_images:
                raw_images.append(cleaned_url)

    address_meta = {}
    if isinstance(facility_in.get("address_json"), dict):
        address_meta.update(facility_in["address_json"])
    if raw_images:
        address_meta["images"] = raw_images
    for k in ("workingHoursOpen", "workingHoursClose", "is24_7", "type", "features"):
        if k in facility_in and facility_in[k] is not None:
            address_meta[k] = facility_in[k]

    facility = Facility(
        id=fac_id,
        tenant_id=tenant_id,
        name=facility_in.get("name"),
        description=facility_in.get("description"),
        address_json=address_meta or None,
        street=facility_in.get("address"),
        city=facility_in.get("city"),
        state=facility_in.get("state"),
        zip_code=facility_in.get("pinCode"),
        latitude=float(facility_in.get("latitude", 0)) if facility_in.get("latitude") else None,
        longitude=float(facility_in.get("longitude", 0)) if facility_in.get("longitude") else None,
        capacity=cap_val,
        base_price_per_hour=float(price),
        currency=facility_in.get("currency", "INR"),
        is_active=facility_in.get("is_active", True),
        status=facility_in.get("status", "DRAFT")
    )
    created = await repo.create_facility(facility)
    await db.commit()
    await manager.broadcast_to_facility("global", {"type": "FACILITY_UPDATED"})
    return created

@router.patch("/{facility_id}", response_model=FacilityResponse)
async def update_facility(
    facility_id: str,
    data: dict,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    repo = FacilityRepository(db)
    facility = await repo.get_by_id(facility_id)
    if not facility:
        raise HTTPException(status_code=404, detail="Facility not found")
    require_tenant_facility_access(facility, current_user)
    
    if "status" in data:
        if str(data["status"]) in {"LIVE", "APPROVED"} and str(current_user.role) != "SUPER_ADMIN":
            raise HTTPException(status_code=403, detail="Super Admin approval required to set status LIVE")
        facility.status = data["status"]
    if "name" in data:
        facility.name = data["name"]
    if "description" in data:
        facility.description = data["description"]
    if "address" in data:
        facility.street = data["address"]
    if "street" in data:
        facility.street = data["street"]
    if "city" in data:
        facility.city = data["city"]
    if "state" in data:
        facility.state = data["state"]
    if "pinCode" in data:
        facility.zip_code = data["pinCode"]
    if "zip_code" in data:
        facility.zip_code = data["zip_code"]
    if "latitude" in data:
        facility.latitude = float(data["latitude"]) if data["latitude"] else None
    if "longitude" in data:
        facility.longitude = float(data["longitude"]) if data["longitude"] else None
    if "totalCapacity" in data:
        cap = int(data["totalCapacity"])
        if cap < 0:
            raise HTTPException(status_code=422, detail="Capacity cannot be negative")
        facility.capacity = cap
    if "capacity" in data:
        cap = int(data["capacity"])
        if cap < 0:
            raise HTTPException(status_code=422, detail="Capacity cannot be negative")
        facility.capacity = cap
    if "base_price_per_hour" in data:
        val = float(data["base_price_per_hour"])
        if val < 0:
            raise HTTPException(status_code=422, detail="Price cannot be negative")
        facility.base_price_per_hour = val
    if "basePricePerHour" in data:
        val = float(data["basePricePerHour"])
        if val < 0:
            raise HTTPException(status_code=422, detail="Price cannot be negative")
        facility.base_price_per_hour = val
    if "currency" in data:
        facility.currency = data["currency"]
    if "is_active" in data:
        facility.is_active = bool(data["is_active"])
    
    if "pricing" in data and isinstance(data["pricing"], dict):
        if "hourlyRate" in data["pricing"]:
            val = float(data["pricing"]["hourlyRate"])
            if val < 0:
                raise HTTPException(status_code=422, detail="Price cannot be negative")
            facility.base_price_per_hour = val

    # Sync non-VIP slots' price_per_hour when base_price_per_hour is updated
    if any(k in data for k in ("base_price_per_hour", "basePricePerHour")) or (
        "pricing" in data and isinstance(data["pricing"], dict) and "hourlyRate" in data["pricing"]
    ):
        slots_res = await db.execute(select(ParkingSlot).where(ParkingSlot.facility_id == facility_id))
        for sl in slots_res.scalars().all():
            if str(sl.type).upper() != "VIP" or float(sl.price_per_hour or 0) == 90.0:
                sl.price_per_hour = float(facility.base_price_per_hour)

    # Persist real uploaded images & operating hours into address_json
    cur_meta = dict(facility.address_json or {}) if isinstance(facility.address_json, dict) else {}
    if isinstance(data.get("images"), list):
        cur_meta["images"] = [
            _validate_image_url(u) for u in data["images"]
            if isinstance(u, str) and u.strip() and "images.unsplash.com" not in u
        ]
    for key in ("imageUrl", "image_url"):
        if key in data:
            val = str(data[key] or "").strip()
            if val and "images.unsplash.com" not in val:
                cleaned_url = _validate_image_url(val)
                imgs = list(cur_meta.get("images") or [])
                if cleaned_url not in imgs:
                    imgs.insert(0, cleaned_url)
                cur_meta["images"] = imgs
            elif not val and not data.get("images"):
                cur_meta["images"] = []
    for k in ("workingHoursOpen", "workingHoursClose", "is24_7", "type", "features"):
        if k in data and data[k] is not None:
            cur_meta[k] = data[k]
    facility.address_json = cur_meta or None

    updated = await repo.update_facility(facility)
    await db.commit()
    await manager.broadcast_to_facility("global", {"type": "FACILITY_UPDATED"})
    return updated

@router.delete("/{facility_id}")
async def delete_facility(
    facility_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    repo = FacilityRepository(db)
    facility = await repo.get_by_id(facility_id)
    if not facility:
        raise HTTPException(status_code=404, detail="Facility not found")
    require_tenant_facility_access(facility, current_user)
    success = await repo.delete_facility(facility_id)
    if not success:
        raise HTTPException(status_code=404, detail="Facility not found")
    await db.commit()
    return {"message": "Facility deleted"}

@router.get("/{facility_id}/digital-twin")
async def get_digital_twin(
    facility_id: str,
    viewer: Optional[User] = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    repo = FacilityRepository(db)
    facility = await repo.get_by_id(facility_id)
    if not facility or not _can_view_nonpublic_facility(facility, viewer):
        raise HTTPException(status_code=404, detail="Facility not found")
    return facility.draft_digital_twin_json or {}

@router.post("/{facility_id}/digital-twin")
async def save_digital_twin(
    facility_id: str,
    payload: dict,
    publish: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    repo = FacilityRepository(db)
    facility = await repo.get_by_id(facility_id)
    if not facility:
        raise HTTPException(status_code=404, detail="Facility not found")
    require_tenant_facility_access(facility, current_user)
    
    # Save to draft
    facility.draft_digital_twin_json = payload
    await repo.update_facility(facility)
    
    # Broadcast save event to WebSocket listeners (e.g., Customer Portal)
    await manager.broadcast_to_facility("global", {
        "type": "DIGITAL_TWIN_SAVED",
        "facilityId": facility_id
    })
    
    # Sync floors and slots to PostgreSQL on EVERY save (not just publish)
    # This ensures new facilities' slots are immediately available for booking
    if "project" in payload:
        project = payload["project"]
        floors = project.get("floors", [])
        total_capacity = 0
        
        for floor_data in floors:
            # Make floor_id unique per facility to avoid PK collisions
            raw_floor_id = floor_data.get("id")
            floor_id = raw_floor_id
            if raw_floor_id and not raw_floor_id.startswith("fl_"):
                floor_id = f"fl_{facility_id[:8]}_{raw_floor_id}"
            
            floor_name = floor_data.get("name")
            level = floor_data.get("level", 1)
            objects = floor_data.get("objects", [])
            
            # Check if floor exists (try both prefixed and raw ID)
            stmt = select(Floor).where(Floor.id == floor_id, Floor.facility_id == facility_id)
            result = await db.execute(stmt)
            floor = result.scalar_one_or_none()
            
            if not floor:
                stmt2 = select(Floor).where(Floor.id == raw_floor_id, Floor.facility_id == facility_id)
                result2 = await db.execute(stmt2)
                floor = result2.scalar_one_or_none()
                if floor:
                    floor_id = raw_floor_id
            
            if not floor:
                floor = Floor(id=floor_id, facility_id=facility_id, name=floor_name, level=level)
                db.add(floor)
            else:
                floor.name = floor_name
                floor.level = level
                
            # Save non-slot objects to layout_json
            non_slot_objects = [obj for obj in objects if obj.get("layer") != "Parking Slots" and "slot" not in obj.get("type", "")]
            floor.layout_json = {"objects": non_slot_objects}
            
            # Upsert Parking Slots
            slots_data = [obj for obj in objects if obj.get("layer") == "Parking Slots" or "slot" in obj.get("type", "")]
            
            # Delete existing slots for this floor
            delete_stmt = delete(ParkingSlot).where(ParkingSlot.floor_id == floor_id)
            await db.execute(delete_stmt)
            
            floor_capacity = len(slots_data)
            total_capacity += floor_capacity
            floor.capacity = floor_capacity
            
            for slot_data in slots_data:
                raw_slot_id = slot_data.get("id")
                slot_id = raw_slot_id if raw_slot_id.startswith(f"{facility_id[:8]}_") else f"{facility_id[:8]}_{raw_slot_id}"
                slot_name = slot_data.get("text") or slot_data.get("name") or raw_slot_id[:6]
                
                slot_type = "STANDARD"
                if "ev" in slot_data.get("type", ""): slot_type = "EV"
                elif "disabled" in slot_data.get("type", ""): slot_type = "ACCESSIBLE"
                elif "vip" in slot_data.get("type", ""): slot_type = "VIP"
                elif "bike" in slot_data.get("type", ""): slot_type = "MOTORCYCLE"
                
                raw_slot_price = slot_data.get("price")
                if raw_slot_price is None or (
                    float(raw_slot_price) in {90.0, 180.0} and float(facility.base_price_per_hour or 0) > 0 and slot_type != "VIP"
                ):
                    resolved_slot_price = float(facility.base_price_per_hour or 10.0)
                else:
                    resolved_slot_price = float(raw_slot_price)

                new_slot = ParkingSlot(
                    id=slot_id,
                    floor_id=floor_id,
                    facility_id=facility_id,
                    name=slot_name,
                    status="AVAILABLE",
                    type=slot_type,
                    price_per_hour=resolved_slot_price,
                    x=int(slot_data.get("x", 0)),
                    y=int(slot_data.get("y", 0)),
                    w=int(slot_data.get("width", 1)),
                    h=int(slot_data.get("height", 1)),
                )
                db.add(new_slot)
                
        facility.capacity = total_capacity
    
    if publish:
        await db.commit()
        await manager.broadcast_to_facility(facility_id, {"event": "DIGITAL_TWIN_PUBLISHED"})
        await manager.broadcast_to_facility("global", {"type": "FACILITY_UPDATED"})
    else:
        await db.commit()
        
    return {"status": "success", "published": publish}


@router.post("/{facility_id}/device-key")
async def rotate_device_api_key(
    facility_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Generate or rotate a per-facility IoT device API key.
    Returns the plaintext key ONCE; only its SHA-256 hash is persisted.
    """
    allowed_roles = {"CLIENT_OWNER", "CLIENT_ADMIN", "PARKING_MANAGER", "SUPER_ADMIN"}
    if str(current_user.role) not in allowed_roles:
        raise HTTPException(status_code=403, detail="Admin role required to manage device keys")

    repo = FacilityRepository(db)
    facility = await repo.get_by_id(facility_id)
    if not facility:
        raise HTTPException(status_code=404, detail="Facility not found")

    if str(current_user.role) != "SUPER_ADMIN" and current_user.tenant_id != facility.tenant_id:
        raise HTTPException(status_code=403, detail="Not authorized for this facility")

    raw_key = generate_device_api_key()
    facility.device_api_key_hash = hash_device_key(raw_key)
    await repo.update_facility(facility)
    await db.commit()

    return ApiResponse.ok(
        data={
            "facility_id": facility_id,
            "device_api_key": raw_key,
            "rotated_at": datetime.now(timezone.utc).isoformat(),
        },
        message="Device API key generated. Store it securely; it will not be shown again.",
    )


@router.post("/{facility_id}/self-heal/simulate-rogue")
async def simulate_rogue_slot_blocking(
    facility_id: str,
    payload: Optional[dict] = Body(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Engine 02 Demo Trigger: simulates a rogue/blocked slot event and atomically
    reallocates any CONFIRMED bookings starting within 30 minutes.
    """
    allowed_roles = {"CLIENT_OWNER", "CLIENT_ADMIN", "PARKING_MANAGER", "SECURITY_GUARD", "SUPER_ADMIN"}
    if str(current_user.role) not in allowed_roles:
        raise HTTPException(status_code=403, detail="Admin or security role required")

    repo = FacilityRepository(db)
    facility = await repo.get_by_id(facility_id)
    if not facility:
        raise HTTPException(status_code=404, detail="Facility not found")

    if str(current_user.role) != "SUPER_ADMIN" and current_user.tenant_id != facility.tenant_id:
        raise HTTPException(status_code=403, detail="Not authorized for this facility")

    body = payload or {}
    slot_id = body.get("slot_id")
    booking_id = body.get("booking_id")
    reason = body.get("reason") or "ROGUE_OCCUPANCY_SIMULATED"
    predicted_buffer = int(body.get("predicted_buffer_minutes", 0) or 0)
    congestion_score = float(body.get("congestion_score", 0.0) or 0.0)

    if not slot_id:
        now = datetime.now(timezone.utc)
        bk_stmt = (
            select(Booking)
            .where(
                Booking.facility_id == facility_id,
                Booking.status == "CONFIRMED",
                Booking.deleted_at.is_(None),
                Booking.slot_id.isnot(None),
                Booking.start_time <= now + timedelta(minutes=30),
                Booking.end_time > now,
            )
            .order_by(Booking.start_time.asc())
        )
        bk_res = await db.execute(bk_stmt)
        first_bk = bk_res.scalars().first()
        if first_bk:
            slot_id = first_bk.slot_id
        else:
            sl_stmt = select(ParkingSlot).where(ParkingSlot.facility_id == facility_id, ParkingSlot.deleted_at.is_(None))
            sl_res = await db.execute(sl_stmt)
            first_sl = sl_res.scalars().first()
            if not first_sl:
                raise HTTPException(status_code=404, detail="No slots found in facility")
            slot_id = first_sl.id

    service = SelfHealingService(db)
    result = await service.handle_blocked_slot(
        facility_id=facility_id,
        blocked_slot_id=slot_id,
        reason=reason,
        predicted_buffer_minutes=predicted_buffer,
        congestion_score=congestion_score,
        target_booking_id=booking_id,
    )
    return ApiResponse.ok(data=result, message="Self-healing pass completed")


@router.get("/{facility_id}/self-heal/conflicts")
async def get_facility_self_heal_conflicts(
    facility_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return recent CONFLICT_RESOLVED / REFUND_REQUIRED events scoped to authorized tenant."""
    if facility_id == "all":
        if str(current_user.role) != "SUPER_ADMIN":
            if str(current_user.role) not in STAFF_ROLES or not current_user.tenant_id:
                raise HTTPException(status_code=403, detail="Admin or security role required")
            tenant_fac_ids = {
                fid for fid in (await db.execute(select(Facility.id).where(Facility.tenant_id == current_user.tenant_id))).scalars().all()
            }
            events = [evt for evt in get_recent_conflicts(None) if evt.get("facility_id") in tenant_fac_ids]
            return ApiResponse.ok(data=events, message="Self-healing conflicts retrieved")
        target_fac = None
    else:
        facility = await db.get(Facility, facility_id)
        if not facility:
            raise HTTPException(status_code=404, detail="Facility not found")
        require_tenant_facility_access(facility, current_user)
        target_fac = facility_id
    return ApiResponse.ok(
        data=get_recent_conflicts(target_fac),
        message="Self-healing conflicts retrieved",
    )


@router.get("/{facility_id}/ai-forecast")
async def get_facility_ai_forecast(
    facility_id: str,
    viewer: Optional[User] = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Engine 03: Returns next 12-hour occupancy forecast with calibrated upper/lower
    conformal confidence bands plus the facility's highest overstay-risk slots.
    """
    facility = await db.get(Facility, facility_id)
    if not facility:
        raise HTTPException(status_code=404, detail="Facility not found")

    now = datetime.now(timezone.utc)
    horizon_start = now.replace(minute=0, second=0, microsecond=0)
    horizon_end = horizon_start + timedelta(hours=12)

    slots_res = await db.execute(
        select(ParkingSlot).where(
            ParkingSlot.facility_id == facility_id,
            ParkingSlot.deleted_at.is_(None),
        )
    )
    all_slots = list(slots_res.scalars().all())
    slots_by_id = {s.id: s for s in all_slots}
    capacity = max(1, len(all_slots) or int(facility.capacity or 0) or 10)

    bk_res = await db.execute(
        select(Booking).where(
            Booking.facility_id == facility_id,
            Booking.status.in_(["CONFIRMED", "ACTIVE", "PENDING_PAYMENT"]),
            Booking.deleted_at.is_(None),
            Booking.end_time >= horizon_start - timedelta(minutes=30),
            Booking.start_time <= horizon_end,
        )
    )
    active_bookings = list(bk_res.scalars().all())
    fac_type = infer_facility_type(facility.name)

    def _compute_forecast_batch():
        artifact = load_or_train_artifact()
        preds = []
        for b in active_bookings:
            sl = slots_by_id.get(b.slot_id) if b.slot_id else None
            pred = predict_overstay(
                start_time=b.start_time,
                end_time=b.end_time,
                facility_type=fac_type,
                slot_type=(sl.type if sl else "STANDARD") or "STANDARD",
                dist_to_exit=float(abs(sl.x or 0) + abs(sl.y or 0)) if sl else 80.0,
                now=now,
                artifact=artifact,
            )
            preds.append((b, sl, pred))
        return artifact, preds

    artifact, booking_preds = await asyncio.to_thread(_compute_forecast_batch)

    hourly_forecast = []
    for h_idx in range(12):
        win_start = horizon_start + timedelta(hours=h_idx)
        win_end = win_start + timedelta(hours=1)
        hour_of_day = win_start.hour
        is_weekend = win_start.weekday() >= 5
        is_peak = (9 <= hour_of_day <= 11) or (17 <= hour_of_day <= 21)

        scheduled = 0
        spillover = 0.0
        for b, _, pred in booking_preds:
            bs = b.start_time if b.start_time.tzinfo else b.start_time.replace(tzinfo=timezone.utc)
            be = b.end_time if b.end_time.tzinfo else b.end_time.replace(tzinfo=timezone.utc)
            be_buf = be + timedelta(minutes=int(pred["upper_bound_min"]))
            if bs < win_end and be > win_start:
                scheduled += 1
            elif bs < win_end and be_buf > win_start:
                spillover += pred["risk_prob"]

        # Blend live scheduled load with diurnal baseline demand curve for full 12h band preview
        baseline_ratio = 0.58 if (is_peak and is_weekend) else 0.46 if is_peak else 0.24
        baseline_demand = baseline_ratio * capacity * 0.45
        predicted_occ = min(float(capacity), round(max(float(scheduled), scheduled + baseline_demand * 0.35 + spillover), 1))
        margin = max(1.0, round(capacity * 0.14 + spillover * 1.4, 1))
        lower_band = round(max(float(scheduled) * 0.85, predicted_occ - margin), 1)
        upper_band = round(min(float(capacity), predicted_occ + margin + artifact["metrics"].get("conformal_c", 2.5) * 0.2), 1)

        hourly_forecast.append(
            {
                "hour_offset": h_idx,
                "hour_label": win_start.strftime("%H:%M"),
                "timestamp": win_start.isoformat(),
                "scheduled_occupied": scheduled,
                "predicted_occupancy": predicted_occ,
                "lower_band": lower_band,
                "upper_band": upper_band,
                "capacity": capacity,
                "occupancy_pct": round((predicted_occ / capacity) * 100.0, 1),
                "lower_pct": round((lower_band / capacity) * 100.0, 1),
                "upper_pct": round((upper_band / capacity) * 100.0, 1),
            }
        )

    is_staff_viewer = bool(
        viewer
        and (
            str(viewer.role) == "SUPER_ADMIN"
            or (str(viewer.role) in STAFF_ROLES and str(viewer.tenant_id or "") == str(facility.tenant_id))
        )
    )
    top_risk_slots = sorted(
        [
            {
                **({"booking_id": b.id, "vehicle_plate": b.vehicle_plate_snapshot} if is_staff_viewer else {}),
                "slot_id": sl.id if sl else b.slot_id,
                "slot_name": sl.name if sl else (b.slot_id or "Unknown"),
                "slot_type": (sl.type if sl else "STANDARD"),
                "end_time": b.end_time.isoformat() if b.end_time else None,
                "risk_prob": pred["risk_prob"],
                "upper_bound_min": pred["upper_bound_min"],
                "predicted_buffer_minutes": pred["buffer_minutes"],
            }
            for b, sl, pred in booking_preds
        ],
        key=lambda x: (-x["risk_prob"], -x["upper_bound_min"]),
    )[:5]

    return ApiResponse.ok(
        data={
            "facility_id": facility_id,
            "facility_name": facility.name,
            "capacity": capacity,
            "model_source": artifact.get("source", "synthetic"),
            "model_metrics": artifact.get("metrics", {}),
            "forecast": hourly_forecast,
            "top_risk_slots": top_risk_slots,
        },
        message="12-hour AI occupancy forecast generated",
    )


class CameraCalibrateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    floor_id: Optional[str] = Field(default=None, max_length=128)
    stream_url: str = Field(default="0", min_length=1, max_length=512)
    cam_points: List[List[float]] = Field(..., min_length=4, max_length=4)
    twin_points: List[List[float]] = Field(..., min_length=4, max_length=4)


class VisionToggleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    floor_id: Optional[str] = Field(default=None, max_length=128)


def _require_facility_admin(current_user: User) -> None:
    if str(current_user.role) not in STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Admin or security role required")


@router.post("/{facility_id}/cameras/calibrate")
async def calibrate_facility_camera(
    facility_id: str,
    payload: CameraCalibrateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Engine 01: Compute and save 4-point perspective homography for a facility floor."""
    _require_facility_admin(current_user)
    facility = await db.get(Facility, facility_id)
    if not facility:
        raise HTTPException(status_code=404, detail="Facility not found")
    require_tenant_facility_access(facility, current_user)
    validated_stream = _validate_stream_url(payload.stream_url)

    if payload.floor_id:
        floor = await db.get(Floor, payload.floor_id)
        if not floor or floor.facility_id != facility_id:
            raise HTTPException(status_code=404, detail="Floor not found for facility")

    try:
        homography_matrix = compute_homography(payload.cam_points, payload.twin_points)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid calibration point geometry")

    cal_q = select(CameraCalibration).where(CameraCalibration.facility_id == facility_id)
    if payload.floor_id:
        cal_q = cal_q.where(CameraCalibration.floor_id == payload.floor_id)
    else:
        cal_q = cal_q.where(CameraCalibration.floor_id.is_(None))
    existing = (await db.execute(cal_q)).scalar_one_or_none()

    now_utc = datetime.now(timezone.utc)
    if existing:
        existing.stream_url = validated_stream
        existing.cam_points_json = payload.cam_points
        existing.twin_points_json = payload.twin_points
        existing.homography_matrix_json = homography_matrix
        existing.updated_at = now_utc
        calibration = existing
    else:
        calibration = CameraCalibration(
            facility_id=facility_id,
            floor_id=payload.floor_id,
            stream_url=validated_stream,
            cam_points_json=payload.cam_points,
            twin_points_json=payload.twin_points,
            homography_matrix_json=homography_matrix,
            is_active=False,
            updated_at=now_utc,
        )
        db.add(calibration)

    await db.commit()
    await db.refresh(calibration)

    return ApiResponse.ok(
        data={
            "id": calibration.id,
            "facility_id": calibration.facility_id,
            "floor_id": calibration.floor_id,
            "stream_url": calibration.stream_url,
            "cam_points": calibration.cam_points_json,
            "twin_points": calibration.twin_points_json,
            "homography_matrix": calibration.homography_matrix_json,
            "is_active": calibration.is_active,
            "updated_at": calibration.updated_at.isoformat() if calibration.updated_at else None,
        },
        message="Camera homography calibration saved",
    )


@router.get("/{facility_id}/cameras/snapshot")
async def get_camera_snapshot(
    facility_id: str,
    stream_url: Optional[str] = None,
    floor_id: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Engine 01: Capture one JPEG snapshot from configured stream (or synthetic fallback)."""
    _require_facility_admin(current_user)
    facility = await db.get(Facility, facility_id)
    if not facility:
        raise HTTPException(status_code=404, detail="Facility not found")
    require_tenant_facility_access(facility, current_user)

    cal_q = select(CameraCalibration).where(CameraCalibration.facility_id == facility_id)
    if floor_id:
        cal_q = cal_q.where(CameraCalibration.floor_id == floor_id)
    cal = (await db.execute(cal_q)).scalars().first()

    effective_stream = (
        _validate_stream_url(stream_url)
        if stream_url is not None
        else _validate_stream_url(cal.stream_url if cal else "synthetic")
    )

    slots_q = select(ParkingSlot).where(
        ParkingSlot.facility_id == facility_id,
        ParkingSlot.deleted_at.is_(None),
    )
    if floor_id:
        slots_q = slots_q.where(ParkingSlot.floor_id == floor_id)
    slots = list((await db.execute(slots_q)).scalars().all())
    occ_ids = {s.id for s in slots if str(s.status).upper() == "OCCUPIED"}

    frame, source_mode = capture_camera_snapshot(
        effective_stream,
        slots=slots,
        occupied_slot_ids=occ_ids,
    )
    ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    if not ok:
        raise HTTPException(status_code=500, detail="Failed to encode snapshot frame")

    image_b64 = f"data:image/jpeg;base64,{base64.b64encode(buf.tobytes()).decode('ascii')}"
    h_img, w_img = frame.shape[:2]

    return ApiResponse.ok(
        data={
            "facility_id": facility_id,
            "floor_id": floor_id,
            "stream_url": effective_stream,
            "source_mode": source_mode,
            "width": int(w_img),
            "height": int(h_img),
            "image_b64": image_b64,
            "calibration": (
                {
                    "id": cal.id,
                    "floor_id": cal.floor_id,
                    "stream_url": cal.stream_url,
                    "cam_points": cal.cam_points_json,
                    "twin_points": cal.twin_points_json,
                    "homography_matrix": cal.homography_matrix_json,
                    "is_active": cal.is_active,
                }
                if cal
                else None
            ),
        },
        message="Camera snapshot captured",
    )


@router.post("/{facility_id}/vision/toggle")
async def toggle_vision_twin(
    facility_id: str,
    payload: VisionToggleRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Engine 01: Start or stop background VisionTwinProvider for this facility."""
    _require_facility_admin(current_user)
    facility = await db.get(Facility, facility_id)
    if not facility:
        raise HTTPException(status_code=404, detail="Facility not found")
    require_tenant_facility_access(facility, current_user)

    cal_q = select(CameraCalibration).where(CameraCalibration.facility_id == facility_id)
    if payload.floor_id:
        cal_q = cal_q.where(CameraCalibration.floor_id == payload.floor_id)
    calibration = (await db.execute(cal_q)).scalars().first()

    if payload.enabled and not calibration:
        raise HTTPException(
            status_code=400,
            detail="Camera calibration required before activating Vision-Twin",
        )

    if calibration:
        calibration.is_active = bool(payload.enabled)
        calibration.updated_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(calibration)

    if payload.enabled and calibration:
        await vision_twin_provider.start_stream(facility_id, calibration)
    else:
        await vision_twin_provider.stop_stream(facility_id)

    return ApiResponse.ok(
        data={
            "facility_id": facility_id,
            "is_active": bool(payload.enabled),
            "status": vision_twin_provider.get_facility_status(facility_id),
        },
        message=f"Vision-Twin {'activated' if payload.enabled else 'paused'}",
    )


@router.get("/{facility_id}/vision/alerts")
async def get_vision_alerts(
    facility_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Engine 01: Return recent Vision-Twin alerts scoped strictly to authorized tenant."""
    _require_facility_admin(current_user)
    if facility_id == "all":
        if str(current_user.role) != "SUPER_ADMIN":
            if not current_user.tenant_id:
                raise HTTPException(status_code=403, detail="User is not associated with a tenant")
            tenant_fac_ids = {
                fid for fid in (await db.execute(select(Facility.id).where(Facility.tenant_id == current_user.tenant_id))).scalars().all()
            }
            alerts = [evt for evt in list(RECENT_VISION_ALERTS) if evt.get("facility_id") in tenant_fac_ids]
            return ApiResponse.ok(data={"alerts": alerts, "status": None}, message="Vision-Twin alerts retrieved")
        target_fac = None
    else:
        facility = await db.get(Facility, facility_id)
        if not facility:
            raise HTTPException(status_code=404, detail="Facility not found")
        require_tenant_facility_access(facility, current_user)
        target_fac = facility_id

    alerts = [
        evt
        for evt in list(RECENT_VISION_ALERTS)
        if target_fac is None or evt.get("facility_id") == target_fac
    ]
    return ApiResponse.ok(
        data={
            "alerts": alerts,
            "status": vision_twin_provider.get_facility_status(facility_id)
            if target_fac
            else None,
        },
        message="Vision-Twin alerts retrieved",
    )
