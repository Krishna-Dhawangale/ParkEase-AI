import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.sql import text

async def main():
    engine = create_async_engine('postgresql+asyncpg://postgres:ParkEaseAI@127.0.0.1:5432/parkease_ai')
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM facilities WHERE name IN ('TestCreate', 'Test Facility 2')"))
        result = await conn.execute(text('SELECT id, name, status, tenant_id FROM facilities'))
        for row in result:
            print(dict(row._mapping))

asyncio.run(main())
