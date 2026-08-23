import asyncio
from app.core.database import AsyncSessionLocal
from sqlalchemy import text

async def check():
    async with AsyncSessionLocal() as db:
        res = await db.execute(text("SELECT id FROM facilities;"))
        print([r[0] for r in res.fetchall()])

asyncio.run(check())
