import asyncio
import os
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

async def check():
    engine = create_async_engine(os.environ["DATABASE_URL"])
    async with engine.begin() as conn:
        result = await conn.execute(text('SELECT role, count(*) FROM users GROUP BY role;'))
        rows = result.fetchall()
        print("Users by role in PostgreSQL:")
        for r in rows:
            print(f"- {r[0]}: {r[1]}")

if __name__ == '__main__':
    asyncio.run(check())
