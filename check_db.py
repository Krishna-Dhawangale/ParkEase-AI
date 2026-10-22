import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

async def check_duplicates():
    engine = create_async_engine('postgresql+asyncpg://postgres:ParkEaseAI@127.0.0.1:5432/parkease_ai')
    async with engine.connect() as conn:
        result = await conn.execute(text("SELECT start_time, end_time, COUNT(*) FROM bookings WHERE slot_id='parking-slot-1786955426102' AND status IN ('PENDING_PAYMENT', 'CONFIRMED', 'ACTIVE') GROUP BY start_time, end_time HAVING COUNT(*) > 1"))
        rows = result.fetchall()
        if not rows:
            print('0 duplicate bookings found.')
        else:
            print(f'Duplicates: {rows}')
            
asyncio.run(check_duplicates())
