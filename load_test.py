import asyncio
import aiohttp
import time
import argparse

API_URL = "http://localhost:8000/api/v1/bookings"

async def make_booking(session, token, payload):
    start = time.time()
    headers = {"Authorization": f"Bearer {token}"}
    async with session.post(API_URL, json=payload, headers=headers) as response:
        latency = (time.time() - start) * 1000
        # return the status code, latency, and the response text for debugging
        response_text = await response.text()
        return response.status, latency, response_text

async def run_concurrency_test(token, num_requests=100):
    # WARNING: You must replace these with ACTUAL IDs from your database
    # or the test will just return 404 Not Found or 422 Validation Error
    payload = {
        "facility_id": "38cfc93a-6f5c-49f3-9ccf-34187f6d859b",
        "floor_id": "floor-1",
        "slot_id": "parking-slot-1786955426102",
        "vehicle_id": "veh_88a67df7e2",
        "start_time": "2026-12-01T10:00:00Z",
        "end_time": "2026-12-01T12:00:00Z"
    }

    print(f"Starting load test with {num_requests} concurrent requests...")
    
    async with aiohttp.ClientSession() as session:
        tasks = [make_booking(session, token, payload) for _ in range(num_requests)]
        results = await asyncio.gather(*tasks)
        
        successes = sum(1 for status, _, _ in results if status in (200, 201))
        conflicts = sum(1 for status, _, _ in results if status == 409)
        others = [(status, text) for status, _, text in results if status not in (200, 201, 409)]
        latencies = [lat for _, lat, _ in results]
        
        print(f"\n--- Concurrency Test Results ---")
        print(f"Total Requests: {num_requests}")
        print(f"Successful Bookings: {successes}")
        print(f"Conflicts (Prevented Double-Bookings): {conflicts}")
        
        if others:
            print(f"Other Errors: {len(others)}")
            print(f"Sample Error: Status {others[0][0]}, {others[0][1]}")
            
        print(f"\nAverage Latency: {sum(latencies)/len(latencies):.2f} ms")
        print(f"Max Latency: {max(latencies):.2f} ms")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ParkEase AI Load Tester")
    parser.add_argument("--token", required=True, help="Your JWT Bearer Token")
    parser.add_argument("--requests", type=int, default=100, help="Number of concurrent requests")
    
    args = parser.parse_args()
    asyncio.run(run_concurrency_test(args.token, args.requests))
