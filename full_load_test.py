import asyncio
import aiohttp
import time
from collections import Counter

API_URL = "http://localhost:8000/api/v1/bookings"

payload = {
    "facility_id": "38cfc93a-6f5c-49f3-9ccf-34187f6d859b",
    "floor_id": "floor-1",
    "slot_id": "parking-slot-1786955426102",
    "vehicle_id": "veh_88a67df7e2",
    "start_time": "2026-12-05T10:00:00Z", # Ensure unique future time slot to prevent conflicts with old tests
    "end_time": "2026-12-05T12:00:00Z"
}

TOKEN = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJleHAiOjE3OTI5MDMwMDUsInN1YiI6IjIiLCJpYXQiOjE3OTAzMTEwMDV9.8oci9cP0TjU4MQONPAvtqK2enOvK96xCpzUio2rgDeQ"

async def make_booking(session):
    start = time.time()
    headers = {"Authorization": f"Bearer {TOKEN}"}
    async with session.post(API_URL, json=payload, headers=headers) as response:
        latency = (time.time() - start) * 1000
        return response.status, latency

async def run_test(num_requests):
    print(f"\n--- Running Concurrency Level: {num_requests} ---")
    async with aiohttp.ClientSession() as session:
        tasks = [make_booking(session) for _ in range(num_requests)]
        results = await asyncio.gather(*tasks)
        
        statuses = [status for status, _ in results]
        latencies = sorted([lat for _, lat in results])
        
        counts = Counter(statuses)
        
        print(f"Total Requests: {num_requests}")
        print(f"Successful Bookings (200/201): {counts.get(201, 0) + counts.get(200, 0)}")
        print(f"Conflicts (409): {counts.get(409, 0)}")
        print(f"Server Errors (500): {counts.get(500, 0)}")
        
        other_errors = sum(v for k, v in counts.items() if k not in (200, 201, 409, 500))
        if other_errors:
            print(f"Other HTTP Errors: {other_errors}")
            print(f"Raw Counts: {counts}")
        
        print(f"Latencies (End-to-End HTTP Request-Response):")
        print(f"  Average: {sum(latencies)/len(latencies):.2f} ms")
        print(f"  Min:     {latencies[0]:.2f} ms")
        print(f"  Median:  {latencies[len(latencies)//2]:.2f} ms")
        print(f"  P90:     {latencies[int(len(latencies)*0.90)]:.2f} ms")
        print(f"  P95:     {latencies[int(len(latencies)*0.95)]:.2f} ms")
        print(f"  P99:     {latencies[int(len(latencies)*0.99)] if len(latencies)>100 else latencies[-1]:.2f} ms")
        print(f"  Max:     {latencies[-1]:.2f} ms")

async def main():
    print("PHASE 3 - Single Request Validation:")
    await run_test(1)
    
    # Change time window so next tests don't overlap with the single request
    payload["start_time"] = "2026-12-06T10:00:00Z"
    payload["end_time"] = "2026-12-06T12:00:00Z"
    
    print("\nPHASE 4 - Controlled Concurrency Tests:")
    for level in [10, 25, 50, 75, 100]:
        await run_test(level)
        # Advance time window for each level to ensure a fresh slot test
        day = int(payload["start_time"][8:10]) + 1
        payload["start_time"] = f"2026-12-{day:02d}T10:00:00Z"
        payload["end_time"] = f"2026-12-{day:02d}T12:00:00Z"

if __name__ == "__main__":
    asyncio.run(main())
