import asyncio
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text
from app.core.config import settings
from app.services.booking_service import BookingService
from app.schemas.booking import BookingCreateRequest
from datetime import datetime, timezone, timedelta

async def main():
    engine = create_async_engine(settings.DATABASE_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with async_session() as session:
        service = BookingService(session)
        now = datetime.now(timezone.utc)
        req = BookingCreateRequest(
            facility_id="d5febb7e-0685-474b-84dc-46e286f5716c",
            floor_id="fl_d5febb7e_floor-1",
            slot_id="parking-slot-1786955426102",  # Not prefixed!
            vehicle_id="demo-vehicle-id",
            start_time=now,
            end_time=now + timedelta(hours=1)
        )
        try:
            bk = await service.create_booking("siSrAiEGkVNwT5qmyOnB0HaiKcD3", req)
            print("Success:", bk)
        except Exception as e:
            print("Error:", repr(e))
            import traceback
            traceback.print_exc()
    await engine.dispose()

asyncio.run(main())
