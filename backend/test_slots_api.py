import asyncio
import httpx
from datetime import datetime, timezone, timedelta

async def main():
    start = datetime.now(timezone.utc) + timedelta(hours=1)
    end = start + timedelta(hours=2)
    fac_id = 'd5febb7e-0685-474b-84dc-46e286f5716c'
    
    url = f"http://127.0.0.1:8000/api/v1/slots/available?facility_id={fac_id}&start_time={start.isoformat().replace('+00:00', 'Z')}&end_time={end.isoformat().replace('+00:00', 'Z')}"
    async with httpx.AsyncClient() as client:
        r = await client.get(url)
        print("Status code:", r.status_code)
        print("Response:", r.text)

asyncio.run(main())
