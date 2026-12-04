from datetime import datetime, timedelta, timezone
from typing import Optional
import math

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.enums import BookingStatus
from app.core.security import (
    SlidingWindowRateLimiter,
    constant_time_equals,
    escape_like,
    verify_device_key,
)
from app.models.booking import Booking
from app.models.facility import Facility
from app.services.booking_service import generate_unique_facility_otp
from app.services.pricing_service import PricingService

# IST timezone offset (UTC+5:30)
IST = timezone(timedelta(hours=5, minutes=30))

router = APIRouter()

iot_ip_limiter = SlidingWindowRateLimiter(
    max_requests=settings.IOT_RATE_LIMIT_MAX_REQUESTS,
    window_seconds=settings.IOT_RATE_LIMIT_WINDOW_SECONDS,
)


class IoTVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    facility_id: Optional[str] = Field(default=None, max_length=128)
    facility_name: Optional[str] = Field(default=None, max_length=128)
    password: Optional[str] = Field(default=None, max_length=128)
    booking_id: Optional[str] = Field(default=None, max_length=128)
    gate_mode: Optional[str] = Field(default=None, max_length=16)
    otp: str = Field(..., min_length=4, max_length=12)


class IoTVerifyResponse(BaseModel):
    success: bool
    message: str
    action: str
    mode: Optional[str] = None
    booking_id: Optional[str] = None
    overstay_minutes: int = 0
    overstay_fee: float = 0.0
    payment_due: bool = False


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _resolve_slot_rate(booking: Booking, facility: Facility) -> float:
    if getattr(booking, "slot", None) is not None and booking.slot.price_per_hour is not None:
        return float(booking.slot.price_per_hour)
    if facility.base_price_per_hour is not None:
        return float(facility.base_price_per_hour)
    return 30.0


async def _record_failed_attempt(booking: Booking, now: datetime, db: AsyncSession) -> IoTVerifyResponse:
    booking.failed_otp_attempts = (booking.failed_otp_attempts or 0) + 1
    if booking.failed_otp_attempts >= settings.IOT_OTP_MAX_ATTEMPTS:
        booking.otp_locked_until = now + timedelta(minutes=settings.IOT_OTP_LOCKOUT_MINUTES)
    await db.commit()
    if booking.otp_locked_until and now < _ensure_utc(booking.otp_locked_until):
        return IoTVerifyResponse(success=False, message="OTP Locked", action="DENY", booking_id=booking.id)
    return IoTVerifyResponse(success=False, message="Invalid OTP", action="DENY", booking_id=booking.id)


async def _process_entry(
    booking: Booking,
    facility: Facility,
    otp: str,
    now: datetime,
    db: AsyncSession,
    check_otp: bool = True,
) -> IoTVerifyResponse:
    if booking.otp_locked_until and now < _ensure_utc(booking.otp_locked_until):
        return IoTVerifyResponse(success=False, message="OTP Locked", action="DENY", mode="ENTRY", booking_id=booking.id)

    if booking.check_in_time is not None:
        return IoTVerifyResponse(success=False, message="OTP Already Used", action="DENY", mode="ENTRY", booking_id=booking.id)

    if booking.status not in (BookingStatus.CONFIRMED.value, BookingStatus.ACTIVE.value):
        return IoTVerifyResponse(success=False, message="Invalid Booking", action="DENY", mode="ENTRY", booking_id=booking.id)

    start_utc = _ensure_utc(booking.start_time)
    end_utc = _ensure_utc(booking.end_time)
    if now < start_utc:
        time_str = start_utc.astimezone(IST).strftime("%I:%M %p").lstrip("0")
        return IoTVerifyResponse(success=False, message=f"Starts {time_str}", action="DENY", mode="ENTRY", booking_id=booking.id)
    if now > end_utc:
        return IoTVerifyResponse(success=False, message="Booking Expired", action="DENY", mode="ENTRY", booking_id=booking.id)

    if check_otp and not constant_time_equals(otp, booking.gate_otp):
        return await _record_failed_attempt(booking, now, db)

    if not booking.exit_otp:
        booking.exit_otp = await generate_unique_facility_otp(
            db, facility.id, exclude_codes={str(booking.gate_otp or "")}
        )
    booking.failed_otp_attempts = 0
    booking.otp_locked_until = None
    booking.check_in_time = now
    booking.status = BookingStatus.ACTIVE.value
    await db.commit()
    return IoTVerifyResponse(
        success=True,
        message="OTP Verified",
        action="OPEN_GATE",
        mode="ENTRY",
        booking_id=booking.id,
    )


async def _process_exit(
    booking: Booking,
    facility: Facility,
    otp: str,
    now: datetime,
    db: AsyncSession,
    check_otp: bool = True,
) -> IoTVerifyResponse:
    if booking.check_out_time is not None or booking.status == BookingStatus.COMPLETED.value:
        return IoTVerifyResponse(success=False, message="OTP Already Used", action="DENY", mode="EXIT", booking_id=booking.id)

    if booking.otp_locked_until and now < _ensure_utc(booking.otp_locked_until):
        return IoTVerifyResponse(success=False, message="OTP Locked", action="DENY", mode="EXIT", booking_id=booking.id)

    if booking.status not in (BookingStatus.ACTIVE.value, BookingStatus.OVERSTAYING.value) or not booking.exit_otp:
        return IoTVerifyResponse(success=False, message="Invalid Booking", action="DENY", mode="EXIT", booking_id=booking.id)

    if check_otp and not constant_time_equals(otp, booking.exit_otp):
        return await _record_failed_attempt(booking, now, db)

    slot_rate = _resolve_slot_rate(booking, facility)
    overstay_minutes, overstay_fee = PricingService.calculate_overstay(
        end_time=booking.end_time,
        checkout_time=now,
        slot_rate=slot_rate,
        grace_minutes=settings.OVERSTAY_GRACE_MINUTES,
        multiplier=settings.OVERSTAY_RATE_MULTIPLIER,
    )
    paid_amt = float(getattr(booking, "overstay_paid_amount", 0.0) or 0.0)
    due_amt = round(max(0.0, overstay_fee - paid_amt), 2)

    booking.failed_otp_attempts = 0
    booking.otp_locked_until = None

    if due_amt > 0:
        booking.status = BookingStatus.OVERSTAYING.value
        booking.overstay_minutes = overstay_minutes
        booking.overstay_fee = overstay_fee
        booking.payment_due = True
        await db.commit()
        due_display = int(math.ceil(due_amt))
        return IoTVerifyResponse(
            success=False,
            message=f"Pay Rs.{due_display}",
            action="DENY",
            mode="EXIT",
            booking_id=booking.id,
            overstay_minutes=overstay_minutes,
            overstay_fee=due_amt,
            payment_due=True,
        )

    booking.check_out_time = now
    booking.overstay_minutes = overstay_minutes
    booking.overstay_fee = overstay_fee
    booking.payment_due = False
    booking.status = BookingStatus.COMPLETED.value
    await db.commit()
    return IoTVerifyResponse(
        success=True,
        message="Exit Verified",
        action="OPEN_GATE",
        mode="EXIT",
        booking_id=booking.id,
        overstay_minutes=overstay_minutes,
        overstay_fee=0.0,
        payment_due=False,
    )


@router.post("/verify", response_model=IoTVerifyResponse)
async def verify_gate(
    payload: IoTVerifyRequest,
    request: Request,
    x_device_key: Optional[str] = Header(default=None, alias="X-Device-Key"),
    db: AsyncSession = Depends(get_db),
):
    """
    Hardened IoT gate verification endpoint:
    - Per-IP sliding-window rate limit (429 on abuse)
    - Authenticates device via X-Device-Key + facility_id (no name lookup in prod)
    - Optional dev-only password fallback strictly gated behind ENABLE_IOT_DEMO_PASSWORD
    - Constant-time OTP comparison
    - OTP valid only inside [start_time, end_time]
    - Tracks failed_otp_attempts & otp_locked_until (5 failures -> 15 min lockout)
    """
    client_ip = request.client.host if request.client else "unknown"
    if not iot_ip_limiter.check_and_record(client_ip):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many gate verification requests. Try again later.",
        )

    facility: Optional[Facility] = None

    # Primary production auth: X-Device-Key + facility_id (no name lookup)
    if x_device_key:
        if not payload.facility_id:
            return IoTVerifyResponse(success=False, message="Facility ID Required", action="DENY")
        facility = await db.get(Facility, payload.facility_id)
        if not facility or not verify_device_key(x_device_key, facility.device_api_key_hash):
            return IoTVerifyResponse(success=False, message="Invalid Device Key", action="DENY")
    else:
        # Dev-only fallback strictly gated behind ENABLE_IOT_DEMO_PASSWORD + IOT_DEMO_PASSWORD
        dev_allowed = (
            settings.ENABLE_IOT_DEMO_PASSWORD
            and settings.ENV in ("development", "dev", "test", "local")
            and bool(settings.IOT_DEMO_PASSWORD)
        )
        if not dev_allowed:
            return IoTVerifyResponse(success=False, message="Device API Key Required", action="DENY")

        if not constant_time_equals(payload.password, settings.IOT_DEMO_PASSWORD):
            return IoTVerifyResponse(success=False, message="Invalid Password", action="DENY")

        if payload.facility_id:
            facility = await db.get(Facility, payload.facility_id)
        elif payload.facility_name:
            escaped_name = escape_like(payload.facility_name.strip())
            fac_stmt = select(Facility).where(Facility.name.ilike(escaped_name, escape="\\"))
            fac_res = await db.execute(fac_stmt)
            facility = fac_res.scalars().first()

        if not facility:
            return IoTVerifyResponse(success=False, message="Invalid Facility", action="DENY")

    now = datetime.now(timezone.utc)
    requested_mode = (payload.gate_mode or "").strip().upper() or None

    # Targeted booking verification (preferred for explicit lockout tracking)
    if payload.booking_id:
        stmt = (
            select(Booking)
            .options(selectinload(Booking.slot))
            .where(
                Booking.id == payload.booking_id,
                Booking.facility_id == facility.id,
                Booking.deleted_at.is_(None),
            )
        )
        res = await db.execute(stmt)
        booking = res.scalar_one_or_none()
        if not booking:
            return IoTVerifyResponse(success=False, message="Invalid Booking", action="DENY")

        if booking.check_in_time is None and requested_mode != "EXIT":
            return await _process_entry(booking, facility, payload.otp, now, db, check_otp=True)

        if booking.check_in_time is not None:
            if constant_time_equals(payload.otp, booking.gate_otp) or requested_mode == "ENTRY":
                return IoTVerifyResponse(
                    success=False,
                    message="OTP Already Used",
                    action="DENY",
                    mode="ENTRY",
                    booking_id=booking.id,
                )
            return await _process_exit(booking, facility, payload.otp, now, db, check_otp=True)

        return IoTVerifyResponse(success=False, message="Invalid Booking", action="DENY", booking_id=booking.id)

    # Shared-keypad mode (no booking_id provided): prioritize open/checked-in bookings with bounded scan
    stmt = (
        select(Booking)
        .options(selectinload(Booking.slot))
        .where(
            Booking.facility_id == facility.id,
            Booking.deleted_at.is_(None),
            (Booking.gate_otp.isnot(None)) | (Booking.exit_otp.isnot(None)),
        )
        .order_by(Booking.created_at.desc())
        .limit(500)
    )
    res = await db.execute(stmt)
    candidates = list(res.scalars().all())

    # 1. Check exit_otp matches when not forced to ENTRY mode (open ACTIVE/OVERSTAYING first, then COMPLETED)
    if requested_mode != "ENTRY":
        exit_open: Optional[Booking] = None
        exit_done: Optional[Booking] = None
        for candidate in candidates:
            if candidate.exit_otp and constant_time_equals(payload.otp, candidate.exit_otp):
                if candidate.check_out_time is None and candidate.status in (
                    BookingStatus.ACTIVE.value,
                    BookingStatus.OVERSTAYING.value,
                ):
                    exit_open = candidate
                    break
                if exit_done is None:
                    exit_done = candidate

        matched_exit = exit_open or exit_done
        if matched_exit is not None:
            return await _process_exit(matched_exit, facility, payload.otp, now, db, check_otp=False)

    # 2. Check entry gate_otp matches (CONFIRMED not-yet-checked-in first, then older matches)
    if requested_mode != "EXIT":
        entry_open: Optional[Booking] = None
        entry_other: Optional[Booking] = None
        for candidate in candidates:
            if candidate.gate_otp and constant_time_equals(payload.otp, candidate.gate_otp):
                if candidate.check_in_time is None and candidate.status == BookingStatus.CONFIRMED.value:
                    entry_open = candidate
                    break
                if entry_other is None:
                    entry_other = candidate

        matched_entry = entry_open or entry_other
        if matched_entry is not None:
            return await _process_entry(matched_entry, facility, payload.otp, now, db, check_otp=False)

    return IoTVerifyResponse(success=False, message="Invalid OTP", action="DENY")
