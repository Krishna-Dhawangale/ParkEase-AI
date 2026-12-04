import os
import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

async def main():
    engine = create_async_engine(os.environ['DATABASE_URL'])
    async with engine.connect() as conn:
        await conn.execute(text('UPDATE facilities SET latitude = 21.1458, longitude = 79.0882 WHERE name = ''wipro'''))
        await conn.commit()
        print('Updated wipro facility')

asyncio.run(main())
