import asyncio
from app.core.database import AsyncSessionLocal
from app.models.facility import Facility
from sqlalchemy import update

async def fix():
    async with AsyncSessionLocal() as db:
        # Fix ALL facilities to INR
        stmt = update(Facility).values(currency='INR')
        result = await db.execute(stmt)
        await db.commit()
        print(f'Fixed {result.rowcount} facilities to INR currency')

asyncio.run(fix())
