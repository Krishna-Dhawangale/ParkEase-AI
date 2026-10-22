import asyncio
import httpx

async def main():
    async with httpx.AsyncClient() as client:
        # We need a user token. Let's just create a raw booking in DB to bypass auth,
        # OR just call the endpoint and see if it returns 401.
        r = await client.post("http://127.0.0.1:8000/api/v1/bookings/", json={
            "facility_id": "d5febb7e-0685-474b-84dc-46e286f5716c",
            "floor_id": "fl_d5febb7e_floor-1",
            "slot_id": "parking-slot-1786955426102",
            "vehicle_id": "demo-vehicle-id",
            "start_time": "2026-09-14T11:00:00Z",
            "end_time": "2026-09-14T13:00:00Z"
        })
        print(r.status_code, r.text)

asyncio.run(main())
