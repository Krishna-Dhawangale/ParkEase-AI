# ParkEase AI: Experimental Evaluation & Performance Analysis Plan

> **Academic Integrity Statement:** This document outlines the required experimental methodology to validate the performance claims of ParkEase AI. No numerical results (latencies, costs, scaling limits) are presented unless they are either calculated from a stated formula, extracted from published literature, or represent a target for future physical measurement.

---

## A. REVIEW OF EXISTING PAPER CLAIMS

### 1. Classification of Current Claims
Based on a review of the current project documentation and requirement files, the following claims have been identified and classified:

* **"API response time under 45 ms"**: 
  * *Classification:* **Unsupported/Currently Unverifiable**.
  * *Status:* Needs actual measurement using a load testing tool (e.g., Locust or Apache JMeter).
* **"Estimated CAPEX reduction to under $5/slot"**:
  * *Classification:* **Calculated from Assumptions**.
  * *Status:* Based on the assumption that traditional IoT sensors cost ~$50-$100 per slot and cloud infrastructure costs scale efficiently. Must be labeled clearly as a *theoretical calculation*, not an empirical measurement.
* **"Concurrent booking prevention (0% double-booking)"**:
  * *Classification:* **Theoretical (Algorithmically Guaranteed)**.
  * *Status:* Based on PostgreSQL's `SELECT FOR UPDATE NOWAIT`. Must be empirically verified through concurrent script testing.
* **"UI rendering up to 500 concurrent objects under 50ms"**:
  * *Classification:* **Unsupported/Currently Unverifiable**.
  * *Status:* Needs actual client-side performance profiling using Chrome DevTools.

---

## B. REAL PERFORMANCE EVALUATION PLAN

To replace the theoretical values with real data, the following experiments must be conducted on the deployed ParkEase AI system.

### Experiment 1: Booking Transaction Latency & Concurrency
* **What to measure**: The time taken from the `POST /api/v1/bookings` request to the database transaction commit, and the system's ability to reject concurrent overlapping requests.
* **How to measure**: Use a Python script with `asyncio` and `aiohttp` to send 100 simultaneous booking requests to the exact same parking slot for the exact same time window.
* **Environment**: 
  * Backend: FastAPI running on Uvicorn (local or specific AWS instance)
  * Database: PostgreSQL (local or RDS)
* **Raw Data Collection**:
  * Total Requests Sent
  * Successful Bookings (Expected: 1)
  * HTTP 409 Conflicts (Expected: 99)
  * Average Response Time (ms)
  * P95 Response Time (ms)

### Experiment 2: Spatial Search Performance (Haversine)
* **What to measure**: Time taken to compute the nearest facilities using the bounding-box + Haversine SQL query.
* **How to measure**: Seed the database with 1,000, 5,000, and 10,000 dummy facilities. Execute the `GET /api/v1/facilities/nearby` endpoint.
* **Raw Data Collection**: DB Query Execution Time (measured via PostgreSQL `EXPLAIN ANALYZE`).

### Experiment 3: WebSocket Update Latency
* **What to measure**: The time delay between a slot state change in the DB and the JSON message arriving at the client.
* **How to measure**: Write a client script that connects to the WebSocket, triggers a booking via REST API, and logs the timestamp difference between the REST 200 OK and the WebSocket push event.

---

## C. COMPARISON WITH EXISTING RESEARCH

*This table strictly relies on features documented in the referenced smart parking literature. If a paper does not explicitly mention a feature, it is marked as "Not reported".*

| Feature | ParkEase AI (This Study) | Paper 1 (IoT Driven) | Paper 2 (Computer Vision) | Paper 4 (IntelliPark) |
| :--- | :--- | :--- | :--- | :--- |
| **Primary State Mechanism** | Software-First (DB Locking) | Hardware (IR/Ultrasonic) | Camera (ANPR) | Hardware (IR/NodeMCU) |
| **Interactive Digital Twin** | Yes | Not reported | No (Basic App) | No (Basic Map) |
| **Per-Slot Hardware Dependency** | No (Optional) | Yes | No (Camera per zone) | Yes |
| **Multi-Tenancy** | Yes | Not reported | Not reported | Not reported |
| **Pessimistic Concurrency Control**| Yes | Not reported | Not reported | Not reported |
| **Dynamic Pricing Computation** | Yes | Not reported | Yes | Yes |

---

## D. PERFORMANCE TABLE (Awaiting Data)

*This table is currently unpopulated pending the execution of the evaluation plan.*

| Metric | ParkEase AI | Existing IoT Systems | Measurement / Source |
| :--- | :--- | :--- | :--- |
| **Average Booking API Latency** | Not measured | Not reported | Awaiting Load Test |
| **Max Concurrent Users (Tested)**| Not measured | Not reported | Awaiting Load Test |
| **Double-Booking Rate** | Not measured | Not reported | Awaiting Concurrency Test |
| **Slot Rendering Time (Canvas)** | Not measured | Not applicable | Awaiting Chrome Profiling |

---

## E. GRAPHS TO CREATE (Once Data is Collected)

Do **NOT** create graphs until the data from Section B is collected. Once collected, use the following specifications:

1. **API Response Time vs. Concurrent Requests (Line Graph)**
   * *X-axis*: Number of concurrent requests (10, 50, 100, 500)
   * *Y-axis*: Response Time (ms)
   * *Requirement*: Include error bars for standard deviation across 5 test runs.
2. **Concurrency Resolution (Bar Chart)**
   * *X-axis*: Total simultaneous requests to a single slot.
   * *Y-axis*: Count of responses.
   * *Categories*: "Success (HTTP 200/201)" vs "Rejected (HTTP 409 Conflict)".
   * *Requirement*: Validates the S2PL Pessimistic Locking algorithm.

---

## F. EXPERIMENTAL DATA COLLECTION SCRIPT

To collect the concurrency data (Experiment 1), run the following Python script against your local running instance. This will generate the raw data needed for the paper.

```python
import asyncio
import aiohttp
import time

API_URL = "http://localhost:8000/api/v1/bookings"
# Note: Replace with a valid JWT token and valid slot_id for your system
HEADERS = {"Authorization": "Bearer YOUR_JWT_TOKEN"} 
PAYLOAD = {
    "facility_id": "test_facility",
    "floor_id": "test_floor",
    "slot_id": "test_slot_1",
    "start_time": "2024-12-01T10:00:00Z",
    "end_time": "2024-12-01T12:00:00Z"
}

async def make_booking(session):
    start = time.time()
    async with session.post(API_URL, json=PAYLOAD, headers=HEADERS) as response:
        latency = (time.time() - start) * 1000
        return response.status, latency

async def run_concurrency_test(num_requests=100):
    async with aiohttp.ClientSession() as session:
        tasks = [make_booking(session) for _ in range(num_requests)]
        results = await asyncio.gather(*tasks)
        
        successes = sum(1 for status, _ in results if status in (200, 201))
        conflicts = sum(1 for status, _ in results if status == 409)
        latencies = [lat for _, lat in results]
        
        print(f"--- Concurrency Test Results ---")
        print(f"Total Requests: {num_requests}")
        print(f"Successful Bookings: {successes}")
        print(f"Conflicts (Prevented Double-Bookings): {conflicts}")
        print(f"Average Latency: {sum(latencies)/len(latencies):.2f} ms")
        print(f"Max Latency: {max(latencies):.2f} ms")

if __name__ == "__main__":
    asyncio.run(run_concurrency_test(100))
```

---

## G. COST COMPARISON METODOLOGY

If hardware cost savings are mentioned in the paper, they must be presented as a **theoretical cost projection**, not an experimental measurement.

**Calculation Formula Used:**
* `IoT Sensor Approach Cost = (Cost per Sensor + Installation) × Number of Slots`
* `ParkEase AI Approach Cost = Cloud Server Monthly Hosting`

*Example Academic Phrasing:*
> "Based on current market estimates for ultrasonic parking sensors ($50 per unit), a 500-slot facility would require approximately $25,000 in physical sensor CAPEX. In contrast, the proposed ParkEase AI architecture substitutes slot-level physical sensing with algorithmic concurrency control (row-level locking). Consequently, the calculated hardware dependency for the reservation mechanism is reduced to zero, shifting costs to cloud infrastructure overhead, which remains a subject for future longitudinal measurement."

---

## H. FINAL PAPER QUALITY GUIDELINES

To ensure reviewer-safety and academic integrity, apply these rules when writing the final draft:
1. **Never** use the word "proved" unless backed by statistical significance. Use "demonstrated" or "indicated".
2. **Replace** "100% reliable" with "Algorithmic enforcement prevents double-booking at the database level."
3. **Replace** "Significantly faster" with "Designed for low latency; physical measurements are part of future validation."
4. **Always** specify the environment where a test was run (e.g., "Tested on an Intel i7 processor with 16GB RAM running PostgreSQL 14").
