import asyncio
import httpx

async def main():
    async with httpx.AsyncClient() as client:
        # Note: Since auth is required, this will return 401 without a token.
        # But we can see if it returns 500 or something.
        r = await client.post("http://127.0.0.1:8000/api/v1/payments/create-order", json={
            "booking_id": "BK_25bad6eefd4a4fed993fe4a1cd94a7bb"
        })
        print(r.status_code, r.text)

asyncio.run(main())
