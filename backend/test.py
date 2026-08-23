import asyncio
import asyncpg
import json

async def run():
    conn = await asyncpg.connect('postgresql://postgres:ParkEaseAI@127.0.0.1:5432/parkease_ai')
    row = await conn.fetchrow("SELECT draft_digital_twin_json FROM facilities WHERE name='amazon'")
    if row:
        val = row[0]
        # asyncpg parses JSON automatically if it is JSON type. If not, it might be string.
        if isinstance(val, str):
            val = json.loads(val)
        print("Keys in draft:", val.keys())
        if 'project' in val:
            print("Project keys:", val['project'].keys())
            if 'floors' in val['project']:
                floors = val['project']['floors']
                print(f"Number of floors: {len(floors)}")
                for i, f in enumerate(floors):
                    print(f"  Floor {i} ID: {f.get('id')} - Name: {f.get('name')}")
                    objects = f.get('objects', [])
                    print(f"  Floor {i} objects count: {len(objects)}")
                    if objects:
                        print(f"    First object keys: {objects[0].keys()}")
                        print(f"    First object type: {objects[0].get('type')}")
                        print(f"    First object hidden: {objects[0].get('hidden')}")
                        print(f"    First object layer: {objects[0].get('layer')}")
            else:
                print("No 'floors' in project")
        else:
            print("No 'project' in draft")
    else:
        print("No row found")
    await conn.close()

asyncio.run(run())
