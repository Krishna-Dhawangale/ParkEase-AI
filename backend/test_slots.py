import asyncio
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text
from app.core.config import settings

async def main():
    engine = create_async_engine(settings.DATABASE_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with async_session() as session:
        result = await session.execute(text("SELECT draft_digital_twin_json FROM facilities WHERE name LIKE '%test%'"))
        f = result.scalar_one_or_none()
        import json
        if f:
            print(json.dumps(f)[:500])
        else:
            print("Not found")

asyncio.run(main())
