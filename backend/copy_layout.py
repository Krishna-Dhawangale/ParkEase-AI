import asyncio
import asyncpg
import json

async def run():
    c = await asyncpg.connect('postgresql://postgres:ParkEaseAI@127.0.0.1:5432/parkease_ai')
    
    # Get test parking (Nagpur)
    rows1 = await c.fetch("SELECT id, draft_digital_twin_json FROM facilities WHERE name = 'test Parking'")
    if not rows1:
        print("test Parking not found")
        return
    test_parking = rows1[0]
    
    # Get amazon (Warud)
    rows2 = await c.fetch("SELECT id FROM facilities WHERE name = 'amazon'")
    if not rows2:
        print("amazon not found")
        return
    amazon = rows2[0]
    
    print("test_parking id:", test_parking['id'])
    print("amazon id:", amazon['id'])
    
    if test_parking['draft_digital_twin_json']:
        print("Copying draft from test_parking to amazon...")
        await c.execute(
            "UPDATE facilities SET draft_digital_twin_json = $1 WHERE id = $2",
            test_parking['draft_digital_twin_json'], amazon['id']
        )
        print("Copied successfully.")
    else:
        print("No draft found in test_parking.")
        
    await c.close()

asyncio.run(run())
