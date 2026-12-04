"""
ParkEase AI — Payment Service
Integrates with Razorpay for order creation and verification.
During development without keys, mocks Razorpay flow.
"""
import os
import uuid
import hmac
import hashlib
import logging
from datetime import datetime, timezone
from typing import Optional
import razorpay
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.payment import Payment
from app.models.booking import Booking
from app.core.config import settings
from app.core.enums import BookingStatus
from app.services.pricing_service import PricingService

logger = logging.getLogger(__name__)

# Try to initialize Razorpay client if keys are present
RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID")
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET")

client = None
if RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET:
    client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))

class PaymentService:
    def __init__(self, db: AsyncSession):
        self.db = db

    def _create_gateway_order(self, amount_in_paise: int, receipt: str, prefix: str = "order_mock_") -> str:
        """Create a Razorpay order (mock fallback restricted strictly to dev/test)."""
        if client:
            try:
                razorpay_order = client.order.create({
                    "amount": amount_in_paise,
                    "currency": "INR",
                    "receipt": receipt,
                    "payment_capture": "1",
                })
                return razorpay_order["id"]
            except Exception as e:
                logger.error(f"Razorpay order creation failed: {type(e).__name__}")
                raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Payment gateway error")
        if settings.ENV not in ("development", "dev", "test", "local"):
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Payment gateway unavailable")
        logger.info("Using mocked Razorpay order in non-production environment")
        return f"{prefix}{uuid.uuid4().hex[:10]}"

    def _verify_gateway_signature(self, razorpay_payment_id: str, razorpay_order_id: str, razorpay_signature: str) -> None:
        """Verify Razorpay HMAC signature in constant time (mock gated to dev/test only)."""
        if client and RAZORPAY_KEY_SECRET:
            try:
                generated_signature = hmac.new(
                    bytes(RAZORPAY_KEY_SECRET, "utf-8"),
                    bytes(f"{razorpay_order_id}|{razorpay_payment_id}", "utf-8"),
                    hashlib.sha256,
                ).hexdigest()
                if not hmac.compare_digest(generated_signature, razorpay_signature):
                    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid payment signature")
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"Signature verification failed: {type(e).__name__}")
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Payment verification failed")
        else:
            if settings.ENV not in ("development", "dev", "test", "local"):
                raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Payment gateway not configured")
            if not razorpay_payment_id.startswith("pay_") and not razorpay_payment_id.startswith("mock_"):
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid mock payment ID")

    async def create_razorpay_order(self, booking_id: str, user_id: str) -> dict:
        """
        Creates a Razorpay order for a pending booking.
        """
        booking = await self.db.get(Booking, booking_id)
        if not booking or booking.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
        
        if booking.status != "PENDING_PAYMENT":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Booking is not in PENDING_PAYMENT state")
            
        now = datetime.now(timezone.utc)
        if booking.payment_expires_at:
            exp = booking.payment_expires_at if booking.payment_expires_at.tzinfo else booking.payment_expires_at.replace(tzinfo=timezone.utc)
            if exp < now:
                booking.status = "CANCELLED"
                booking.cancelled_at = now
                booking.cancellation_reason = "Payment TTL expired"
                booking.updated_at = now
                await self.db.commit()
                raise HTTPException(
                    status_code=status.HTTP_410_GONE,
                    detail="Payment failed: 2-minute window expired and slot has been released.",
                )

        amount_in_paise = int(round(booking.total_amount * 100))
        currency = "INR"
        order_id = self._create_gateway_order(amount_in_paise, receipt=booking_id)

        # Create our local Payment record
        payment_id = f"PAY_{uuid.uuid4().hex}"
        payment = Payment(
            id=payment_id,
            booking_id=booking.id,
            user_id=user_id,
            amount=booking.total_amount,
            currency=currency,
            transaction_status="PENDING",
            gateway_reference=order_id,
            created_at=datetime.now(timezone.utc)
        )
        self.db.add(payment)
        await self.db.commit()

        return {
            "order_id": order_id,
            "amount": amount_in_paise,
            "currency": currency,
            "key": RAZORPAY_KEY_ID or "rzp_test_mockkey",
            "name": "ParkEase AI",
            "description": "Parking Reservation",
            "booking_id": booking_id,
        }

    async def verify_payment(self, razorpay_payment_id: str, razorpay_order_id: str, razorpay_signature: str, user_id: str) -> dict:
        """
        Verifies Razorpay signature and confirms booking idempotently.
        """
        self._verify_gateway_signature(razorpay_payment_id, razorpay_order_id, razorpay_signature)

        stmt = select(Payment).where(
            Payment.gateway_reference.in_([razorpay_order_id, razorpay_payment_id]),
            Payment.user_id == user_id,
        )
        result = await self.db.execute(stmt)
        payment = result.scalars().first()

        if not payment:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment record not found")

        if payment.transaction_status == "SUCCESS":
            return {"status": "success", "booking_id": payment.booking_id}

        payment.transaction_status = "SUCCESS"
        payment.gateway_reference = razorpay_payment_id
        await self.db.flush()

        from app.services.booking_service import BookingService
        booking_svc = BookingService(self.db)
        await booking_svc.confirm_after_payment(payment.booking_id, user_id)
        return {"status": "success", "booking_id": payment.booking_id}

    async def handle_razorpay_webhook(self, raw_body: bytes, signature: Optional[str]) -> dict:
        """Verify X-Razorpay-Signature in constant time and process payment.captured/order.paid idempotently."""
        secret = settings.RAZORPAY_WEBHOOK_SECRET or RAZORPAY_KEY_SECRET
        if not secret:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Webhook secret not configured")
        if not signature:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing webhook signature")

        expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature.strip()):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid webhook signature")

        import json
        try:
            event = json.loads(raw_body.decode("utf-8"))
        except Exception:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid webhook JSON")

        event_name = event.get("event")
        if event_name not in {"payment.captured", "order.paid"}:
            return {"status": "ignored", "event": event_name}

        entity = (event.get("payload") or {}).get("payment", {}).get("entity") or {}
        order_id = entity.get("order_id")
        payment_id = entity.get("id")
        if not order_id or not payment_id:
            return {"status": "ignored", "reason": "missing_order_or_payment_id"}

        stmt = select(Payment).where(Payment.gateway_reference.in_([order_id, payment_id]))
        payment = (await self.db.execute(stmt)).scalars().first()
        if not payment:
            return {"status": "ignored", "reason": "payment_not_found"}

        if payment.transaction_status == "SUCCESS":
            return {"status": "already_processed", "booking_id": payment.booking_id}

        payment.transaction_status = "SUCCESS"
        payment.gateway_reference = payment_id
        await self.db.flush()

        booking = await self.db.get(Booking, payment.booking_id)
        if booking and booking.status == BookingStatus.PENDING_PAYMENT.value:
            from app.services.booking_service import BookingService
            await BookingService(self.db).confirm_after_payment(booking.id, payment.user_id)
        elif booking and booking.status in (BookingStatus.ACTIVE.value, BookingStatus.OVERSTAYING.value):
            booking.overstay_paid_amount = round(
                float(getattr(booking, "overstay_paid_amount", 0.0) or 0.0) + float(payment.amount),
                2,
            )
            booking.payment_due = max(0.0, float(booking.overstay_fee or 0.0) - booking.overstay_paid_amount) > 0
            await self.db.commit()

        return {"status": "processed", "booking_id": payment.booking_id}

    async def create_overstay_razorpay_order(self, booking_id: str, user_id: str) -> dict:
        """Create a Razorpay order for unpaid overstay charges before exit gate opens."""
        stmt = (
            select(Booking)
            .options(selectinload(Booking.slot), selectinload(Booking.facility))
            .where(Booking.id == booking_id, Booking.user_id == user_id, Booking.deleted_at.is_(None))
        )
        booking = (await self.db.execute(stmt)).scalar_one_or_none()
        if not booking:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")

        if booking.status not in (BookingStatus.ACTIVE.value, BookingStatus.OVERSTAYING.value):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Booking is not eligible for overstay payment")

        now = datetime.now(timezone.utc)
        slot_rate = (
            float(booking.slot.price_per_hour)
            if booking.slot and booking.slot.price_per_hour is not None
            else (float(booking.facility.base_price_per_hour) if booking.facility else 30.0)
        )
        over_min, over_fee = PricingService.calculate_overstay(
            end_time=booking.end_time,
            checkout_time=now,
            slot_rate=slot_rate,
            grace_minutes=settings.OVERSTAY_GRACE_MINUTES,
            multiplier=settings.OVERSTAY_RATE_MULTIPLIER,
        )
        paid_amt = float(getattr(booking, "overstay_paid_amount", 0.0) or 0.0)
        due_amt = round(max(0.0, over_fee - paid_amt), 2)
        if due_amt <= 0:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No overstay charges due")

        booking.status = BookingStatus.OVERSTAYING.value
        booking.overstay_minutes = over_min
        booking.overstay_fee = over_fee
        booking.payment_due = True
        booking.updated_at = now

        amount_in_paise = int(round(due_amt * 100))
        order_id = self._create_gateway_order(
            amount_in_paise,
            receipt=f"ovr_{booking.id[-20:]}",
            prefix="order_mock_ovr_",
        )

        payment = Payment(
            id=f"PAY_OVR_{uuid.uuid4().hex}",
            booking_id=booking.id,
            user_id=user_id,
            amount=due_amt,
            currency="INR",
            transaction_status="PENDING",
            gateway_reference=order_id,
            created_at=now,
        )
        self.db.add(payment)
        await self.db.commit()

        return {
            "order_id": order_id,
            "amount": amount_in_paise,
            "currency": "INR",
            "key": RAZORPAY_KEY_ID or "rzp_test_mockkey",
            "name": "ParkEase AI",
            "description": f"Overstay Extra Charges ({over_min} mins)",
            "booking_id": booking.id,
        }

    async def verify_overstay_payment(
        self,
        razorpay_payment_id: str,
        razorpay_order_id: str,
        razorpay_signature: str,
        user_id: str,
    ) -> dict:
        """Verify Razorpay payment for overstay extra charges and unlock exit OTP."""
        self._verify_gateway_signature(razorpay_payment_id, razorpay_order_id, razorpay_signature)

        stmt = select(Payment).where(
            Payment.gateway_reference.in_([razorpay_order_id, razorpay_payment_id]),
            Payment.user_id == user_id,
        )
        payment = (await self.db.execute(stmt)).scalars().first()
        if not payment:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment record not found")

        if payment.transaction_status == "SUCCESS":
            return {"status": "success", "booking_id": payment.booking_id, "overstay_paid": float(payment.amount)}

        stmt_bk = select(Booking).where(Booking.id == payment.booking_id).with_for_update()
        booking = (await self.db.execute(stmt_bk)).scalar_one_or_none()
        if not booking or booking.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")

        now = datetime.now(timezone.utc)
        payment.transaction_status = "SUCCESS"
        payment.gateway_reference = razorpay_payment_id
        booking.overstay_paid_amount = round(
            float(getattr(booking, "overstay_paid_amount", 0.0) or 0.0) + float(payment.amount),
            2,
        )
        booking.payment_due = max(0.0, float(booking.overstay_fee or 0.0) - booking.overstay_paid_amount) > 0
        booking.updated_at = now
        await self.db.commit()

        return {
            "status": "success",
            "booking_id": booking.id,
            "overstay_paid_amount": booking.overstay_paid_amount,
            "payment_due": booking.payment_due,
        }
