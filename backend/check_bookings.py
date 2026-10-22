import asyncio
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text
from app.core.config import settings

async def main():
    engine = create_async_engine(settings.DATABASE_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with async_session() as session:
        result = await session.execute(text("SELECT id, user_id, status FROM bookings ORDER BY created_at DESC LIMIT 5"))
        print("Last bookings in DB:")
        for row in result:
            print(row)
    await engine.dispose()

asyncio.run(main())
