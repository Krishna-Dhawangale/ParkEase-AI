import asyncio
from app.core.database import AsyncSessionLocal
from app.models.slot import ParkingSlot
from sqlalchemy import select

async def check():
    async with AsyncSessionLocal() as db:
        r = await db.execute(select(ParkingSlot).where(ParkingSlot.facility_id == "d5febb7e-0685-474b-84dc-46e286f5716c"))
        slots = r.scalars().all()
        print(f"test Parking has {len(slots)} slots")
        for s in slots[:3]:
            print(f"  {s.id} | {s.name} | floor={s.floor_id}")

asyncio.run(check())
