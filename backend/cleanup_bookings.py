import asyncio
from app.core.database import AsyncSessionLocal
from app.models.booking import Booking
from sqlalchemy import update
from datetime import datetime, timezone

async def cleanup():
    async with AsyncSessionLocal() as db:
        stmt = update(Booking).where(
            Booking.facility_id == 'd5febb7e-0685-474b-84dc-46e286f5716c',
            Booking.status.in_(['PENDING_PAYMENT', 'CONFIRMED'])
        ).values(status='CANCELLED', cancelled_at=datetime.now(timezone.utc), cancellation_reason='Test cleanup')
        result = await db.execute(stmt)
        await db.commit()
        print(f'Cancelled {result.rowcount} test bookings - all slots are now free')

asyncio.run(cleanup())
