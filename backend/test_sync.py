import asyncio
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text
from app.core.config import settings
from app.api.v1.endpoints.slots import _auto_sync_twin_slots

async def main():
    engine = create_async_engine(settings.DATABASE_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with async_session() as session:
        await _auto_sync_twin_slots(session, 'd5febb7e-0685-474b-84dc-46e286f5716c')
        await session.commit()
    await engine.dispose()
    print("Done")

asyncio.run(main())
