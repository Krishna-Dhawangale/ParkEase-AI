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
import razorpay
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.payment import Payment
from app.models.booking import Booking
from app.core.config import settings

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
        if booking.payment_expires_at and booking.payment_expires_at < now:
            raise HTTPException(status_code=status.HTTP_410_GONE, detail="Payment window expired")

        amount_in_paise = int(booking.total_amount * 100)
        # Razorpay Test mode requires INR. We override the facility currency to guarantee payment works for all facilities.
        currency = "INR"
        
        order_id = ""
        # Create Razorpay Order
        if client:
            try:
                razorpay_order = client.order.create({
                    "amount": amount_in_paise,
                    "currency": currency,
                    "receipt": booking_id,
                    "payment_capture": "1"
                })
                order_id = razorpay_order['id']
            except Exception as e:
                logger.error(f"Razorpay order creation failed: {e}")
                raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Payment gateway error")
        else:
            # Development Mode Mock
            logger.info("Using mocked Razorpay order since credentials are not configured.")
            order_id = f"order_mock_{uuid.uuid4().hex[:10]}"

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
            "description": f"Parking Reservation",
            "booking_id": booking_id,
        }

    async def verify_payment(self, razorpay_payment_id: str, razorpay_order_id: str, razorpay_signature: str, user_id: str) -> dict:
        """
        Verifies Razorpay signature and confirms booking.
        """
        # Verification Logic
        if client and RAZORPAY_KEY_SECRET:
            try:
                generated_signature = hmac.new(
                    bytes(RAZORPAY_KEY_SECRET, 'utf-8'),
                    bytes(f"{razorpay_order_id}|{razorpay_payment_id}", 'utf-8'),
                    hashlib.sha256
                ).hexdigest()

                if generated_signature != razorpay_signature:
                    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid payment signature")
            except Exception as e:
                logger.error(f"Signature verification failed: {e}")
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Payment verification failed")
        else:
            # Development mode verification mock
            if not razorpay_payment_id.startswith("pay_") and not razorpay_payment_id.startswith("mock_"):
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid mock payment ID")
            
        # Find payment by gateway_reference
        from sqlalchemy import select
        stmt = select(Payment).where(Payment.gateway_reference == razorpay_order_id, Payment.user_id == user_id)
        result = await self.db.execute(stmt)
        payment = result.scalars().first()

        if not payment:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment record not found")

        if payment.transaction_status == "SUCCESS":
            # Idempotency check: Already processed
            return {"status": "success", "booking_id": payment.booking_id}

        # Update payment
        payment.transaction_status = "SUCCESS"
        payment.gateway_reference = razorpay_payment_id
        await self.db.commit()

        # Call Booking Service to confirm booking
        from app.services.booking_service import BookingService
        booking_svc = BookingService(self.db)
        await booking_svc.confirm_after_payment(payment.booking_id, user_id)
        
        return {"status": "success", "booking_id": payment.booking_id}
