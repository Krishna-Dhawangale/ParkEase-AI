import asyncio
from app.core.database import AsyncSessionLocal
from app.services.booking_service import BookingService
from app.services.payment_service import PaymentService
from app.schemas.booking import BookingCreateRequest
from datetime import datetime, timezone, timedelta
from app.models.user import User
from app.models.slot import ParkingSlot
from app.models.facility import Facility
from sqlalchemy import select

async def simulate():
    async with AsyncSessionLocal() as db:
        # Find a user
        user = (await db.execute(select(User).limit(1))).scalars().first()
        if not user:
            print("No user")
            return
            
        # Find a slot
        slot = (await db.execute(select(ParkingSlot).limit(1))).scalars().first()
        if not slot:
            print("No slot")
            return
            
        print("Using User:", user.id)
        print("Using Slot:", slot.id, "in Facility:", slot.facility_id)
        
        req = BookingCreateRequest(
            facility_id=slot.facility_id,
            floor_id=slot.floor_id,
            slot_id=slot.id,
            vehicle_id="demo-vehicle-id",
            start_time=datetime.now(timezone.utc),
            end_time=datetime.now(timezone.utc) + timedelta(hours=2)
        )
        
        svc = BookingService(db)
        try:
            booking = await svc.create_booking(user.id, req)
            print("Booking created:", booking.id)
            
            pay_svc = PaymentService(db)
            order = await pay_svc.create_razorpay_order(booking.id, user.id)
            print("Order created:", order)
        except Exception as e:
            print("ERROR:", type(e), e)

asyncio.run(simulate())
