import asyncio
import aiohttp
import time
import csv
from collections import Counter
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text
from datetime import datetime, timedelta

API_URL = "http://localhost:8000/api/v1/bookings"
DB_URL = "postgresql+asyncpg://postgres:ParkEaseAI@127.0.0.1:5432/parkease_ai"
TOKEN = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJleHAiOjE3OTI5MDMwMDUsInN1YiI6IjIiLCJpYXQiOjE3OTAzMTEwMDV9.8oci9cP0TjU4MQONPAvtqK2enOvK96xCpzUio2rgDeQ"

payload_template = {
    "facility_id": "38cfc93a-6f5c-49f3-9ccf-34187f6d859b",
    "floor_id": "floor-1",
    "slot_id": "parking-slot-1786955426102",
    "vehicle_id": "veh_88a67df7e2"
}

engine = create_async_engine(DB_URL)

async def check_db_duplicates(start_time_str, end_time_str):
    async with engine.connect() as conn:
        query = text("""
            SELECT COUNT(*) 
            FROM bookings 
            WHERE slot_id='parking-slot-1786955426102' 
              AND status IN ('PENDING_PAYMENT', 'CONFIRMED', 'ACTIVE')
              AND start_time = :st AND end_time = :et
        """)
        result = await conn.execute(query, {"st": start_time_str, "et": end_time_str})
        count = result.scalar()
        # If count > 1, there are duplicates. 
        # The number of duplicates is (count - 1) if count > 0 else 0
        duplicates = max(0, count - 1)
        return count, duplicates

async def make_booking(session, payload):
    start = time.time()
    headers = {"Authorization": f"Bearer {TOKEN}"}
    try:
        async with session.post(API_URL, json=payload, headers=headers) as response:
            latency = (time.time() - start) * 1000
            return response.status, latency
    except Exception as e:
        latency = (time.time() - start) * 1000
        print(f"Request exception: {e}")
        return 999, latency

async def run_test_iteration(session, num_requests, run_number, base_time):
    # Create unique time window for this run
    start_time_dt = base_time + timedelta(hours=run_number * 2)
    end_time_dt = start_time_dt + timedelta(hours=2)
    start_time_str = start_time_dt.isoformat() + "Z"
    end_time_str = end_time_dt.isoformat() + "Z"

    payload = payload_template.copy()
    payload["start_time"] = start_time_str
    payload["end_time"] = end_time_str

    print(f"  [Run {run_number}] Concurrency {num_requests} (Window: {start_time_str})")
    
    tasks = [make_booking(session, payload) for _ in range(num_requests)]
    results = await asyncio.gather(*tasks)
    
    statuses = [r[0] for r in results]
    latencies = sorted([r[1] for r in results])
    counts = Counter(statuses)
    
    # Check DB
    db_count, duplicates = await check_db_duplicates(start_time_dt, end_time_dt)
    
    # Calculate metrics
    success = counts.get(200, 0) + counts.get(201, 0)
    http_409 = counts.get(409, 0)
    http_500 = counts.get(500, 0)
    other_errors = num_requests - success - http_409 - http_500
    
    avg_lat = sum(latencies) / len(latencies)
    min_lat = latencies[0]
    max_lat = latencies[-1]
    med_lat = latencies[len(latencies)//2]
    
    p90 = latencies[int(len(latencies)*0.90)] if len(latencies) > 10 else max_lat
    p95 = latencies[int(len(latencies)*0.95)] if len(latencies) > 20 else max_lat
    p99 = latencies[int(len(latencies)*0.99)] if len(latencies) > 50 else max_lat
    
    # Check consistency
    if success != db_count:
        print(f"    WARNING: HTTP successes ({success}) != DB records ({db_count})")
        
    row = {
        "concurrency": num_requests,
        "run_number": run_number,
        "total_requests": num_requests,
        "success": success,
        "http_409": http_409,
        "http_500": http_500,
        "other_errors": other_errors,
        "min_latency_ms": round(min_lat, 2),
        "avg_latency_ms": round(avg_lat, 2),
        "median_latency_ms": round(med_lat, 2),
        "p90_latency_ms": round(p90, 2),
        "p95_latency_ms": round(p95, 2),
        "p99_latency_ms": round(p99, 2),
        "max_latency_ms": round(max_lat, 2),
        "db_duplicates": duplicates,
        "db_total_success": db_count
    }
    return row

async def main():
    levels = [1, 10, 25, 50, 75, 100]
    runs = 3
    base_time = datetime(2027, 1, 1, 10, 0, 0) # Use 2027 to ensure completely fresh state
    
    csv_file = "concurrency_test_raw_results.csv"
    txt_file = "concurrency_test_report.txt"
    
    fields = [
        "concurrency", "run_number", "total_requests", "success", "http_409", 
        "http_500", "other_errors", "min_latency_ms", "avg_latency_ms", 
        "median_latency_ms", "p90_latency_ms", "p95_latency_ms", "p99_latency_ms", 
        "max_latency_ms", "db_duplicates", "db_total_success"
    ]
    
    all_results = []
    
    with open(csv_file, 'w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        
        async with aiohttp.ClientSession() as session:
            for level in levels:
                print(f"\n--- Testing Concurrency Level: {level} ---")
                for run_num in range(1, runs + 1):
                    # Advance base_time entirely per level/run to avoid any overlap
                    current_base = base_time + timedelta(days=level, hours=run_num*2)
                    
                    row = await run_test_iteration(session, level, run_num, current_base)
                    writer.writerow(row)
                    all_results.append(row)
                    f.flush()
                    
                    # Small delay between runs to let DB pool rest and avoid external "warmup anomalies"
                    await asyncio.sleep(2)
    
    # Generate Text Report
    with open(txt_file, 'w') as f:
        f.write("PARK EASE AI - FRESH EXPERIMENTAL CONCURRENCY REPORT\n")
        f.write("="*60 + "\n\n")
        f.write("1. Test Environment:\n")
        f.write("- Target Facility: 38cfc93a-6f5c-49f3-9ccf-34187f6d859b\n")
        f.write("- Target Slot: parking-slot-1786955426102\n")
        f.write("- Time Windows: Fresh, isolated windows starting from Jan 1, 2027\n")
        f.write("- Database Check: Direct PostgreSQL COUNT via asyncpg immediately after each run\n\n")
        
        f.write("2. Raw Results Summary:\n")
        total_tests = len(all_results)
        total_errors = sum(r['http_500'] for r in all_results)
        total_dups = sum(r['db_duplicates'] for r in all_results)
        f.write(f"- Total Test Runs: {total_tests}\n")
        f.write(f"- Total HTTP 500 Errors: {total_errors}\n")
        f.write(f"- Total DB Duplicates Observed: {total_dups}\n\n")
        
        f.write("Aggregated Results Table:\n")
        f.write(f"{'Level':<6} | {'Success':<8} | {'409s':<5} | {'500s':<5} | {'Avg Lat':<10} | {'Max Lat':<10} | {'Dups':<5}\n")
        f.write("-" * 65 + "\n")
        
        for level in levels:
            lvl_runs = [r for r in all_results if r['concurrency'] == level]
            avg_succ = sum(r['success'] for r in lvl_runs) / runs
            avg_409 = sum(r['http_409'] for r in lvl_runs) / runs
            avg_500 = sum(r['http_500'] for r in lvl_runs) / runs
            avg_lat = sum(r['avg_latency_ms'] for r in lvl_runs) / runs
            max_lat = max(r['max_latency_ms'] for r in lvl_runs)
            dups = sum(r['db_duplicates'] for r in lvl_runs)
            
            f.write(f"{level:<6} | {avg_succ:<8.1f} | {avg_409:<5.1f} | {avg_500:<5.1f} | {avg_lat:<10.1f} | {max_lat:<10.1f} | {dups:<5}\n")
            
    print("\nExperiment complete. Results saved to CSV and TXT files.")

if __name__ == "__main__":
    asyncio.run(main())
