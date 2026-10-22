import asyncio
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text
from app.core.config import settings

async def main():
    engine = create_async_engine(settings.DATABASE_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with async_session() as session:
        result = await session.execute(text("SELECT id FROM facilities WHERE name LIKE '%test%'"))
        facs = result.fetchall()
        for fac in facs:
            await session.execute(text(f"DELETE FROM parking_slots WHERE facility_id = '{fac.id}'"))
            print(f"Deleted slots for facility {fac.id}")
        await session.commit()
    await engine.dispose()

asyncio.run(main())
