"""
ParkEase AI — Slot API Endpoints
Slot availability with rich filters + Digital Twin initial REST state.

HTTP Status Codes:
    200  OK — slots/twin data retrieved
    400  Bad Request — invalid filters
    401  Unauthorized — Digital Twin requires auth
    403  Forbidden — no active booking for this slot
    404  Not Found — slot not found
"""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from datetime import datetime, timezone
from typing import Optional
import asyncio
import logging
import math

from app.core.database import get_db
from app.api.deps import get_current_user, get_optional_current_user, ApiResponse
from app.ml.overstay_forecaster import infer_facility_type, predict_overstay
from app.models.user import User
from app.models.facility import Facility, Floor
from app.models.slot import ParkingSlot
from app.repositories.slot_repository import SlotRepository
from app.repositories.booking_repository import BookingRepository
from app.services.digital_twin_service import DigitalTwinService
from app.schemas.slot import SlotWithAvailability, DigitalTwinState
from app.core.enums import ACTIVE_BOOKING_STATUSES

router = APIRouter()
logger = logging.getLogger(__name__)


async def _auto_sync_twin_slots(db: AsyncSession, facility_id: str):
    """
    If a facility has a Digital Twin draft but no slots in the DB,
    auto-extract and create the floors+slots so bookings work immediately.
    """
    fac_stmt = select(Facility).where(Facility.id == facility_id)
    fac_result = await db.execute(fac_stmt)
    facility = fac_result.scalar_one_or_none()
    if not facility or not facility.draft_digital_twin_json:
        return

    payload = facility.draft_digital_twin_json
    project = payload.get("project", {})
    floors = project.get("floors", [])
    if not floors:
        return

    total_capacity = 0
    for floor_data in floors:
        # Upsert Floor — make floor_id unique per facility to avoid PK collisions
        raw_floor_id = floor_data.get("id")
        # If the floor_id is generic (e.g. 'floor-1'), prefix with facility_id to make it unique
        floor_id = raw_floor_id
        if raw_floor_id and not raw_floor_id.startswith("fl_"):
            floor_id = f"fl_{facility_id[:8]}_{raw_floor_id}"
        
        floor_name = floor_data.get("name")
        level = floor_data.get("level", 1)
        objects = floor_data.get("objects", [])

        # Check if floor exists (try both raw and prefixed ID)
        stmt = select(Floor).where(Floor.id == floor_id, Floor.facility_id == facility_id)
        result = await db.execute(stmt)
        floor = result.scalar_one_or_none()
        
        if not floor:
            # Also check with raw ID in case it was already created with proper prefix
            stmt2 = select(Floor).where(Floor.id == raw_floor_id, Floor.facility_id == facility_id)
            result2 = await db.execute(stmt2)
            floor = result2.scalar_one_or_none()
            if floor:
                floor_id = raw_floor_id  # Use existing ID
        
        if not floor:
            floor = Floor(id=floor_id, facility_id=facility_id, name=floor_name, level=level)
            db.add(floor)
        else:
            floor.name = floor_name
            floor.level = level

        # Upsert Parking Slots
        slots_data = [obj for obj in objects if obj.get("layer") == "Parking Slots" or "slot" in obj.get("type", "")]

        # Delete existing slots for this floor (shouldn't be any, but just in case)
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
    await db.commit()
    logger.info(f"Auto-synced {total_capacity} slots from Digital Twin for facility {facility_id}")


@router.get(
    "/available",
    summary="Query available parking slots",
    description="Returns all slots for a facility with is_bookable flag computed from overlap queries. Supports filters: floor_id, slot_type, vehicle_type.",
    response_description="List of slots with availability status",
)
async def get_available_slots(
    facility_id: str = Query(..., description="Facility UUID"),
    floor_id: Optional[str] = Query(None, description="Filter by floor"),
    start_time: datetime = Query(..., description="Booking start (ISO 8601 UTC)"),
    end_time: datetime = Query(..., description="Booking end (ISO 8601 UTC)"),
    slot_type: Optional[str] = Query(None, description="STANDARD, EV, ACCESSIBLE, COMPACT, MOTORCYCLE"),
    vehicle_type: Optional[str] = Query(None, description="CAR, SUV, MOTORCYCLE, TRUCK"),
    db: AsyncSession = Depends(get_db),
):
    if end_time <= start_time:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="end_time must be after start_time",
        )

    repo = SlotRepository(db)
    results = repo.get_available_slots(
        facility_id=facility_id,
        floor_id=floor_id,
        start_time=start_time,
        end_time=end_time,
        slot_type=slot_type,
        vehicle_type=vehicle_type,
    )

    # Handle both coroutine and list returns
    if hasattr(results, '__await__'):
        results = await results

    # If no slots found, try auto-syncing from the facility's Digital Twin draft
    if len(results) == 0:
        logger.info(f"No slots found for facility {facility_id}, attempting auto-sync from Digital Twin...")
        await _auto_sync_twin_slots(db, facility_id)
        # Re-query after sync
        results = await repo.get_available_slots(
            facility_id=facility_id,
            floor_id=floor_id,
            start_time=start_time,
            end_time=end_time,
            slot_type=slot_type,
            vehicle_type=vehicle_type,
        )

    facility_obj = await db.get(Facility, facility_id)
    fac_base_rate = float(facility_obj.base_price_per_hour) if (facility_obj and facility_obj.base_price_per_hour is not None) else None

    slots_data = []
    for slot, is_bookable, floor_name in results:
        slot_rate = slot.price_per_hour
        if fac_base_rate is not None and (
            slot_rate is None or (float(slot_rate) == 90.0 and fac_base_rate != 90.0 and str(slot.type or "").upper() != "VIP")
        ):
            slot_rate = fac_base_rate

        slots_data.append(
            SlotWithAvailability(
                id=slot.id,
                name=slot.name,
                type=slot.type or "STANDARD",
                status=slot.status or "AVAILABLE",
                price_per_hour=slot_rate,
                x=slot.x or 0,
                y=slot.y or 0,
                w=slot.w or 1,
                h=slot.h or 1,
                floor_id=slot.floor_id,
                floor_name=floor_name or "",
                is_bookable=bool(is_bookable) and slot.status == "AVAILABLE",
            ).model_dump()
        )

    return ApiResponse.ok(
        data=slots_data,
        message=f"Found {len(slots_data)} slots",
    )


@router.get(
    "/{slot_id}/twin",
    summary="Get Digital Twin initial state",
    description="Returns simulated telemetry for a slot. Requires an active booking on this slot.",
    response_description="Digital Twin state with telemetry data",
)
async def get_slot_twin(
    slot_id: str,
    booking_id: str = Query(..., description="Active booking ID for validation"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Validate booking ownership and active status
    booking_repo = BookingRepository(db)
    booking = await booking_repo.get_by_id(booking_id)

    if not booking or booking.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Booking not found",
        )

    if booking.slot_id != slot_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This booking is not for the requested slot",
        )

    now = datetime.now(booking.end_time.tzinfo) if booking.end_time.tzinfo else datetime.utcnow()
    is_active = (
        booking.status in [s.value for s in ACTIVE_BOOKING_STATUSES]
        and booking.end_time > now
    )

    if not is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Digital Twin is only available for active bookings",
        )

    # Get slot info
    slot_repo = SlotRepository(db)
    slot_info = await slot_repo.get_slot_with_floor(slot_id)
    if not slot_info:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Slot not found",
        )
    slot, floor_name = slot_info

    # Generate telemetry
    twin_service = DigitalTwinService()
    state = await twin_service.get_initial_state(
        slot_id=slot_id,
        slot_name=slot.name,
        floor_name=floor_name,
        booking_end_time=booking.end_time,
        vehicle_plate=booking.vehicle_plate_snapshot,
    )

    return ApiResponse.ok(
        data=state,
        message="Digital Twin state retrieved",
    )


class SlotRecommendRequest(BaseModel):
    facility_id: str
    start_time: datetime
    end_time: datetime
    vehicle_type: Optional[str] = "CAR"
    priority: Optional[str] = "balanced"  # balanced | fastest_exit | cheapest | lowest_risk


PRIORITY_WEIGHTS = {
    "balanced": (0.40, 0.25, 0.20, 0.15),
    "fastest_exit": (0.20, 0.55, 0.10, 0.15),
    "cheapest": (0.20, 0.15, 0.50, 0.15),
    "lowest_risk": (0.65, 0.15, 0.10, 0.10),
}


@router.post(
    "/recommend",
    summary="AI Slot Recommender (Engine 03)",
    description="Ranks available slots by 0-100 composite score combining LightGBM overstay risk, exit proximity, price fit, and vehicle type fit.",
)
async def recommend_slots(
    payload: SlotRecommendRequest,
    current_user: Optional[User] = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    if payload.end_time <= payload.start_time:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="end_time must be after start_time",
        )

    facility = await db.get(Facility, payload.facility_id)
    if not facility:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Facility not found")

    slot_repo = SlotRepository(db)
    results = await slot_repo.get_available_slots(
        facility_id=payload.facility_id,
        floor_id=None,
        start_time=payload.start_time,
        end_time=payload.end_time,
    )
    if len(results) == 0:
        await _auto_sync_twin_slots(db, payload.facility_id)
        results = await slot_repo.get_available_slots(
            facility_id=payload.facility_id,
            floor_id=None,
            start_time=payload.start_time,
            end_time=payload.end_time,
        )

    free_rows = [(s, fn) for s, is_bookable, fn in results if is_bookable and s.status == "AVAILABLE"]
    if not free_rows:
        return ApiResponse.ok(
            data={
                "facility_id": payload.facility_id,
                "facility_name": facility.name,
                "priority": payload.priority or "balanced",
                "recommendations": [],
                "best_slot": None,
            },
            message="No available slots for the requested window",
        )

    floors_res = await db.execute(select(Floor).where(Floor.facility_id == payload.facility_id))
    floors_by_id = {f.id: f for f in floors_res.scalars().all()}

    exit_xy_by_floor = {}
    for fid, fl in floors_by_id.items():
        ex, ey = 0.0, 0.0
        for obj in ((fl.layout_json or {}).get("objects") or []):
            if str(obj.get("type", "")).lower() in ("exit-gate", "exit"):
                ex = float(obj.get("x", 0) or 0) + float(obj.get("width", 0) or 0) / 2.0
                ey = float(obj.get("y", 0) or 0) + float(obj.get("height", 0) or 0) / 2.0
                break
        exit_xy_by_floor[fid] = (ex, ey)

    past_rate = 0.0
    if current_user:
        booking_repo = BookingRepository(db)
        past_rate = await booking_repo.get_user_past_overstay_rate(current_user.id)

    fac_type = infer_facility_type(facility.name)
    now = datetime.now(timezone.utc)
    priority_key = str(payload.priority or "balanced").lower()
    w_risk, w_walk, w_price, w_type = PRIORITY_WEIGHTS.get(priority_key, PRIORITY_WEIGHTS["balanced"])

    prices = [
        float(s.price_per_hour if s.price_per_hour is not None else (facility.base_price_per_hour or 30.0))
        for s, _ in free_rows
    ]
    min_price = min(prices)
    max_price = max(prices)

    dists = []
    for s, _ in free_rows:
        ex, ey = exit_xy_by_floor.get(s.floor_id, (0.0, 0.0))
        dists.append(math.hypot(float(s.x or 0) - ex, float(s.y or 0) - ey))
    max_dist = max(dists) if max(dists) > 0 else 1.0

    veh_norm = str(payload.vehicle_type or "CAR").strip().upper()

    def _build_recommendations_sync():
        recs = []
        for idx, (slot, floor_name) in enumerate(free_rows):
            dist = dists[idx]
            walk_norm = min(1.0, max(0.0, dist / max_dist)) if max_dist > 0 else 0.0
            price = prices[idx]
            price_fit = 1.0 if max_price == min_price else 1.0 - (price - min_price) / (max_price - min_price)

            stype = str(slot.type or "STANDARD").upper()
            if veh_norm in ("EV", "ELECTRIC") and stype == "EV":
                type_fit = 1.0
            elif veh_norm in ("MOTORCYCLE", "BIKE") and stype == "MOTORCYCLE":
                type_fit = 1.0
            elif veh_norm not in ("EV", "ELECTRIC", "MOTORCYCLE", "BIKE") and stype in ("STANDARD", "COMPACT", "VIP"):
                type_fit = 1.0 if stype in ("STANDARD", "VIP") else 0.85
            elif stype == "EV" and veh_norm not in ("EV", "ELECTRIC"):
                type_fit = 0.5
            else:
                type_fit = 0.65

            pred = predict_overstay(
                start_time=payload.start_time,
                end_time=payload.end_time,
                facility_type=fac_type,
                slot_type=stype,
                dist_to_exit=max(10.0, dist),
                user_past_overstay_rate=past_rate,
                now=now,
            )
            risk = pred["risk_prob"]
            raw_score = (
                w_risk * (1.0 - risk)
                + w_walk * (1.0 - walk_norm)
                + w_price * price_fit
                + w_type * type_fit
            )
            score = round(max(0.0, min(100.0, raw_score * 100.0)), 1)

            walk_meters = round(max(12.0, dist * 0.45), 0)
            risk_pct = round(risk * 100)
            reason_parts = [
                f"Low overstay risk ({risk_pct}%)" if risk_pct <= 25 else f"Overstay risk {risk_pct}% (upper +{int(round(pred['upper_bound_min']))}m)",
                f"{int(walk_meters)}m to exit",
                f"₹{int(round(price))}/hr",
                f"{stype} bay",
            ]
            recs.append(
                {
                    "slot_id": slot.id,
                    "slot_name": slot.name,
                    "floor_id": slot.floor_id,
                    "floor_name": floor_name or "",
                    "slot_type": stype,
                    "price_per_hour": round(price, 2),
                    "score": score,
                    "risk_prob": risk,
                    "predicted_upper_min": pred["upper_bound_min"],
                    "buffer_minutes": pred["buffer_minutes"],
                    "dist_to_exit": round(dist, 2),
                    "walk_distance_m": int(walk_meters),
                    "reason": " · ".join(reason_parts),
                    "score_breakdown": {
                        "safety_factor": round((1.0 - risk) * 100, 1),
                        "exit_proximity": round((1.0 - walk_norm) * 100, 1),
                        "price_fit": round(price_fit * 100, 1),
                        "type_fit": round(type_fit * 100, 1),
                    },
                }
            )
        return recs

    recommendations = await asyncio.to_thread(_build_recommendations_sync)

    recommendations.sort(key=lambda r: (-r["score"], r["risk_prob"], r["price_per_hour"]))

    return ApiResponse.ok(
        data={
            "facility_id": payload.facility_id,
            "facility_name": facility.name,
            "priority": priority_key,
            "recommendations": recommendations,
            "best_slot": recommendations[0] if recommendations else None,
        },
        message=f"Ranked {len(recommendations)} available slots",
    )
