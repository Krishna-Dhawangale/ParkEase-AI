from sqlalchemy import Column, String, Float, Integer, Boolean, DateTime, ForeignKey, CheckConstraint, Index
from sqlalchemy.orm import relationship
from datetime import datetime, timezone
from app.core.database import Base


class Booking(Base):
    __tablename__ = "bookings"

    id = Column(String, primary_key=True, index=True)  # BK_<uuid4_hex>
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    facility_id = Column(String, ForeignKey("facilities.id", ondelete="CASCADE"), nullable=False, index=True)
    floor_id = Column(String, ForeignKey("floors.id", ondelete="CASCADE"), nullable=True)
    slot_id = Column(String, ForeignKey("parking_slots.id", ondelete="SET NULL"), nullable=True, index=True)

    # Vehicle: FK reference + denormalized plate snapshot for receipts
    vehicle_id = Column(String, ForeignKey("vehicles.id", ondelete="SET NULL"), nullable=True, index=True)
    vehicle_plate_snapshot = Column(String, nullable=False)

    # Time window
    start_time = Column(DateTime(timezone=True), nullable=False)
    end_time = Column(DateTime(timezone=True), nullable=False)

    # Pricing
    total_amount = Column(Float, default=0.0)
    currency = Column(String, default="INR")

    # Lifecycle: PENDING_PAYMENT → CONFIRMED → ACTIVE → COMPLETED / CANCELLED
    status = Column(String, default="PENDING_PAYMENT", index=True)

    # QR gate pass & Two-OTP codes (entry gate_otp -> ACTIVE; exit_otp -> COMPLETED)
    qr_code_token = Column(String, nullable=True)  # QR_<uuid4_hex>
    gate_otp = Column(String, nullable=True)  # 4-digit entry verification OTP
    exit_otp = Column(String, nullable=True)  # 4-digit exit verification OTP generated at check-in
    failed_otp_attempts = Column(Integer, default=0, nullable=False, server_default="0")
    otp_locked_until = Column(DateTime(timezone=True), nullable=True)

    # Payment hold TTL
    payment_expires_at = Column(DateTime(timezone=True), nullable=True)

    # Check-in / Check-out & Overstay billing
    check_in_time = Column(DateTime(timezone=True), nullable=True)
    check_out_time = Column(DateTime(timezone=True), nullable=True)
    overstay_minutes = Column(Integer, default=0, nullable=False, server_default="0")
    overstay_fee = Column(Float, default=0.0, nullable=False, server_default="0.0")
    overstay_paid_amount = Column(Float, default=0.0, nullable=False, server_default="0.0")
    payment_due = Column(Boolean, default=False, nullable=False, server_default="false")

    # Cancellation metadata
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    cancellation_reason = Column(String, nullable=True)

    # Engine 02 self-healing reallocation metadata
    original_slot_id = Column(String, ForeignKey("parking_slots.id", ondelete="SET NULL"), nullable=True, index=True)
    reallocated_at = Column(DateTime(timezone=True), nullable=True)
    reallocation_reason = Column(String, nullable=True)
    reallocation_status = Column(String, nullable=True)  # PENDING_ACCEPT, ACCEPTED, DECLINED, REFUND_REQUIRED

    # Engine 03 overstay buffer audit metadata (clamped 0..30 min when back-to-back booking exists)
    predicted_buffer_minutes = Column(Integer, default=0, nullable=False, server_default="0")

    # Audit trail
    created_by = Column(String, nullable=True)
    updated_by = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    deleted_at = Column(DateTime(timezone=True), nullable=True)  # Soft delete

    # Table-level constraints and composite performance indexes
    __table_args__ = (
        CheckConstraint("start_time < end_time", name="chk_booking_time_order"),
        CheckConstraint("total_amount >= 0", name="chk_booking_amount_positive"),
        Index("ix_bookings_slot_status_window", "slot_id", "status", "start_time", "end_time"),
        Index("ix_bookings_facility_status", "facility_id", "status"),
        Index("ix_bookings_user_start", "user_id", "start_time"),
        Index("ix_bookings_status_expires", "status", "payment_expires_at"),
    )

    # Relationships
    user = relationship("User", back_populates="bookings")
    facility = relationship("Facility", back_populates="bookings")
    slot = relationship("ParkingSlot", back_populates="bookings", foreign_keys=[slot_id])
    original_slot = relationship("ParkingSlot", foreign_keys=[original_slot_id])
    vehicle = relationship("Vehicle", backref="bookings")
    payments = relationship("Payment", back_populates="booking", cascade="all, delete-orphan")
