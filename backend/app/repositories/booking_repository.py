"""
ParkEase AI — Booking Repository
Handles booking CRUD with row-level locking and atomic operations.
"""
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_, update, func
from sqlalchemy.orm import selectinload
from typing import List, Optional
from datetime import datetime, timedelta, timezone

from app.models.booking import Booking
from app.models.slot import ParkingSlot
from app.models.facility import Facility, Floor
from app.models.vehicle import Vehicle
from app.core.enums import BookingStatus, ACTIVE_BOOKING_STATUSES

import logging

logger = logging.getLogger(__name__)


class BookingRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def check_overlap(
        self,
        slot_id: str,
        start_time: datetime,
        end_time: datetime,
        exclude_booking_id: Optional[str] = None,
    ) -> bool:
        """
        Check if any active booking overlaps [start_time, end_time) on this slot,
        accounting for each existing booking's `end_time + predicted_buffer_minutes`.
        Excludes expired PENDING_PAYMENT holds.
        Returns True if overlap exists (slot is NOT available).
        """
        now = datetime.now(timezone.utc)
        req_start = start_time if start_time.tzinfo else start_time.replace(tzinfo=timezone.utc)
        req_end = end_time if end_time.tzinfo else end_time.replace(tzinfo=timezone.utc)
        active_statuses = [s.value for s in ACTIVE_BOOKING_STATUSES]

        # Prefilter within max possible 30-min overstay buffer in SQL (plus live OVERSTAYING bookings)
        min_end_cutoff = req_start - timedelta(minutes=30)
        stmt = (
            select(
                Booking.id,
                Booking.status,
                Booking.start_time,
                Booking.end_time,
                Booking.predicted_buffer_minutes,
                Booking.check_out_time,
            )
            .where(
                Booking.slot_id == slot_id,
                Booking.status.in_(active_statuses),
                Booking.start_time < req_end,
                (Booking.end_time > min_end_cutoff) | (Booking.status == BookingStatus.OVERSTAYING.value),
                Booking.deleted_at.is_(None),
                ~and_(
                    Booking.status == BookingStatus.PENDING_PAYMENT.value,
                    Booking.payment_expires_at.isnot(None),
                    Booking.payment_expires_at < now,
                ),
            )
        )

        if exclude_booking_id:
            stmt = stmt.where(Booking.id != exclude_booking_id)

        result = await self.db.execute(stmt)
        for _, b_status, b_start, b_end, buf_min, co_time in result.all():
            bs = b_start if b_start.tzinfo else b_start.replace(tzinfo=timezone.utc)
            be = b_end if b_end.tzinfo else b_end.replace(tzinfo=timezone.utc)
            effective_end = be + timedelta(minutes=int(buf_min or 0))
            if b_status == BookingStatus.OVERSTAYING.value and co_time is None:
                effective_end = max(effective_end, now + timedelta(minutes=15))
            if bs < req_end and effective_end > req_start:
                return True
        return False

    async def has_next_booking(
        self,
        slot_id: str,
        after_time: datetime,
        exclude_booking_id: Optional[str] = None,
    ) -> bool:
        """Return True if any non-expired active booking starts at or after `after_time` on this slot."""
        now = datetime.now(timezone.utc)
        active_statuses = [s.value for s in ACTIVE_BOOKING_STATUSES]
        stmt = select(func.count()).where(
            Booking.slot_id == slot_id,
            Booking.status.in_(active_statuses),
            Booking.start_time >= after_time,
            Booking.deleted_at.is_(None),
            ~and_(
                Booking.status == BookingStatus.PENDING_PAYMENT.value,
                Booking.payment_expires_at.isnot(None),
                Booking.payment_expires_at < now,
            ),
        )
        if exclude_booking_id:
            stmt = stmt.where(Booking.id != exclude_booking_id)
        res = await self.db.execute(stmt)
        return (res.scalar_one() or 0) > 0

    async def get_user_past_overstay_rate(self, user_id: str) -> float:
        """Compute fraction of completed bookings where user overstayed > 10 min, capped to [0, 1]."""
        stmt = select(Booking.end_time, Booking.check_out_time, Booking.overstay_minutes).where(
            Booking.user_id == user_id,
            Booking.status == BookingStatus.COMPLETED.value,
            Booking.deleted_at.is_(None),
        )
        res = await self.db.execute(stmt)
        rows = res.all()
        if not rows:
            return 0.0
        overstays = 0
        for b_end, co_time, om in rows:
            if (om or 0) > 10:
                overstays += 1
            elif co_time and b_end:
                be = b_end if b_end.tzinfo else b_end.replace(tzinfo=timezone.utc)
                co = co_time if co_time.tzinfo else co_time.replace(tzinfo=timezone.utc)
                if (co - be).total_seconds() / 60.0 > 10.0:
                    overstays += 1
        return min(1.0, max(0.0, overstays / len(rows)))

    async def create(self, booking: Booking) -> Booking:
        """Insert a new booking record."""
        self.db.add(booking)
        await self.db.flush()
        await self.db.refresh(booking)
        logger.info(f"BookingCreated: id={booking.id} slot={booking.slot_id} user={booking.user_id} status={booking.status}")
        return booking

    async def get_by_id(self, booking_id: str) -> Optional[Booking]:
        """Get a single booking by ID with relationships loaded."""
        stmt = (
            select(Booking)
            .where(Booking.id == booking_id, Booking.deleted_at.is_(None))
            .options(
                selectinload(Booking.slot),
                selectinload(Booking.facility),
                selectinload(Booking.vehicle),
                selectinload(Booking.user),
            )
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_user_bookings(self, user_id: str) -> List[Booking]:
        """
        Fetch all bookings for a user, eager-loading slot + facility + vehicle.
        Ordered by start_time DESC (most recent first).
        """
        stmt = (
            select(Booking)
            .where(Booking.user_id == user_id, Booking.deleted_at.is_(None))
            .options(
                selectinload(Booking.slot),
                selectinload(Booking.facility),
                selectinload(Booking.vehicle),
                selectinload(Booking.user),
            )
            .order_by(Booking.created_at.desc(), Booking.start_time.desc())
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_tenant_bookings(self, tenant_id: str) -> List[Booking]:
        """
        Fetch all bookings for facilities owned by a specific tenant.
        Ordered by start_time DESC.
        """
        stmt = (
            select(Booking)
            .join(Facility, Booking.facility_id == Facility.id)
            .where(
                Facility.tenant_id == tenant_id,
                Booking.deleted_at.is_(None)
            )
            .options(
                selectinload(Booking.slot),
                selectinload(Booking.facility),
                selectinload(Booking.vehicle),
                selectinload(Booking.user),
            )
            .order_by(Booking.created_at.desc(), Booking.start_time.desc())
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def confirm_booking(self, booking_id: str) -> Optional[Booking]:
        """Transition PENDING_PAYMENT → CONFIRMED."""
        booking = await self.get_by_id(booking_id)
        if not booking:
            return None
        if booking.status != BookingStatus.PENDING_PAYMENT.value:
            return None

        booking.status = BookingStatus.CONFIRMED.value
        booking.payment_expires_at = None  # No longer relevant
        booking.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        await self.db.refresh(booking)
        logger.info(f"PaymentConfirmed: id={booking.id} slot={booking.slot_id}")
        return booking

    async def cancel_booking(
        self, booking_id: str, user_id: str, reason: str
    ) -> Optional[Booking]:
        """Cancel a booking. Validates ownership."""
        booking = await self.get_by_id(booking_id)
        if not booking or booking.user_id != user_id:
            return None
        if booking.status in (BookingStatus.COMPLETED.value, BookingStatus.CANCELLED.value):
            return None

        booking.status = BookingStatus.CANCELLED.value
        booking.cancelled_at = datetime.now(timezone.utc)
        booking.cancellation_reason = reason
        booking.updated_by = user_id
        booking.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        await self.db.refresh(booking)
        logger.info(f"BookingCancelled: id={booking.id} reason={reason}")
        return booking

    async def cleanup_stale(self) -> int:
        """
        Batch cleanup:
        1. Expire PENDING_PAYMENT bookings past their payment_expires_at -> CANCELLED
        2. Auto-complete past-endtime CONFIRMED bookings that never checked in (no-shows) -> COMPLETED
        3. Transition checked-in ACTIVE bookings past end_time + grace -> OVERSTAYING and refresh growing overstay fee
        """
        from app.core.config import settings
        from app.services.pricing_service import PricingService

        now = datetime.now(timezone.utc)
        count = 0

        # 1. Expired payment holds
        stmt1 = (
            update(Booking)
            .where(
                Booking.status == BookingStatus.PENDING_PAYMENT.value,
                Booking.payment_expires_at.isnot(None),
                Booking.payment_expires_at < now,
                Booking.deleted_at.is_(None),
            )
            .values(
                status=BookingStatus.CANCELLED.value,
                cancelled_at=now,
                cancellation_reason="Payment TTL expired",
                updated_at=now,
            )
        )
        result1 = await self.db.execute(stmt1)
        count += result1.rowcount
        if result1.rowcount > 0:
            logger.info(f"PaymentExpired: {result1.rowcount} bookings cancelled")

        # 2. Past-endtime CONFIRMED bookings (never checked in) -> COMPLETED
        stmt2 = (
            update(Booking)
            .where(
                Booking.status == BookingStatus.CONFIRMED.value,
                Booking.check_in_time.is_(None),
                Booking.end_time < now,
                Booking.deleted_at.is_(None),
            )
            .values(status=BookingStatus.COMPLETED.value, updated_at=now)
        )
        result2 = await self.db.execute(stmt2)
        count += result2.rowcount
        if result2.rowcount > 0:
            logger.info(f"BookingsCompleted: {result2.rowcount} un-entered bookings auto-completed")

        # 3. Checked-in ACTIVE/OVERSTAYING bookings past end_time + grace -> OVERSTAYING with growing fee
        grace_cutoff = now - timedelta(minutes=settings.OVERSTAY_GRACE_MINUTES)
        stmt3 = (
            select(Booking)
            .where(
                Booking.status.in_([BookingStatus.ACTIVE.value, BookingStatus.OVERSTAYING.value]),
                Booking.check_in_time.isnot(None),
                Booking.check_out_time.is_(None),
                Booking.end_time < grace_cutoff,
                Booking.deleted_at.is_(None),
            )
            .options(selectinload(Booking.slot), selectinload(Booking.facility))
        )
        overstay_rows = (await self.db.execute(stmt3)).scalars().all()
        overstay_updated = 0
        for b in overstay_rows:
            slot_rate = (
                b.slot.price_per_hour
                if b.slot and b.slot.price_per_hour is not None
                else (b.facility.base_price_per_hour if b.facility else 30.0)
            )
            over_min, over_fee = PricingService.calculate_overstay(
                end_time=b.end_time,
                checkout_time=now,
                slot_rate=slot_rate,
                grace_minutes=settings.OVERSTAY_GRACE_MINUTES,
                multiplier=settings.OVERSTAY_RATE_MULTIPLIER,
            )
            if over_min > 0:
                paid_amt = float(getattr(b, "overstay_paid_amount", 0.0) or 0.0)
                fee_due = round(max(0.0, over_fee - paid_amt), 2) > 0
                if (
                    b.status != BookingStatus.OVERSTAYING.value
                    or b.overstay_minutes != over_min
                    or b.overstay_fee != over_fee
                    or bool(b.payment_due) != fee_due
                ):
                    b.status = BookingStatus.OVERSTAYING.value
                    b.overstay_minutes = over_min
                    b.overstay_fee = over_fee
                    b.payment_due = fee_due
                    b.updated_at = now
                    overstay_updated += 1
        if overstay_updated > 0:
            count += overstay_updated
            logger.info(f"BookingsOverstaying: {overstay_updated} bookings updated")

        return count
