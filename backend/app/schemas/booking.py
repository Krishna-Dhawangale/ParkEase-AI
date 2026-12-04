"""
ParkEase AI — Booking Pydantic Schemas
Request/response models for the Booking API.
"""
from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Optional, List, Dict, Any
from datetime import datetime


class BookingCreateRequest(BaseModel):
    """Create a new booking (→ PENDING_PAYMENT)."""
    model_config = ConfigDict(extra="forbid")

    facility_id: str = Field(..., min_length=1, max_length=128)
    floor_id: str = Field(..., min_length=1, max_length=128)
    slot_id: str = Field(..., min_length=1, max_length=128)
    vehicle_id: str = Field(..., min_length=1, max_length=128)
    start_time: datetime           # ISO 8601 UTC
    end_time: datetime             # ISO 8601 UTC
    coupon_code: Optional[str] = Field(default=None, max_length=32)

    @field_validator("end_time")
    @classmethod
    def end_after_start(cls, v, info):
        start = info.data.get("start_time")
        if start and v <= start:
            raise ValueError("end_time must be after start_time")
        return v


class BookingCancelRequest(BaseModel):
    """Cancel a booking with a reason."""
    model_config = ConfigDict(extra="forbid")

    reason: Optional[str] = Field(default="User cancelled", max_length=500)


class BookingResponse(BaseModel):
    """Single booking — returned in all booking endpoints."""
    id: str
    facility_id: str
    facility_name: str
    floor_id: Optional[str] = None
    floor_name: Optional[str] = None
    slot_id: Optional[str] = None
    slot_name: Optional[str] = None
    vehicle_id: Optional[str] = None
    vehicle_plate: str
    vehicle_model: Optional[str] = None
    vehicle_color: Optional[str] = None
    start_time: datetime           # UTC — frontend computes countdown
    end_time: datetime             # UTC — frontend computes countdown
    total_amount: float
    currency: str
    status: str
    qr_code_token: Optional[str] = None
    gate_otp: Optional[str] = None
    exit_otp: Optional[str] = None
    is_active: bool                # Computed: status in active set AND now < end_time
    payment_expires_at: Optional[datetime] = None
    check_in_time: Optional[datetime] = None
    check_out_time: Optional[datetime] = None
    overstay_minutes: int = 0
    overstay_fee: float = 0.0
    overstay_paid_amount: float = 0.0
    overstay_due_amount: float = 0.0
    payment_due: bool = False
    original_slot_id: Optional[str] = None
    reallocated_at: Optional[datetime] = None
    reallocation_reason: Optional[str] = None
    reallocation_status: Optional[str] = None
    cancellation_reason: Optional[str] = None
    predicted_buffer_minutes: int = 0
    created_at: datetime
    owner_name: Optional[str] = None
    owner_phone: Optional[str] = None
    user: Optional[Dict[str, Any]] = None

    class Config:
        from_attributes = True


class MyBookingsResponse(BaseModel):
    """Categorized booking lists for My Bookings page."""
    active: List[BookingResponse] = []
    past: List[BookingResponse] = []
    cancelled: List[BookingResponse] = []
