import asyncio
import asyncpg
import json

async def main():
    conn = await asyncpg.connect('postgresql://postgres:ParkEaseAI@127.0.0.1:5432/parkease_ai')
    row = await conn.fetchrow("SELECT draft_digital_twin_json FROM facilities WHERE name='test Parking'")
    if row:
        draft = row['draft_digital_twin_json']
        if isinstance(draft, str):
            draft = json.loads(draft)
        for floor in draft.get('project', {}).get('floors', []):
            slots = [obj for obj in floor.get('objects', []) if 'slot' in obj.get('type', '')]
            for s in slots[:5]:
                print(s.get('id'), s.get('type'))
    await conn.close()

asyncio.run(main())
