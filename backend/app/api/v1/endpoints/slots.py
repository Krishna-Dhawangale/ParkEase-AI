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
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from datetime import datetime
from typing import Optional
import logging

from app.core.database import get_db
from app.api.deps import get_current_user, ApiResponse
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

            new_slot = ParkingSlot(
                id=slot_id,
                floor_id=floor_id,
                facility_id=facility_id,
                name=slot_name,
                status="AVAILABLE",
                type=slot_type,
                price_per_hour=slot_data.get("price", facility.base_price_per_hour),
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

    slots_data = []
    for slot, is_bookable, floor_name in results:
        slots_data.append(
            SlotWithAvailability(
                id=slot.id,
                name=slot.name,
                type=slot.type or "STANDARD",
                status=slot.status or "AVAILABLE",
                price_per_hour=slot.price_per_hour,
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
