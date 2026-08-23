import asyncio
import httpx

async def run():
    async with httpx.AsyncClient() as client:
        payload = {'project': {'floors': [{'id': 'floor-1', 'name': 'Floor 1', 'level': 1, 'objects': [{'id': 'parking-slot-123', 'type': 'parking-slot', 'layer': 'Parking Slots', 'name': 'Slot 1'}]}]}}
        resp = await client.post('http://127.0.0.1:8000/api/v1/facilities/38cfc93a-6f5c-49f3-9ccf-34187f6d859b/digital-twin?publish=true', json=payload)
        print(resp.status_code)
        print(resp.text)

asyncio.run(run())
