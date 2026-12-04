"""
ParkEase AI — Slot Repository
Handles slot queries including availability computation with booking overlap checks.
"""
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_, not_, exists
from sqlalchemy.orm import selectinload
from typing import List, Optional, Tuple
from datetime import datetime, timedelta, timezone

from app.models.slot import ParkingSlot
from app.models.booking import Booking
from app.models.facility import Floor
from app.core.enums import ACTIVE_BOOKING_STATUSES, SlotPhysicalStatus


class SlotRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_available_slots(
        self,
        facility_id: str,
        floor_id: Optional[str],
        start_time: datetime,
        end_time: datetime,
        slot_type: Optional[str] = None,
        vehicle_type: Optional[str] = None,
    ) -> List[Tuple[ParkingSlot, bool, str]]:
        """
        Returns all slots for a facility/floor with is_bookable computed:
          slot.status = AVAILABLE
          AND NOT EXISTS (overlapping active/pending booking using end_time + predicted_buffer_minutes)
          AND slot not soft-deleted

        Returns list of (ParkingSlot, is_bookable: bool, floor_name: str).
        """
        now = datetime.now(timezone.utc)
        req_start = start_time if start_time.tzinfo else start_time.replace(tzinfo=timezone.utc)
        req_end = end_time if end_time.tzinfo else end_time.replace(tzinfo=timezone.utc)
        active_statuses = [s.value for s in ACTIVE_BOOKING_STATUSES]

        stmt = (
            select(ParkingSlot, Floor.name)
            .join(Floor, ParkingSlot.floor_id == Floor.id)
            .where(
                ParkingSlot.facility_id == facility_id,
                ParkingSlot.deleted_at.is_(None),
            )
        )

        if floor_id:
            stmt = stmt.where(ParkingSlot.floor_id == floor_id)
        if slot_type:
            stmt = stmt.where(ParkingSlot.type == slot_type)

        stmt = stmt.order_by(ParkingSlot.name)
        slots_result = await self.db.execute(stmt)
        slot_rows = slots_result.all()

        # Fetch potentially overlapping active/overstaying bookings within max 30-min predicted buffer
        min_end_cutoff = req_start - timedelta(minutes=30)
        bk_stmt = select(
            Booking.slot_id,
            Booking.status,
            Booking.start_time,
            Booking.end_time,
            Booking.predicted_buffer_minutes,
            Booking.check_out_time,
        ).where(
            Booking.facility_id == facility_id,
            Booking.status.in_(active_statuses),
            Booking.start_time < req_end,
            (Booking.end_time > min_end_cutoff) | (Booking.status == "OVERSTAYING"),
            Booking.deleted_at.is_(None),
            Booking.slot_id.isnot(None),
            ~and_(
                Booking.status == "PENDING_PAYMENT",
                Booking.payment_expires_at.isnot(None),
                Booking.payment_expires_at < now,
            ),
        )
        bk_res = await self.db.execute(bk_stmt)

        blocked_slot_ids = set()
        for b_sid, b_status, b_start, b_end, buf_min, co_time in bk_res.all():
            bs = b_start if b_start.tzinfo else b_start.replace(tzinfo=timezone.utc)
            be = b_end if b_end.tzinfo else b_end.replace(tzinfo=timezone.utc)
            effective_end = be + timedelta(minutes=int(buf_min or 0))
            if b_status == "OVERSTAYING" and co_time is None:
                effective_end = max(effective_end, now + timedelta(minutes=15))
            if bs < req_end and effective_end > req_start:
                blocked_slot_ids.add(b_sid)

        return [
            (slot, (slot.id not in blocked_slot_ids) and slot.status == SlotPhysicalStatus.AVAILABLE.value, floor_name)
            for slot, floor_name in slot_rows
        ]

    async def get_slot_by_id(self, slot_id: str) -> Optional[ParkingSlot]:
        """Get a single slot by ID."""
        result = await self.db.execute(
            select(ParkingSlot).where(ParkingSlot.id == slot_id, ParkingSlot.deleted_at.is_(None))
        )
        return result.scalars().first()

    async def get_slot_for_update(self, slot_id: str) -> Optional[ParkingSlot]:
        """
        SELECT ... FOR UPDATE NOWAIT — locks the row for atomic booking transaction.
        Raises OperationalError if another transaction holds the lock.
        """
        result = await self.db.execute(
            select(ParkingSlot)
            .where(ParkingSlot.id == slot_id, ParkingSlot.deleted_at.is_(None))
            .with_for_update(nowait=True)
        )
        return result.scalars().first()

    async def get_slot_with_floor(self, slot_id: str) -> Optional[Tuple[ParkingSlot, str]]:
        """Get slot with its floor name for display."""
        result = await self.db.execute(
            select(ParkingSlot, Floor.name)
            .join(Floor, ParkingSlot.floor_id == Floor.id)
            .where(ParkingSlot.id == slot_id, ParkingSlot.deleted_at.is_(None))
        )
        return result.first()
