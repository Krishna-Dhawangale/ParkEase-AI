import asyncio
import asyncpg

async def run():
    conn = await asyncpg.connect('postgresql://postgres:ParkEaseAI@127.0.0.1:5432/parkease_ai')
    try:
        await conn.execute('ALTER TABLE parking_slots ADD COLUMN deleted_at TIMESTAMP WITH TIME ZONE;')
        print("Column added successfully.")
    except Exception as e:
        print("Error:", e)
    finally:
        await conn.close()

asyncio.run(run())
