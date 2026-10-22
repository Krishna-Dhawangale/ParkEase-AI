# ParkEase AI: Concurrency Evaluation Results

> **Experimental Condition:** The experiment demonstrated correct concurrent-booking behavior under the tested local workload up to 100 simultaneous requests. This evaluation utilized a local client/server environment. This test isolates the concurrency handling mechanisms but does not establish production-scale performance over external mobile networks. Each concurrency level (1, 10, 25, 50, 75, 100) was executed three independent times utilizing isolated future time windows to prevent state overlap.

## 1. Academic Results Table

| Concurrent Requests | Successful Bookings | HTTP 409 Conflict | HTTP 500 Error | Avg Latency (ms) | Max Latency (ms) | DB Duplicates |
|---------------------|---------------------|-------------------|----------------|------------------|------------------|---------------|
| 1                   | 1                   | 0                 | 0              | 116.0            | 296.2            | 0             |
| 10                  | 1                   | 9                 | 0              | 80.8             | 274.9            | 0             |
| 25                  | 1                   | 24                | 0              | 436.6            | 589.9            | 0             |
| 50                  | 1                   | 49                | 0              | 725.7            | 834.3            | 0             |
| 75                  | 1                   | 74                | 0              | 766.9            | 906.7            | 0             |
| 100                 | 1                   | 99                | 0              | 870.2            | 1053.0           | 0             |

*Note: 18 out of 18 test runs completed with zero HTTP 500 errors and zero duplicate database bookings.*

---

## 2. Experimental Graphs

### Graph 1: Concurrent Requests vs Average End-to-End HTTP Latency
![Graph 1: Average Latency](C:\Users\ASUS\.gemini\antigravity-ide\brain\9a57d088-f364-42e0-bc5c-282243339644\graph1_avg_latency.png)

### Graph 2: Concurrent Requests vs Maximum End-to-End HTTP Latency
![Graph 2: Maximum Latency](C:\Users\ASUS\.gemini\antigravity-ide\brain\9a57d088-f364-42e0-bc5c-282243339644\graph2_max_latency.png)

### Graph 3: Concurrent Requests vs HTTP Response Outcomes
![Graph 3: HTTP Outcomes Grouped Bar Chart](C:\Users\ASUS\.gemini\antigravity-ide\brain\9a57d088-f364-42e0-bc5c-282243339644\graph3_outcomes.png)

