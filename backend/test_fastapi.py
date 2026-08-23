import asyncio
from httpx import AsyncClient
from app.main import app
import sys

async def run():
    async with AsyncClient(app=app, base_url="http://test") as ac:
        payload = {'project': {'floors': [{'id': 'floor-1', 'name': 'Floor 1', 'level': 1, 'objects': [{'id': 'parking-slot-123', 'type': 'parking-slot', 'layer': 'Parking Slots', 'name': 'Slot 1'}]}]}}
        response = await ac.post("/api/v1/facilities/38cfc93a-6f5c-49f3-9ccf-34187f6d859b/digital-twin?publish=true", json=payload)
        print(response.status_code)
        if response.status_code == 500:
            print(response.text)
        
try:
    asyncio.run(run())
except Exception as e:
    import traceback
    traceback.print_exc()
