"""
ParkEase AI — Booking Service
Orchestrates the complete booking lifecycle with structured logging.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import uuid4
import asyncio
import logging
import secrets

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import OperationalError, DBAPIError
from fastapi import HTTPException, status

from app.models.booking import Booking
from app.models.vehicle import Vehicle
from app.models.facility import Facility
from app.repositories.booking_repository import BookingRepository
from app.repositories.slot_repository import SlotRepository
from app.services.pricing_service import PricingService
from app.ml.overstay_forecaster import infer_facility_type, predict_overstay
from app.schemas.booking import (
    BookingCreateRequest,
    BookingResponse,
    MyBookingsResponse,
)
from app.core.enums import BookingStatus, SlotPhysicalStatus, ACTIVE_BOOKING_STATUSES
from app.core.config import settings

logger = logging.getLogger(__name__)


async def generate_unique_facility_otp(
    db: AsyncSession,
    facility_id: str,
    exclude_codes: Optional[set[str]] = None,
) -> str:
    """Generate a 4-digit OTP distinct from open entry/exit OTPs in the same facility."""
    open_statuses = [s.value for s in ACTIVE_BOOKING_STATUSES]
    stmt = select(Booking.gate_otp, Booking.exit_otp).where(
        Booking.facility_id == facility_id,
        Booking.status.in_(open_statuses),
        Booking.deleted_at.is_(None),
    )
    rows = (await db.execute(stmt)).all()
    used = set(exclude_codes or ())
    for g_otp, e_otp in rows:
        if g_otp:
            used.add(str(g_otp))
        if e_otp:
            used.add(str(e_otp))

    for _ in range(100):
        candidate = str(secrets.randbelow(9000) + 1000)
        if candidate not in used:
            return candidate
    return str(secrets.randbelow(9000) + 1000)


class BookingService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.booking_repo = BookingRepository(db)
        self.slot_repo = SlotRepository(db)

    async def create_booking(
        self, user_id: str, request: BookingCreateRequest
    ) -> BookingResponse:
        """
        Create a booking as PENDING_PAYMENT with 5-minute TTL.

        Steps:
        1. Validate vehicle belongs to user
        2. Lock slot row (SELECT FOR UPDATE NOWAIT)
        3. Check slot is physically AVAILABLE (not MAINTENANCE)
        4. Check no overlapping active bookings
        5. Calculate total via PricingService
        6. Insert booking with PENDING_PAYMENT + payment_expires_at
        7. Return BookingResponse

        Raises HTTPException(409) on slot conflict or lock contention.
        """
        # 0. Reject bookings whose entry time has already passed (> 5 min grace)
        now_check = datetime.now(timezone.utc)
        req_start = request.start_time if request.start_time.tzinfo else request.start_time.replace(tzinfo=timezone.utc)
        req_end = request.end_time if request.end_time.tzinfo else request.end_time.replace(tzinfo=timezone.utc)
        if req_start < now_check - timedelta(minutes=5):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Booking time has already passed. Please book for a different date and time.",
            )
        if req_end <= req_start:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Exit time must be after entry time.",
            )

        # 1. Validate owned vehicle (reject IDOR on foreign vehicle_id; auto-provision if caller lacks any vehicle)
        vehicle = None
        if request.vehicle_id and request.vehicle_id != "demo-vehicle-id":
            vehicle = await self.db.get(Vehicle, request.vehicle_id)
            if vehicle and vehicle.user_id != user_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Selected vehicle does not belong to you",
                )

        if not vehicle:
            stmt = select(Vehicle).where(Vehicle.user_id == user_id)
            res = await self.db.execute(stmt)
            vehicle = res.scalars().first()

            if not vehicle:
                plate = request.vehicle_id if (request.vehicle_id and request.vehicle_id != "demo-vehicle-id" and not request.vehicle_id.startswith("v-")) else "MH 40 GD 3868"
                vehicle = Vehicle(
                    id=request.vehicle_id if (request.vehicle_id and request.vehicle_id.startswith("v-")) else f"veh_{uuid4().hex[:10]}",
                    user_id=user_id,
                    license_plate=plate,
                    make="Maruti Suzuki",
                    model="Desire",
                    color="White",
                    type="Hatchback",
                    is_default=True,
                    created_at=datetime.now(timezone.utc),
                )
                self.db.add(vehicle)
                await self.db.flush()
                logger.info(f"VehicleAutoProvisioned: id={vehicle.id} user={user_id}")

        # 2. Lock the slot row
        try:
            slot = await self.slot_repo.get_slot_for_update(request.slot_id)
        except DBAPIError as e:
            # asyncpg wraps LockNotAvailableError inside DBAPIError
            if "LockNotAvailableError" in str(e) or "could not obtain lock" in str(e).lower():
                logger.warning(f"OverlapRejected: slot={request.slot_id} user={user_id} reason=lock_contention")
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This slot was just taken by another user. Please select a different slot.",
                )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database temporarily busy; please retry",
            )

        if not slot:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Slot not found",
            )
        if str(slot.facility_id) != str(request.facility_id) or str(slot.floor_id) != str(request.floor_id):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Slot does not belong to the specified facility or floor",
            )

        # 3. Check slot physical status
        if slot.status != SlotPhysicalStatus.AVAILABLE.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Slot is under {slot.status} and cannot be booked",
            )

        # 4. Check for overlapping bookings
        has_overlap = await self.booking_repo.check_overlap(
            request.slot_id, request.start_time, request.end_time
        )
        if has_overlap:
            logger.warning(f"OverlapRejected: slot={request.slot_id} user={user_id} reason=time_overlap")
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This slot is already booked for the selected time. Please choose a different slot or time.",
            )

        # 5. Calculate pricing (keep slot rate synced with facility base rate if legacy 90 placeholder)
        facility = await self.db.get(Facility, request.facility_id)
        base_rate = float(facility.base_price_per_hour) if (facility and facility.base_price_per_hour is not None) else 10.0
        effective_slot_rate = slot.price_per_hour
        if (
            effective_slot_rate is None
            or (float(effective_slot_rate) == 90.0 and base_rate != 90.0 and str(slot.type).upper() != "VIP")
        ):
            effective_slot_rate = base_rate

        subtotal_amount = PricingService.calculate_amount(
            price_per_hour=effective_slot_rate,
            start_time=request.start_time,
            end_time=request.end_time,
            base_facility_rate=base_rate,
        )
        try:
            _, total_amount, _ = PricingService.apply_coupon(subtotal_amount, getattr(request, "coupon_code", None))
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

        # 6. Compute Engine 03 predicted buffer ONLY when a next booking exists on this slot
        now = datetime.now(timezone.utc)
        has_next = await self.booking_repo.has_next_booking(request.slot_id, request.end_time)
        predicted_buffer = 0
        if has_next:
            past_rate = await self.booking_repo.get_user_past_overstay_rate(user_id)
            fac_type = infer_facility_type(facility.name if facility else "")
            import math
            dist_est = float(math.hypot(slot.x or 0, slot.y or 0)) or 80.0
            pred = await asyncio.to_thread(
                predict_overstay,
                start_time=request.start_time,
                end_time=request.end_time,
                facility_type=fac_type,
                slot_type=slot.type or "STANDARD",
                dist_to_exit=dist_est,
                user_past_overstay_rate=past_rate,
                now=now,
            )
            predicted_buffer = max(0, min(30, int(pred["buffer_minutes"])))

        # 7. Create booking
        booking_id = f"BK_{uuid4().hex}"
        booking = Booking(
            id=booking_id,
            user_id=user_id,
            facility_id=request.facility_id,
            floor_id=request.floor_id,
            slot_id=request.slot_id,
            vehicle_id=vehicle.id,
            vehicle_plate_snapshot=vehicle.license_plate,
            start_time=request.start_time,
            end_time=request.end_time,
            total_amount=total_amount,
            currency=facility.currency if facility else "INR",
            status=BookingStatus.PENDING_PAYMENT.value,
            payment_expires_at=now + timedelta(minutes=settings.BOOKING_PAYMENT_TTL_MINUTES),
            predicted_buffer_minutes=predicted_buffer,
            created_by=user_id,
            created_at=now,
            updated_at=now,
        )
        await self.booking_repo.create(booking)
        await self.db.commit()

        # 7. Build response
        return self._build_response(booking, slot_name=slot.name, facility_name=facility.name if facility else "")

    async def confirm_after_payment(
        self, booking_id: str, user_id: str
    ) -> BookingResponse:
        """
        Transition PENDING_PAYMENT → CONFIRMED after mock payment success.
        Generates QR gate pass token.
        """
        booking = await self.booking_repo.get_by_id(booking_id)
        if not booking or booking.user_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Booking not found",
            )

        if booking.status != BookingStatus.PENDING_PAYMENT.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Booking is {booking.status}, cannot confirm payment",
            )

        # Require a verified SUCCESS payment row for non-zero bookings
        if float(booking.total_amount or 0.0) > 0:
            from app.models.payment import Payment
            pay_stmt = select(Payment.id).where(
                Payment.booking_id == booking_id,
                Payment.transaction_status == "SUCCESS",
            )
            verified_pay = (await self.db.execute(pay_stmt)).first()
            if not verified_pay:
                raise HTTPException(
                    status_code=status.HTTP_402_PAYMENT_REQUIRED,
                    detail="Verified payment is required before confirming booking.",
                )

        # Check if payment TTL has expired
        now = datetime.now(timezone.utc)
        if booking.payment_expires_at and booking.payment_expires_at < now:
            booking.status = BookingStatus.CANCELLED.value
            booking.cancelled_at = now
            booking.cancellation_reason = "Payment TTL expired"
            await self.db.commit()
            logger.info(f"PaymentExpired: id={booking_id}")
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail="Payment window expired. Please create a new booking.",
            )

        # Generate unique 4-digit entry gate OTP for this facility (exit_otp generated at check-in)
        gate_otp = await generate_unique_facility_otp(self.db, booking.facility_id)

        # Confirm + generate QR token + entry OTP
        booking.status = BookingStatus.CONFIRMED.value
        booking.gate_otp = gate_otp
        booking.exit_otp = None
        booking.payment_expires_at = None
        booking.updated_by = user_id
        booking.updated_at = now

        # Build QR data with verification info
        slot_name = booking.slot.name if booking.slot else ""
        facility_name = booking.facility.name if booking.facility else ""
        owner_name = ""
        vehicle_model = ""
        vehicle_color = ""
        vehicle_plate = booking.vehicle_plate_snapshot or ""
        if hasattr(booking, 'user') and booking.user:
            owner_name = f"{booking.user.first_name or ''} {booking.user.last_name or ''}".strip()
        if hasattr(booking, 'vehicle') and booking.vehicle:
            vehicle_model = booking.vehicle.model or ""
            vehicle_color = booking.vehicle.color or ""

        # Store QR code token as just the booking ID for clean, scannable QR codes
        # The full verification data is accessible via GET /api/v1/bookings/verify-qr/{booking_id}
        booking.qr_code_token = booking.id

        await self.db.commit()
        await self.db.refresh(booking)
        logger.info(f"PaymentConfirmed: id={booking_id}")

        return self._build_response(booking, slot_name=slot_name, facility_name=facility_name)

    async def get_my_bookings(self, user_id: str) -> MyBookingsResponse:
        """
        Fetch and categorize user bookings cleanly without full-table cleanup scans on reads
        (lifespan TTL background loop runs BookingRepository.cleanup_stale() every 60s).
        """
        bookings = await self.booking_repo.get_user_bookings(user_id)
        now = datetime.now(timezone.utc)

        active = []
        past = []
        cancelled = []

        for b in bookings:
            slot_name = b.slot.name if b.slot else ""
            floor_name = ""
            facility_name = b.facility.name if b.facility else ""

            resp = self._build_response(b, slot_name=slot_name, facility_name=facility_name, floor_name=floor_name)

            if b.status == BookingStatus.CANCELLED.value:
                cancelled.append(resp)
            elif b.status in (
                BookingStatus.CONFIRMED.value,
                BookingStatus.ACTIVE.value,
                BookingStatus.OVERSTAYING.value,
                BookingStatus.PENDING_PAYMENT.value,
            ):
                # Open/active/overstaying bookings always show in Active tab until COMPLETED
                active.append(resp)
            else:
                past.append(resp)

        return MyBookingsResponse(active=active, past=past, cancelled=cancelled)

    async def get_tenant_bookings(self, tenant_id: str) -> list[BookingResponse]:
        """Fetch all bookings for a tenant's facilities."""
        bookings = await self.booking_repo.get_tenant_bookings(tenant_id)
        
        result = []
        for b in bookings:
            slot_name = b.slot.name if b.slot else ""
            floor_name = ""
            facility_name = b.facility.name if b.facility else ""
            resp = self._build_response(b, slot_name=slot_name, facility_name=facility_name, floor_name=floor_name)
            result.append(resp)
        return result

    async def cancel_booking(
        self, booking_id: str, user_id: str, reason: str
    ) -> BookingResponse:
        """Cancel a booking. Validates ownership and eligibility."""
        booking = await self.booking_repo.cancel_booking(booking_id, user_id, reason)
        if not booking:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Booking not found or cannot be cancelled",
            )
        await self.db.commit()

        slot_name = booking.slot.name if booking.slot else ""
        facility_name = booking.facility.name if booking.facility else ""
        return self._build_response(booking, slot_name=slot_name, facility_name=facility_name)

    async def get_booking(self, booking_id: str, user_id: str) -> BookingResponse:
        """Get a single booking by ID. Validates ownership."""
        booking = await self.booking_repo.get_by_id(booking_id)
        if not booking or booking.user_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Booking not found",
            )
        slot_name = booking.slot.name if booking.slot else ""
        facility_name = booking.facility.name if booking.facility else ""
        return self._build_response(booking, slot_name=slot_name, facility_name=facility_name)

    async def checkout_booking(self, booking_id: str, actor) -> BookingResponse:
        """
        Record exit checkout, compute overstay beyond 10-min grace period,
        set overstay_fee + payment_due, and transition status to COMPLETED.
        """
        booking = await self.booking_repo.get_by_id(booking_id)
        if not booking:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Booking not found",
            )

        # Allow booking owner, SUPER_ADMIN, or facility tenant staff
        actor_role = str(getattr(actor, "role", "") or "")
        is_owner = booking.user_id == actor.id
        is_super = actor_role == "SUPER_ADMIN"
        is_tenant_staff = (
            actor_role in {"CLIENT_OWNER", "CLIENT_ADMIN", "PARKING_MANAGER", "SECURITY_GUARD", "CASHIER", "ATTENDANT"}
            and booking.facility is not None
            and getattr(actor, "tenant_id", None) == booking.facility.tenant_id
        )
        if not (is_owner or is_super or is_tenant_staff):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not authorized to check out this booking",
            )

        if booking.status not in (
            BookingStatus.CONFIRMED.value,
            BookingStatus.ACTIVE.value,
            BookingStatus.OVERSTAYING.value,
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot checkout booking with status {booking.status}",
            )

        now = datetime.now(timezone.utc)
        slot_rate = (
            booking.slot.price_per_hour
            if booking.slot and booking.slot.price_per_hour is not None
            else (booking.facility.base_price_per_hour if booking.facility else 30.0)
        )
        overstay_minutes, overstay_fee = PricingService.calculate_overstay(
            end_time=booking.end_time,
            checkout_time=now,
            slot_rate=slot_rate,
            grace_minutes=settings.OVERSTAY_GRACE_MINUTES,
            multiplier=settings.OVERSTAY_RATE_MULTIPLIER,
        )
        paid_amt = float(getattr(booking, "overstay_paid_amount", 0.0) or 0.0)
        due_amt = round(max(0.0, overstay_fee - paid_amt), 2)

        booking.check_out_time = now
        booking.overstay_minutes = overstay_minutes
        booking.overstay_fee = overstay_fee
        booking.payment_due = due_amt > 0
        booking.status = BookingStatus.COMPLETED.value
        booking.updated_by = actor.id
        booking.updated_at = now

        await self.db.commit()
        await self.db.refresh(booking)

        slot_name = booking.slot.name if booking.slot else ""
        facility_name = booking.facility.name if booking.facility else ""
        logger.info(
            f"BookingCheckedOut: id={booking.id} overstay_min={overstay_minutes} fee={overstay_fee} due={booking.payment_due}"
        )
        return self._build_response(booking, slot_name=slot_name, facility_name=facility_name)

    async def settle_overstay_cash(
        self, booking_id: str, actor, complete_exit: bool = False
    ) -> BookingResponse:
        """Owner/security/admin settles overstay fee in cash at gate (and optionally completes exit)."""
        booking = await self.booking_repo.get_by_id(booking_id)
        if not booking:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")

        actor_role = str(getattr(actor, "role", "") or "")
        is_super = actor_role == "SUPER_ADMIN"
        is_tenant_staff = (
            actor_role in {"CLIENT_OWNER", "CLIENT_ADMIN", "PARKING_MANAGER", "SECURITY_GUARD", "CASHIER", "ATTENDANT"}
            and booking.facility is not None
            and getattr(actor, "tenant_id", None) == booking.facility.tenant_id
        )
        if not (is_super or is_tenant_staff):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Staff authorization required")

        if booking.status not in (BookingStatus.ACTIVE.value, BookingStatus.OVERSTAYING.value):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot settle overstay for booking in status {booking.status}",
            )

        now = datetime.now(timezone.utc)
        slot_rate = (
            booking.slot.price_per_hour
            if booking.slot and booking.slot.price_per_hour is not None
            else (booking.facility.base_price_per_hour if booking.facility else 30.0)
        )
        overstay_minutes, overstay_fee = PricingService.calculate_overstay(
            end_time=booking.end_time,
            checkout_time=now,
            slot_rate=slot_rate,
            grace_minutes=settings.OVERSTAY_GRACE_MINUTES,
            multiplier=settings.OVERSTAY_RATE_MULTIPLIER,
        )
        booking.overstay_minutes = overstay_minutes
        booking.overstay_fee = overstay_fee
        booking.overstay_paid_amount = max(
            float(getattr(booking, "overstay_paid_amount", 0.0) or 0.0),
            float(overstay_fee),
        )
        booking.payment_due = False
        if complete_exit:
            booking.check_out_time = now
            booking.status = BookingStatus.COMPLETED.value
        elif overstay_minutes > 0:
            booking.status = BookingStatus.OVERSTAYING.value
        booking.updated_by = actor.id
        booking.updated_at = now
        await self.db.commit()
        await self.db.refresh(booking)

        slot_name = booking.slot.name if booking.slot else ""
        facility_name = booking.facility.name if booking.facility else ""
        logger.info(
            f"OverstayCashSettled: id={booking.id} actor={actor.id} paid={booking.overstay_paid_amount} complete={complete_exit}"
        )
        return self._build_response(booking, slot_name=slot_name, facility_name=facility_name)

    async def admin_override_exit(self, booking_id: str, actor, mark_paid: bool = True) -> BookingResponse:
        """Lost-phone/emergency gate exit override by facility staff or super admin."""
        booking = await self.booking_repo.get_by_id(booking_id)
        if not booking:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")

        actor_role = str(getattr(actor, "role", "") or "")
        is_super = actor_role == "SUPER_ADMIN"
        is_tenant_staff = (
            actor_role in {"CLIENT_OWNER", "CLIENT_ADMIN", "PARKING_MANAGER", "SECURITY_GUARD", "CASHIER", "ATTENDANT"}
            and booking.facility is not None
            and getattr(actor, "tenant_id", None) == booking.facility.tenant_id
        )
        if not (is_super or is_tenant_staff):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Staff authorization required")

        if booking.status not in (BookingStatus.CONFIRMED.value, BookingStatus.ACTIVE.value, BookingStatus.OVERSTAYING.value):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot override exit for booking with status {booking.status}",
            )

        now = datetime.now(timezone.utc)
        slot_rate = (
            booking.slot.price_per_hour
            if booking.slot and booking.slot.price_per_hour is not None
            else (booking.facility.base_price_per_hour if booking.facility else 30.0)
        )
        overstay_minutes, overstay_fee = PricingService.calculate_overstay(
            end_time=booking.end_time,
            checkout_time=now,
            slot_rate=slot_rate,
            grace_minutes=settings.OVERSTAY_GRACE_MINUTES,
            multiplier=settings.OVERSTAY_RATE_MULTIPLIER,
        )
        if booking.check_in_time is None:
            booking.check_in_time = now
        booking.check_out_time = now
        booking.overstay_minutes = overstay_minutes
        booking.overstay_fee = overstay_fee
        if mark_paid:
            booking.overstay_paid_amount = max(
                float(getattr(booking, "overstay_paid_amount", 0.0) or 0.0),
                float(overstay_fee),
            )
            booking.payment_due = False
        else:
            paid_amt = float(getattr(booking, "overstay_paid_amount", 0.0) or 0.0)
            booking.payment_due = round(max(0.0, overstay_fee - paid_amt), 2) > 0
        booking.failed_otp_attempts = 0
        booking.otp_locked_until = None
        booking.status = BookingStatus.COMPLETED.value
        booking.updated_by = actor.id
        booking.updated_at = now

        await self.db.commit()
        await self.db.refresh(booking)

        slot_name = booking.slot.name if booking.slot else ""
        facility_name = booking.facility.name if booking.facility else ""
        logger.info(f"AdminOverrideExit: id={booking.id} actor={actor.id} overstay_fee={overstay_fee}")
        return self._build_response(booking, slot_name=slot_name, facility_name=facility_name)

    async def get_qr_verification(self, booking_id: str, viewer=None) -> dict:
        """
        Return QR verification data with PII redaction for unauthenticated callers.
        Unauthenticated or non-staff callers receive only {valid, slot_label, start, end}.
        Authenticated facility owner/security roles for that tenant receive full details.
        """
        booking = await self.booking_repo.get_by_id(booking_id)
        if not booking:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")

        now = datetime.now(timezone.utc)
        end_utc = booking.end_time if booking.end_time.tzinfo else booking.end_time.replace(tzinfo=timezone.utc)
        is_valid = booking.status in (BookingStatus.CONFIRMED.value, BookingStatus.ACTIVE.value) and now <= end_utc

        slot_name = booking.slot.name if booking.slot else ""
        start_iso = booking.start_time.isoformat() if booking.start_time else None
        end_iso = booking.end_time.isoformat() if booking.end_time else None

        privileged_roles = {
            "CLIENT_OWNER",
            "CLIENT_ADMIN",
            "PARKING_MANAGER",
            "SECURITY_GUARD",
            "ATTENDANT",
            "SUPER_ADMIN",
        }
        viewer_role = str(getattr(viewer, "role", "") or "") if viewer else ""
        is_authorized_staff = False
        if viewer and viewer_role in privileged_roles:
            if viewer_role == "SUPER_ADMIN":
                is_authorized_staff = True
            elif booking.facility and getattr(viewer, "tenant_id", None) == booking.facility.tenant_id:
                is_authorized_staff = True

        if not is_authorized_staff:
            return {
                "valid": is_valid,
                "slot_label": slot_name,
                "start": start_iso,
                "end": end_iso,
            }

        owner_name = ""
        owner_phone = ""
        owner_email = ""
        if hasattr(booking, "user") and booking.user:
            owner_name = f"{booking.user.first_name or ''} {booking.user.last_name or ''}".strip()
            owner_phone = getattr(booking.user, "phone", "") or ""
            owner_email = booking.user.email or ""

        vehicle_model = ""
        vehicle_color = ""
        if hasattr(booking, "vehicle") and booking.vehicle:
            vehicle_model = booking.vehicle.model or ""
            vehicle_color = booking.vehicle.color or ""

        facility_name = booking.facility.name if booking.facility else ""

        return {
            "valid": is_valid,
            "slot_label": slot_name,
            "start": start_iso,
            "end": end_iso,
            "booking_id": booking.id,
            "status": booking.status,
            "facility": facility_name,
            "slot": slot_name,
            "owner_name": owner_name,
            "owner_phone": owner_phone,
            "owner_email": owner_email,
            "vehicle_plate": booking.vehicle_plate_snapshot,
            "vehicle_model": vehicle_model,
            "vehicle_color": vehicle_color,
            "gate_otp": booking.gate_otp,
            "start_time": start_iso,
            "end_time": end_iso,
            "total_amount": booking.total_amount,
            "currency": booking.currency,
        }

    # ---- Private helpers ----

    def _build_response(
        self,
        booking: Booking,
        slot_name: str = "",
        facility_name: str = "",
        floor_name: str = "",
    ) -> BookingResponse:
        """Build BookingResponse from model with computed is_active."""
        now = datetime.now(timezone.utc)
        end_utc = (
            booking.end_time
            if booking.end_time.tzinfo
            else booking.end_time.replace(tzinfo=timezone.utc)
        )
        exp_utc = (
            (
                booking.payment_expires_at
                if booking.payment_expires_at.tzinfo
                else booking.payment_expires_at.replace(tzinfo=timezone.utc)
            )
            if booking.payment_expires_at
            else None
        )
        is_active = (
            booking.status in [s.value for s in ACTIVE_BOOKING_STATUSES]
            and (end_utc > now or booking.status == BookingStatus.OVERSTAYING.value)
            # Exclude expired PENDING_PAYMENT
            and not (
                booking.status == BookingStatus.PENDING_PAYMENT.value
                and exp_utc is not None
                and exp_utc < now
            )
        )

        # Compute live overstay display values when checked in and still inside facility
        from sqlalchemy import inspect
        unloaded = inspect(booking).unloaded
        overstay_minutes = int(booking.overstay_minutes or 0)
        overstay_fee = float(booking.overstay_fee or 0.0)
        overstay_paid = float(getattr(booking, "overstay_paid_amount", 0.0) or 0.0)
        if (
            booking.check_in_time is not None
            and booking.check_out_time is None
            and booking.status in (BookingStatus.ACTIVE.value, BookingStatus.OVERSTAYING.value)
        ):
            slot_rate = 30.0
            if 'slot' not in unloaded and booking.slot and booking.slot.price_per_hour is not None:
                slot_rate = float(booking.slot.price_per_hour)
            elif 'facility' not in unloaded and booking.facility and booking.facility.base_price_per_hour is not None:
                slot_rate = float(booking.facility.base_price_per_hour)
            live_min, live_fee = PricingService.calculate_overstay(
                end_time=booking.end_time,
                checkout_time=now,
                slot_rate=slot_rate,
                grace_minutes=settings.OVERSTAY_GRACE_MINUTES,
                multiplier=settings.OVERSTAY_RATE_MULTIPLIER,
            )
            overstay_minutes = max(overstay_minutes, live_min)
            overstay_fee = max(overstay_fee, live_fee)

        overstay_due = round(max(0.0, overstay_fee - overstay_paid), 2)
        payment_due = overstay_due > 0
        revealed_exit_otp = (
            getattr(booking, "exit_otp", None)
            if booking.check_in_time is not None
            else None
        )

        # Extract vehicle details
        vehicle_model = None
        vehicle_color = None
        if 'vehicle' not in unloaded and hasattr(booking, 'vehicle') and booking.vehicle:
            vehicle_model = booking.vehicle.model
            vehicle_color = booking.vehicle.color

        # Extract owner details
        owner_name = None
        owner_phone = None
        user_dict = None
        if 'user' not in unloaded and hasattr(booking, 'user') and booking.user:
            owner_name = f"{booking.user.first_name or ''} {booking.user.last_name or ''}".strip() or None
            owner_phone = getattr(booking.user, 'phone', None)
            user_dict = {
                "first_name": booking.user.first_name,
                "last_name": booking.user.last_name,
                "email": booking.user.email,
            }

        return BookingResponse(
            id=booking.id,
            facility_id=booking.facility_id,
            facility_name=facility_name,
            floor_id=booking.floor_id,
            floor_name=floor_name,
            slot_id=booking.slot_id,
            slot_name=slot_name,
            vehicle_id=booking.vehicle_id,
            vehicle_plate=booking.vehicle_plate_snapshot,
            vehicle_model=vehicle_model,
            vehicle_color=vehicle_color,
            start_time=booking.start_time,
            end_time=booking.end_time,
            total_amount=booking.total_amount or 0.0,
            currency=booking.currency or "INR",
            status=booking.status,
            qr_code_token=booking.qr_code_token,
            gate_otp=booking.gate_otp,
            exit_otp=revealed_exit_otp,
            is_active=is_active,
            payment_expires_at=booking.payment_expires_at,
            check_in_time=booking.check_in_time,
            check_out_time=booking.check_out_time,
            overstay_minutes=overstay_minutes,
            overstay_fee=overstay_fee,
            overstay_paid_amount=overstay_paid,
            overstay_due_amount=overstay_due,
            payment_due=payment_due,
            original_slot_id=getattr(booking, "original_slot_id", None),
            reallocated_at=getattr(booking, "reallocated_at", None),
            reallocation_reason=getattr(booking, "reallocation_reason", None),
            reallocation_status=getattr(booking, "reallocation_status", None),
            cancellation_reason=getattr(booking, "cancellation_reason", None),
            predicted_buffer_minutes=int(getattr(booking, "predicted_buffer_minutes", 0) or 0),
            created_at=booking.created_at,
            owner_name=owner_name,
            owner_phone=owner_phone,
            user=user_dict,
        )
