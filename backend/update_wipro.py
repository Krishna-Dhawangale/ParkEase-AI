import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

async def main():
    engine = create_async_engine('postgresql+asyncpg://postgres:ParkEaseAI@127.0.0.1:5432/parkease_ai')
    async with engine.connect() as conn:
        await conn.execute(text('UPDATE facilities SET latitude = 21.1458, longitude = 79.0882 WHERE name = ''wipro'''))
        await conn.commit()
        print('Updated wipro facility')

asyncio.run(main())
