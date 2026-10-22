from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel
from datetime import datetime, timezone, timedelta

from app.core.database import get_db

# IST timezone offset (UTC+5:30)
IST = timezone(timedelta(hours=5, minutes=30))
from app.models.booking import Booking
from app.models.facility import Facility

router = APIRouter()

class IoTVerifyRequest(BaseModel):
    facility_name: str
    password: str
    otp: str

class IoTVerifyResponse(BaseModel):
    success: bool
    message: str
    action: str

# Hardware dummy password for prototype demo
IOT_DEMO_PASSWORD = "1234"

@router.post("/verify", response_model=IoTVerifyResponse)
async def verify_gate(request: IoTVerifyRequest, db: AsyncSession = Depends(get_db)):
    """
    Endpoint for the IoT NodeMCU prototype to verify a user's entry.
    """
    # 1. Verify Password
    if request.password != IOT_DEMO_PASSWORD:
        return IoTVerifyResponse(
            success=False,
            message="Invalid Password",
            action="DENY"
        )
    
    # 2. Look up the facility by name (since the IoT device sends "Amazon Facility")
    fac_stmt = select(Facility).where(Facility.name.ilike(request.facility_name))
    fac_result = await db.execute(fac_stmt)
    facility = fac_result.scalar_one_or_none()
    
    if not facility:
        # If the facility name in IoT doesn't match the DB
        return IoTVerifyResponse(
            success=False,
            message="Invalid Facility",
            action="DENY"
        )

    # 3. Look up the booking by OTP and Facility ID
    stmt = select(Booking).where(
        Booking.gate_otp == request.otp,
        Booking.facility_id == facility.id,
        Booking.deleted_at.is_(None)
    )
    result = await db.execute(stmt)
    booking = result.scalar_one_or_none()

    if not booking:
        # If we didn't find the booking for this facility, let's check if the OTP exists AT ALL (for another facility)
        # to give a more precise error message.
        any_stmt = select(Booking).where(
            Booking.gate_otp == request.otp,
            Booking.deleted_at.is_(None)
        )
        any_res = await db.execute(any_stmt)
        any_booking = any_res.scalar_one_or_none()
        
        if any_booking:
            return IoTVerifyResponse(
                success=False,
                message="Invalid Facility",
                action="DENY"
            )
        else:
            return IoTVerifyResponse(
                success=False,
                message="Invalid OTP",
                action="DENY"
            )
    
    # 4. Check if already checked in
    if booking.check_in_time is not None:
        return IoTVerifyResponse(
            success=False,
            message="OTP Already Used",
            action="DENY"
        )
        
    # 5. Check if booking is confirmed
    if booking.status not in ["CONFIRMED", "ACTIVE"]:
        return IoTVerifyResponse(
            success=False,
            message="Invalid Booking",
            action="DENY"
        )

    # 6. Check Time Constraints
    now = datetime.now(timezone.utc)
    if now < booking.start_time:
        start_time = booking.start_time
        if start_time.tzinfo is None:
            start_time = start_time.replace(tzinfo=timezone.utc)
        start_ist = start_time.astimezone(IST)
        time_str = start_ist.strftime("%I:%M %p").lstrip("0")
        return IoTVerifyResponse(
            success=False,
            message=f"Starts {time_str}",
            action="DENY"
        )
        
    if now > booking.end_time:
        return IoTVerifyResponse(
            success=False,
            message="Booking Expired",
            action="DENY"
        )
        
    # 7. Valid! Check-in the user
    booking.check_in_time = now
    booking.status = "ACTIVE"
    await db.commit()
    
    return IoTVerifyResponse(
        success=True,
        message="OTP Verified",
        action="OPEN_GATE"
    )
