import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

async def main():
    engine = create_async_engine('postgresql+asyncpg://postgres:ParkEaseAI@127.0.0.1:5432/parkease_ai')
    async with engine.begin() as conn:
        await conn.execute(text("""
            ALTER TABLE bookings 
            ADD COLUMN IF NOT EXISTS payment_expires_at TIMESTAMPTZ, 
            ADD COLUMN IF NOT EXISTS cancelled_at TIMESTAMPTZ, 
            ADD COLUMN IF NOT EXISTS cancellation_reason VARCHAR,
            ADD COLUMN IF NOT EXISTS floor_id VARCHAR;
        """))
        print('Columns added!')
    await engine.dispose()

asyncio.run(main())
