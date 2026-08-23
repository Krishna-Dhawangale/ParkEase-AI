import asyncio
import asyncpg
import json

async def run():
    conn = await asyncpg.connect('postgresql://postgres:ParkEaseAI@127.0.0.1:5432/parkease_ai')
    rows = await conn.fetch("SELECT id, name, draft_digital_twin_json FROM facilities WHERE name='amazon'")
    print(f'Found {len(rows)} facilities named amazon')
    for r in rows:
        draft = r['draft_digital_twin_json']
        if isinstance(draft, str):
            draft = json.loads(draft)
        obj_count = -1
        if draft and 'project' in draft and 'floors' in draft['project']:
            obj_count = len(draft['project']['floors'][0]['objects'])
        print(f"ID: {r['id']}, Objects: {obj_count}")
    await conn.close()

asyncio.run(run())
