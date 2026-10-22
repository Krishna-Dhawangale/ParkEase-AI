# ParkEase AI — Algorithms & Scheduling Strategies Used

> **A comprehensive reference of every algorithm, scheduling mechanism, and computational strategy**
> **used in the ParkEase AI project, mapped to the exact feature where it is applied.**

---

## Table of Contents

1. [Nearby Parking Facility Search — Haversine Algorithm](#1-nearby-parking-facility-search--haversine-algorithm)
2. [Slot Availability — Temporal Overlap Detection Algorithm](#2-slot-availability--temporal-overlap-detection-algorithm)
3. [Slot Booking — Pessimistic Concurrency Control (Row-Level Locking)](#3-slot-booking--pessimistic-concurrency-control-row-level-locking)
4. [Dynamic Pricing — Ceiling-Based Time-Quantum Pricing Algorithm](#4-dynamic-pricing--ceiling-based-time-quantum-pricing-algorithm)
5. [Payment Verification — HMAC-SHA256 Digital Signature Algorithm](#5-payment-verification--hmac-sha256-digital-signature-algorithm)
6. [Authentication — Firebase RS256 + Custom HS256 JWT Token Algorithm](#6-authentication--firebase-rs256--custom-hs256-jwt-token-algorithm)
7. [Password Security — BCrypt Adaptive Hashing Algorithm](#7-password-security--bcrypt-adaptive-hashing-algorithm)
8. [Booking Lifecycle — Finite State Machine (FSM) Algorithm](#8-booking-lifecycle--finite-state-machine-fsm-algorithm)
9. [Payment TTL — Deadline-Based Resource Reservation Scheduling](#9-payment-ttl--deadline-based-resource-reservation-scheduling)
10. [Stale Booking Cleanup — Batch Sweep Scheduling Algorithm](#10-stale-booking-cleanup--batch-sweep-scheduling-algorithm)
11. [Real-Time Updates — Pub/Sub Channel Broadcasting (WebSocket)](#11-real-time-updates--pubsub-channel-broadcasting-websocket)
12. [Digital Twin Telemetry — Periodic Polling Push Algorithm](#12-digital-twin-telemetry--periodic-polling-push-algorithm)
13. [Digital Twin Auto-Sync — Lazy Materialization Algorithm](#13-digital-twin-auto-sync--lazy-materialization-algorithm)
14. [Slot Type Classification — Rule-Based Pattern Matching Algorithm](#14-slot-type-classification--rule-based-pattern-matching-algorithm)
15. [Multi-Tenant Data Isolation — Tenant-Scoped Query Filtering](#15-multi-tenant-data-isolation--tenant-scoped-query-filtering)
16. [Booking Categorization — Dynamic Status Classification Algorithm](#16-booking-categorization--dynamic-status-classification-algorithm)
17. [QR Code Generation — Reed-Solomon Error Correction Algorithm](#17-qr-code-generation--reed-solomon-error-correction-algorithm)
18. [Google Maps Integration — Places Autocomplete & Geocoding](#18-google-maps-integration--places-autocomplete--geocoding)
19. [Scheduling Algorithms Summary](#19-scheduling-algorithms-summary)
20. [Algorithm Complexity Analysis](#20-algorithm-complexity-analysis)
21. [Algorithm-to-Feature Mapping Table](#21-algorithm-to-feature-mapping-table)

---

## 1. Nearby Parking Facility Search — Haversine Algorithm

**Feature:** Finding nearby parking facilities based on user's current GPS location.

**File:** `facility_repository.py` → `get_nearby_facilities()`

### How It Works

The system uses a **two-phase spatial search** strategy:

#### Phase 1 — Bounding Box Pre-Filter (SQL Level)

Before computing exact distances, the system calculates a **rectangular bounding box** around the user's location to quickly eliminate facilities that are definitely too far away. This is done entirely in SQL for performance.

```
Latitude Difference  = radius_km / 111.0
Longitude Difference = radius_km / (111.0 × cos(radians(user_latitude)))
```

**Why 111.0?** One degree of latitude ≈ 111 km everywhere on Earth. One degree of longitude varies by the cosine of the latitude (narrower near the poles, wider near the equator).

The SQL query then filters:
```sql
WHERE latitude  BETWEEN (user_lat - lat_diff) AND (user_lat + lat_diff)
  AND longitude BETWEEN (user_lng - lng_diff) AND (user_lng + lng_diff)
```

This reduces the candidate set from potentially thousands of facilities to only those in the rectangular region — making the precise distance calculation feasible.

#### Phase 2 — Haversine Distance Formula (In-Memory)

For the facilities that pass the bounding box filter, the **Haversine formula** is applied to compute the exact great-circle distance on Earth's surface:

```
a = sin²(Δlat/2) + cos(lat₁) × cos(lat₂) × sin²(Δlng/2)
c = 2 × arcsin(√a)
distance = R × c     (where R = 6,371 km, Earth's mean radius)
```

**Why Haversine over Euclidean?** The Earth is a sphere. Euclidean (straight-line) distance would give incorrect results, especially over large distances. Haversine correctly accounts for the curvature of the Earth.

#### Phase 3 — Sorting

Facilities within the radius are **sorted by ascending distance** so the nearest facility appears first.

```python
nearby.sort(key=lambda x: getattr(x, 'distance_km', 0))
```

### Algorithm Type
- **Spatial Search Algorithm** (Bounding Box + Haversine)

### Time Complexity
- **Bounding Box Filter:** O(n) via SQL index scan
- **Haversine Computation:** O(m) where m = facilities in bounding box
- **Sorting:** O(m log m)
- **Total:** O(n + m log m), where m << n

---

## 2. Slot Availability — Temporal Overlap Detection Algorithm

**Feature:** Determining which parking slots are available for a given time window.

**File:** `slot_repository.py` → `get_available_slots()` and `booking_repository.py` → `check_overlap()`

### How It Works

The system uses an **Interval Overlap Detection Algorithm** to determine if any existing booking conflicts with the requested time window. Two intervals [S1, E1) and [S2, E2) overlap if and only if:

```
S1 < E2  AND  E1 > S2
```

This is implemented as a **correlated SQL subquery**:

```sql
SELECT EXISTS (
    SELECT 1 FROM bookings
    WHERE slot_id = :requested_slot
      AND status IN ('PENDING_PAYMENT', 'CONFIRMED', 'ACTIVE')
      AND start_time < :requested_end
      AND end_time > :requested_start
      AND deleted_at IS NULL
      -- Exclude expired PENDING_PAYMENT holds
      AND NOT (
          status = 'PENDING_PAYMENT'
          AND payment_expires_at IS NOT NULL
          AND payment_expires_at < NOW()
      )
)
```

### Key Design Decision

The system **does NOT store a static "booked/available" flag** on the slot. Instead, availability is **computed dynamically** via overlap queries. This eliminates stale state bugs — a slot is only "unavailable" if there's an active, non-expired booking that overlaps the requested time window.

### Algorithm Type
- **Interval Scheduling / Overlap Detection Algorithm**
- Related to the **Interval Scheduling Maximization Problem** in algorithm theory

### Time Complexity
- O(k) per slot, where k = number of active bookings on that slot
- Total for all slots: O(n × k) where n = number of slots in facility

---

## 3. Slot Booking — Pessimistic Concurrency Control (Row-Level Locking)

**Feature:** Preventing double-booking when two users try to book the same slot simultaneously.

**File:** `slot_repository.py` → `get_slot_for_update()` and `booking_service.py` → `create_booking()`

### How It Works

ParkEase AI uses **Pessimistic Locking** via PostgreSQL's `SELECT ... FOR UPDATE NOWAIT`:

```sql
SELECT * FROM parking_slots
WHERE id = :slot_id AND deleted_at IS NULL
FOR UPDATE NOWAIT
```

#### Algorithm Steps (Executed Atomically within a DB Transaction):

```
Step 1: Validate vehicle ownership → belongs to the requesting user
Step 2: LOCK the slot row → SELECT ... FOR UPDATE NOWAIT
         ├── If lock acquired → proceed to Step 3
         └── If lock held by another transaction → FAIL immediately (HTTP 409)
Step 3: Check slot physical status → must be AVAILABLE (not MAINTENANCE)
Step 4: Check temporal overlap → run Overlap Detection Algorithm (Section 2)
         ├── No overlap → proceed to Step 5
         └── Overlap exists → FAIL (HTTP 409)
Step 5: Calculate pricing → PricingService (Section 4)
Step 6: INSERT booking → status = PENDING_PAYMENT, TTL = 5 minutes
Step 7: COMMIT transaction → release lock
Step 8: Return BookingResponse to client
```

### Why NOWAIT?

Without `NOWAIT`, the second user's request would **block and wait** until the first transaction completes, creating a poor user experience. With `NOWAIT`, if another transaction holds the lock, PostgreSQL immediately raises an `OperationalError`, which the system catches and converts to an **HTTP 409 Conflict** response:

```
"This slot was just taken by another user. Please select a different slot."
```

### Concurrency Model
- **Pessimistic Concurrency Control (PCC)** — also known as **Two-Phase Locking (2PL)**
- This is the gold standard for preventing race conditions in financial/booking systems.
- **Scheduling Type:** **Strict Two-Phase Locking (S2PL)** — locks are held until transaction commit/rollback.

### Algorithm Type
- **Pessimistic Locking / Mutual Exclusion Algorithm**
- Database-enforced **Serializable Isolation** for booking operations

### Time Complexity
- O(1) for lock acquisition
- Total booking operation: O(k) where k = active bookings for overlap check

---

## 4. Dynamic Pricing — Ceiling-Based Time-Quantum Pricing Algorithm

**Feature:** Calculating the total booking cost based on duration, slot type, and facility rates.

**File:** `pricing_service.py` → `PricingService.calculate_amount()`

### How It Works

The PricingService uses a **Ceiling-Based Time-Quantum Algorithm** with a 30-minute minimum billing unit:

```
Input:
  - slot.price_per_hour (if set) OR facility.base_price_per_hour (fallback)
  - start_time, end_time

Algorithm:
  1. rate = slot.price_per_hour ?? facility.base_price_per_hour ?? Rs.30.00
  2. duration_seconds = (end_time - start_time).total_seconds()
  3. duration_hours = duration_seconds / 3600.0
  4. billable_hours = MAX( CEIL(duration_hours × 2) / 2,  0.5 )
  5. total = ROUND(rate × billable_hours, 2)

Output:
  - Total amount in Rs. (rounded to 2 decimal places)
```

### Example Calculations

| Duration    | duration_hours | ceil(h×2)/2 | Billable Hours | Rate (Rs./hr) | Total (Rs.) |
|------------|---------------|-------------|---------------|-------------|-----------|
| 15 min     | 0.25          | 0.5         | 0.5 (minimum) | 50          | Rs.25.00    |
| 30 min     | 0.50          | 0.5         | 0.5           | 50          | Rs.25.00    |
| 45 min     | 0.75          | 1.0         | 1.0           | 50          | Rs.50.00    |
| 1 hr       | 1.00          | 1.0         | 1.0           | 50          | Rs.50.00    |
| 1 hr 15 min| 1.25          | 1.5         | 1.5           | 50          | Rs.75.00    |
| 2 hr 10 min| 2.167         | 2.5         | 2.5           | 50          | Rs.125.00   |

### Rate Selection (Priority-Based Fallback)

```
1. Slot-specific rate    → slot.price_per_hour (if set by facility owner)
2. Facility base rate    → facility.base_price_per_hour (global default for the facility)
3. System default        → Rs.30.00 (hardcoded fallback)
```

This is a **Priority Queue / Fallback Chain** pattern — the most specific rate always wins.

### Algorithm Type
- **Quantized Pricing Algorithm** with ceiling rounding
- **Strategy Design Pattern** — designed for future extension (surge pricing, membership discounts, etc.)

### Time Complexity
- O(1) — constant time computation

---

## 5. Payment Verification — HMAC-SHA256 Digital Signature Algorithm

**Feature:** Verifying that a payment received from Razorpay is authentic and untampered.

**File:** `payment_service.py` → `verify_payment()`

### How It Works

After a user completes payment on the Razorpay checkout popup, Razorpay returns three values: `razorpay_order_id`, `razorpay_payment_id`, and `razorpay_signature`. The backend must verify that the signature is valid using **HMAC-SHA256**:

```
Algorithm:
  1. message = razorpay_order_id + "|" + razorpay_payment_id
  2. generated_signature = HMAC-SHA256(key=RAZORPAY_KEY_SECRET, message=message)
  3. IF generated_signature == razorpay_signature → Payment is AUTHENTIC
     ELSE → Payment is TAMPERED (reject)
```

### Cryptographic Details

```python
generated_signature = hmac.new(
    key   = bytes(RAZORPAY_KEY_SECRET, 'utf-8'),
    msg   = bytes(f"{razorpay_order_id}|{razorpay_payment_id}", 'utf-8'),
    digestmod = hashlib.sha256
).hexdigest()
```

### Why HMAC-SHA256?

- **HMAC** (Hash-based Message Authentication Code) ensures both **integrity** (data hasn't been changed) and **authenticity** (only someone with the secret key could have generated it).
- **SHA-256** produces a 256-bit hash — computationally infeasible to forge.
- This prevents **man-in-the-middle attacks** where an attacker could fake a payment confirmation.

### Idempotency Check

Before processing, the system checks if the payment has already been marked as `SUCCESS`:

```python
if payment.transaction_status == "SUCCESS":
    return {"status": "success", "booking_id": payment.booking_id}  # Already processed
```

This prevents **duplicate payment processing** if the verify endpoint is called multiple times.

### Algorithm Type
- **Cryptographic Hash-Based Message Authentication Code (HMAC)**
- **Digital Signature Verification Algorithm**

### Time Complexity
- O(n) where n = length of the message string (effectively O(1) for fixed-length IDs)

---

## 6. Authentication — Firebase RS256 + Custom HS256 JWT Token Algorithm

**Feature:** User authentication and authorization across all three portals.

**Files:** `firebase.py`, `security.py`, `auth_service.py`

### How It Works — Two-Stage Token Exchange Algorithm

```
Stage 1: Firebase Authentication (Client-Side)
  ┌─────────────────────────────────────────────────────────────┐
  │ User logs in via Firebase (Google OAuth / Email-Password)   │
  │                         ↓                                   │
  │ Firebase returns a Firebase ID Token (JWT, RS256-signed)    │
  │                         ↓                                   │
  │ Frontend sends this token to backend: POST /api/v1/auth     │
  └─────────────────────────────────────────────────────────────┘

Stage 2: Backend Token Verification + Custom JWT Issuance
  ┌─────────────────────────────────────────────────────────────┐
  │ Backend receives Firebase ID Token                          │
  │                         ↓                                   │
  │ Verify via Firebase Admin SDK OR JWKS public key endpoint:  │
  │   URL: googleapis.com/service_accounts/v1/jwk/securetoken   │
  │   Algorithm: RS256 (RSA + SHA-256)                          │
  │   Audience: FIREBASE_PROJECT_ID                             │
  │   Issuer: securetoken.google.com/{PROJECT_ID}               │
  │                         ↓                                   │
  │ Extract user claims (uid, email, name)                      │
  │                         ↓                                   │
  │ Upsert user in PostgreSQL (create if first login)           │
  │                         ↓                                   │
  │ Issue custom ParkEase JWT (HS256):                          │
  │   Payload: { sub: user_id, email, role, tenant_id }         │
  │   Expiry: 30 days (ACCESS_TOKEN_EXPIRE_MINUTES = 43,200)    │
  │   Signed with: SECRET_KEY using HS256 algorithm             │
  │                         ↓                                   │
  │ Return: { access_token, token_type: "bearer", user: {...} } │
  └─────────────────────────────────────────────────────────────┘
```

### JWT Algorithms Used

| Stage | Algorithm | Key Type | Purpose |
|-------|-----------|----------|---------|
| Firebase Token Verification | **RS256** (RSA + SHA-256) | Asymmetric (Public/Private key pair) | Verifying Google-issued identity tokens |
| Custom ParkEase Token | **HS256** (HMAC + SHA-256) | Symmetric (Shared secret key) | Issuing internal API authorization tokens |

### Why Two Tokens?

- **Firebase Token** → handles the complexity of OAuth flows (Google login, email verification, etc.)
- **Custom JWT** → includes ParkEase-specific claims (`role`, `tenant_id`) needed for RBAC authorization

### Algorithm Type
- **Asymmetric Key Verification (RS256)** for Firebase
- **Symmetric Key Signing (HS256)** for internal JWT
- **Token Exchange Protocol** (similar to OAuth 2.0 token exchange)

### Time Complexity
- RS256 verification: O(1) with cached JWKS keys
- HS256 signing: O(n) where n = payload size

---

## 7. Password Security — BCrypt Adaptive Hashing Algorithm

**Feature:** Secure storage of admin passwords in the database.

**Technology:** Passlib + BCrypt

### How It Works

```
Algorithm:
  1. Generate a random 128-bit salt
  2. Apply the Blowfish cipher-based key derivation:
     hash = BCrypt(password, salt, cost_factor=12)
  3. Store the hash (includes salt and cost factor)

Verification:
  1. Extract salt and cost from stored hash
  2. Recompute: BCrypt(input_password, extracted_salt, cost)
  3. Compare with stored hash in constant time
```

### Why BCrypt?

- **Adaptive:** The cost factor can be increased as hardware gets faster (currently 2^12 = 4,096 iterations).
- **Salt-based:** Each password gets a unique salt, preventing rainbow table attacks.
- **Intentionally slow:** Takes ~250ms per hash, making brute-force attacks impractical.

### Algorithm Type
- **Adaptive Password Hashing Algorithm**
- Based on the **Blowfish Block Cipher** key schedule

### Time Complexity
- O(2^cost) — intentionally slow for security (cost = 12 by default)

---

## 8. Booking Lifecycle — Finite State Machine (FSM) Algorithm

**Feature:** Managing the complete lifecycle of a parking booking from creation to completion.

**File:** `enums.py` → `BookingStatus` and `booking_service.py`

### State Transition Diagram

```
                 ┌──────────────────┐
     create()    │ PENDING_PAYMENT  │──── TTL expired ───→ CANCELLED
     ──────────→ │   (5-min TTL)    │
                 └───────┬──────────┘
                         │ pay()
                         ▼
                 ┌──────────────────┐
                 │    CONFIRMED     │──── cancel() ─────→ CANCELLED
                 └───────┬──────────┘
                         │ check_in() [future]
                         ▼
                 ┌──────────────────┐
                 │     ACTIVE       │──── cancel() ─────→ CANCELLED
                 └───────┬──────────┘
                         │ end_time elapsed
                         ▼
                 ┌──────────────────┐
                 │    COMPLETED     │  (terminal state)
                 └──────────────────┘
```

### Valid State Transitions

| From              | To              | Trigger                           |
|-------------------|-----------------|-----------------------------------|
| PENDING_PAYMENT   | CONFIRMED       | Payment verified successfully     |
| PENDING_PAYMENT   | CANCELLED       | Payment TTL expired (5 min)       |
| CONFIRMED         | ACTIVE          | Check-in (future IoT extension)   |
| CONFIRMED         | COMPLETED       | end_time elapsed (auto-complete)  |
| CONFIRMED         | CANCELLED       | User-initiated cancellation       |
| ACTIVE            | COMPLETED       | end_time elapsed (auto-complete)  |
| ACTIVE            | CANCELLED       | User-initiated cancellation       |

### Guard Conditions (Enforced by Code)

- Cannot confirm a booking that is not `PENDING_PAYMENT`
- Cannot cancel a `COMPLETED` or already `CANCELLED` booking
- Cannot confirm if `payment_expires_at < NOW()` → auto-cancels instead

### Algorithm Type
- **Deterministic Finite Automaton (DFA)**
- **State Machine Pattern** (GoF behavioral design pattern)

---

## 9. Payment TTL — Deadline-Based Resource Reservation Scheduling

**Feature:** Automatically releasing held slots if payment is not completed within 5 minutes.

**File:** `booking_service.py` → `create_booking()` and `config.py`

### How It Works

When a booking is created, a **deadline** is stamped:

```python
booking.payment_expires_at = NOW() + timedelta(minutes=BOOKING_PAYMENT_TTL_MINUTES)
# Default: 5 minutes
```

#### Enforcement Points (3 locations):

1. **On Payment Attempt** — The `confirm_after_payment()` method checks:
   ```python
   if booking.payment_expires_at < now:
       booking.status = "CANCELLED"
       raise HTTPException(410, "Payment window expired")
   ```

2. **In Overlap Queries** — Expired `PENDING_PAYMENT` bookings are excluded from overlap detection:
   ```sql
   NOT (status = 'PENDING_PAYMENT' AND payment_expires_at < NOW())
   ```
   This means the slot becomes bookable again even before the stale record is cleaned up.

3. **Server Startup Cleanup** — Batch cancellation of all expired holds (Section 10).

### Why 5 Minutes?

- Long enough for users to complete Razorpay payment
- Short enough to prevent slot starvation (other users waiting too long)
- Industry standard for ticketing systems (BookMyShow, IRCTC use similar TTLs)

### Scheduling Type
- **Deadline Scheduling Algorithm**
- **Resource Reservation with Timeout** (common in OS process scheduling)

---

## 10. Stale Booking Cleanup — Batch Sweep Scheduling Algorithm

**Feature:** Automatically cleaning up expired bookings on server startup.

**File:** `booking_repository.py` → `cleanup_stale()` and `main.py` → `lifespan()`

### How It Works

On server startup (inside the `lifespan` event), a **batch sweep** runs:

```
Sweep 1: Expire stale PENDING_PAYMENT holds
  UPDATE bookings
  SET status = 'CANCELLED', cancellation_reason = 'Payment TTL expired'
  WHERE status = 'PENDING_PAYMENT'
    AND payment_expires_at < NOW()
    AND deleted_at IS NULL

Sweep 2: Auto-complete past-endtime bookings
  UPDATE bookings
  SET status = 'COMPLETED'
  WHERE status IN ('CONFIRMED', 'ACTIVE')
    AND end_time < NOW()
    AND deleted_at IS NULL
```

### Scheduling Strategy

```
Trigger: Server startup (lifespan event)
Frequency: Once per server restart
Future Enhancement: APScheduler cron job every BOOKING_CLEANUP_INTERVAL_HOURS (default: 4 hours)
```

### Why Batch Sweep?

- **Not real-time** — Exact-second expiry is not necessary because overlap queries already exclude expired holds dynamically.
- **Efficient** — Single bulk `UPDATE` query instead of per-row processing.
- **Idempotent** — Safe to run multiple times; already-cancelled bookings are not affected.

### Algorithm Type
- **Batch Processing / Sweep Algorithm**
- Similar to **Garbage Collection** (mark-and-sweep) in memory management
- **Non-Preemptive Scheduling** — runs at defined intervals, not continuously

### Time Complexity
- O(n) single-pass SQL UPDATE (database handles indexing)

---

## 11. Real-Time Updates — Pub/Sub Channel Broadcasting (WebSocket)

**Feature:** Broadcasting real-time slot availability updates to all connected users.

**File:** `websocket_manager.py` → `ConnectionManager`

### How It Works

The system implements a **Publish-Subscribe (Pub/Sub) pattern** using WebSocket channels:

```
Architecture:
  ┌─────────────────────────────────────────┐
  │         ConnectionManager               │
  │                                         │
  │  active_connections: List[WebSocket]     │  ← Global connection list
  │  facility_channels:                     │
  │    {                                    │
  │      "facility_A": [ws1, ws2, ws3],     │  ← Channel-based groups
  │      "facility_B": [ws4, ws5],          │
  │      "global":     [ws6, ws7],          │
  │    }                                    │
  └─────────────────────────────────────────┘

Broadcast Algorithm:
  1. Event occurs (booking created, slot updated, twin saved)
  2. System calls: manager.broadcast_to_facility(facility_id, message)
  3. For each WebSocket in facility_channels[facility_id]:
     a. Send JSON message to client
     b. If send fails → log error (connection may have dropped)
```

### Channel Subscription Algorithm

```
connect(websocket, facility_id):
  1. Accept WebSocket handshake
  2. Add to active_connections list
  3. Create facility channel if not exists
  4. Add websocket to facility_channels[facility_id]

disconnect(websocket, facility_id):
  1. Remove from active_connections
  2. Remove from facility_channels[facility_id]
```

### Algorithm Type
- **Publish-Subscribe (Pub/Sub) Pattern**
- **Observer Design Pattern** (GoF behavioral pattern)
- **Fan-Out Broadcasting** — one message sent to all subscribers

### Time Complexity
- Broadcast: O(k) where k = number of subscribers in a channel

---

## 12. Digital Twin Telemetry — Periodic Polling Push Algorithm

**Feature:** Streaming live IoT sensor data (simulated) for the Digital Twin viewer.

**File:** `ws.py` → `push_twin_updates()` and `digital_twin_service.py`

### How It Works

When a user subscribes to a slot's Digital Twin, the server starts a **background async task** that pushes telemetry data at a fixed interval:

```
Subscription Algorithm:
  1. Client sends: { type: "SUBSCRIBE_DIGITAL_TWIN", slot_id, booking_id }
  2. Server validates subscription
  3. Cancel any existing twin subscription for this client
  4. Start background asyncio task:
     LOOP:
       a. Generate telemetry data (SimulatorProvider)
       b. Send JSON to client via WebSocket
       c. Sleep TWIN_WS_PUSH_INTERVAL_SECONDS (default: 5 seconds)
     UNTIL: client unsubscribes or disconnects

Telemetry Data Generated:
  - sensor_status: "ONLINE" (75%) or "OFFLINE" (25%)     ← Weighted random
  - occupancy_detected: true/false                        ← Uniform random
  - battery_level: 85-100%                                ← Uniform random
  - temperature: 22.0-35.0°C                              ← Uniform random float
  - last_updated: ISO 8601 UTC timestamp
```

### Architecture: Strategy Pattern for Providers

```
TelemetryProvider (Abstract Interface)
  ├── SimulatorProvider  ← Current (generates random but realistic data)
  ├── MqttProvider       ← Future (reads from MQTT broker / IoT devices)
  └── Esp32Provider      ← Future (direct ESP32 HTTP polling)
```

### Scheduling Type
- **Fixed-Rate Periodic Scheduling** — sends every N seconds regardless of processing time
- Implemented via `asyncio.sleep()` — cooperative non-blocking scheduling
- **Preemptive via CancelledError** — can be cancelled at any time

---

## 13. Digital Twin Auto-Sync — Lazy Materialization Algorithm

**Feature:** Automatically extracting and syncing parking slots from the Digital Twin canvas to the database.

**File:** `slots.py` → `_auto_sync_twin_slots()`

### How It Works

When a customer queries for available slots and **none exist in the database**, the system automatically extracts them from the facility's `draft_digital_twin_json`:

```
Algorithm:
  1. Customer requests: GET /api/v1/slots/available?facility_id=X
  2. Query database for slots → 0 results
  3. Trigger auto-sync:
     a. Load facility.draft_digital_twin_json
     b. Parse project → floors[] → objects[]
     c. For each floor:
        i.   Create/Update Floor record in DB
        ii.  Filter objects where layer = "Parking Slots"
        iii. Delete existing slots for the floor (idempotent)
        iv.  Create ParkingSlot records with position (x, y, w, h)
     d. Update facility.capacity = total slot count
  4. Re-query database → return synced slots
```

### Why Lazy?

- The Digital Twin Builder saves canvas data as JSON — it doesn't create individual slot records.
- Creating DB records lazily (on first query) avoids the complexity of syncing on every canvas edit.
- This is a form of **Lazy Evaluation** / **Materialized View on Demand**.

### Algorithm Type
- **Lazy Materialization / On-Demand Synchronization**
- Similar to **Copy-on-Write (COW)** in OS memory management

---

## 14. Slot Type Classification — Rule-Based Pattern Matching Algorithm

**Feature:** Automatically classifying parking slots by type based on their Digital Twin object properties.

**File:** `facilities.py` → `save_digital_twin()`

### How It Works

```python
slot_type = "STANDARD"                                    # Default
if "ev" in slot_data.get("type", ""):       slot_type = "EV"
elif "disabled" in slot_data.get("type", ""):  slot_type = "ACCESSIBLE"
elif "vip" in slot_data.get("type", ""):    slot_type = "VIP"
elif "bike" in slot_data.get("type", ""):   slot_type = "MOTORCYCLE"
```

### Classification Rules

| Object Type Property Contains | Classified As   |
|-------------------------------|-----------------|
| `"ev"`                        | EV              |
| `"disabled"`                  | ACCESSIBLE      |
| `"vip"`                       | VIP             |
| `"bike"`                      | MOTORCYCLE      |
| (anything else)               | STANDARD        |

### Algorithm Type
- **Rule-Based Classification / Pattern Matching**
- **Priority-Ordered If-Else Chain** (first match wins)

### Time Complexity
- O(1) per slot — constant number of string comparisons

---

## 15. Multi-Tenant Data Isolation — Tenant-Scoped Query Filtering

**Feature:** Ensuring that Client-Admin A cannot access Client-Admin B's data.

### How It Works

Every database query that involves tenant-specific data includes a `tenant_id` filter:

```
Algorithm:
  1. Extract tenant_id from the JWT token claims
  2. Inject tenant_id into every SQL query:
     SELECT * FROM facilities WHERE tenant_id = :current_tenant_id
     SELECT * FROM bookings JOIN facilities ON ... WHERE facilities.tenant_id = :current_tenant_id
  3. Validate ownership at the API level before CRUD operations
```

### Security Layers

| Layer       | Mechanism                                         |
|-------------|---------------------------------------------------|
| Frontend    | `RoleProtectedRoute` component blocks unauthorized portal access |
| API         | JWT dependency injection validates role + tenant claims |
| Database    | `tenant_id` foreign keys filter all queries       |

### Algorithm Type
- **Row-Level Security (RLS) via Application-Level Filtering**
- **Access Control Matrix** pattern

---

## 16. Booking Categorization — Dynamic Status Classification Algorithm

**Feature:** Categorizing user bookings into Active, Past, and Cancelled tabs.

**File:** `booking_service.py` → `get_my_bookings()`

### How It Works

```python
is_active = (
    booking.status IN ['PENDING_PAYMENT', 'CONFIRMED', 'ACTIVE']
    AND booking.end_time > NOW()
    AND NOT (
        status == 'PENDING_PAYMENT'
        AND payment_expires_at IS NOT NULL
        AND payment_expires_at < NOW()
    )
)
```

### Classification Logic

```
For each booking:
  IF status == CANCELLED          → Cancelled list
  ELIF is_active == True          → Active list
  ELSE                            → Past list
```

### Algorithm Type
- **Multi-Criteria Classification Algorithm**
- **Real-Time Status Computation** (not stored, computed on read)

### Time Complexity
- O(n) where n = total bookings for the user

---

## 17. QR Code Generation — Reed-Solomon Error Correction Algorithm

**Feature:** Generating QR-coded digital parking tickets after payment confirmation.

**Technology:** `qrcode.react` (frontend) using the QR Code ISO/IEC 18004 standard

### How It Works

```
1. On payment confirmation, backend generates a unique token:
   qr_code_token = "QR_" + uuid4().hex
   Example: "QR_a1b2c3d4e5f67890abcdef1234567890"

2. Frontend encodes this token into a QR code using qrcode.react:
   <QRCode value={booking.qr_code_token} />

3. The QR code uses Reed-Solomon error correction:
   - Can recover data even if up to 30% of the code is damaged
   - Uses Galois Field GF(2^8) arithmetic
   - Polynomial division for error detection and correction
```

### Algorithm Type
- **Reed-Solomon Error Correction Code** (used internally by QR standard)
- **UUID v4 Random Generation** for unique token creation

---

## 18. Google Maps Integration — Places Autocomplete & Geocoding

**Feature:** Location-based search for parking facilities.

**Technology:** `@react-google-maps/api` + `use-places-autocomplete`

### How It Works

```
Search Algorithm Flow:
  1. User types partial address → "Phoenix Ma..."
  2. Debounce timer (300ms) triggers API call
  3. Google Places Autocomplete API returns suggestions:
     - "Phoenix Mall, Pune"
     - "Phoenix Marketcity, Mumbai"
  4. User selects a suggestion
  5. Geocoding converts address → (latitude, longitude)
  6. Frontend calls: GET /api/v1/facilities/nearby?lat=X&lng=Y&radius=5
  7. Backend runs Haversine Algorithm (Section 1)
  8. Returns sorted list of nearby facilities
```

### Algorithms Used by Google Maps (External)

| Algorithm | Purpose |
|-----------|---------|
| **Trie / Prefix Tree** | Autocomplete text matching |
| **Geocoding** | Address → Coordinates conversion |
| **Reverse Geocoding** | Coordinates → Address conversion |
| **Map Tiling** | Rendering map tiles at different zoom levels |

---

## 19. Scheduling Algorithms Summary

This section consolidates all scheduling strategies used in ParkEase AI.

### Scheduling Algorithms in the Project

| # | Algorithm | Where Used | Type | Trigger |
|---|-----------|------------|------|---------|
| 1 | **Deadline Scheduling** | Payment TTL (5-min window) | Non-Preemptive | On booking creation |
| 2 | **Batch Sweep Scheduling** | Stale booking cleanup | Non-Preemptive, Periodic | Server startup |
| 3 | **Fixed-Rate Periodic Scheduling** | Digital Twin telemetry push | Preemptive (cancellable) | User subscription |
| 4 | **Event-Driven Scheduling** | WebSocket broadcasts | Reactive | On booking/slot events |
| 5 | **FIFO (First-In-First-Out)** | WebSocket message processing | Non-Preemptive | On message arrival |
| 6 | **Strict Two-Phase Locking (S2PL)** | Concurrent booking prevention | Pessimistic | On slot lock request |
| 7 | **Lazy Evaluation Scheduling** | Digital Twin auto-sync | On-Demand | First slot query |

### Detailed Scheduling Breakdown

#### 1. Deadline Scheduling (Payment TTL)
```
Type: Non-Preemptive, Deadline-Based
Deadline: NOW() + 5 minutes
Action on Miss: Cancel booking, release slot
Enforcement: At payment verify time + overlap queries + batch cleanup
Used in: BookingService.create_booking(), confirm_after_payment()
```

#### 2. Batch Sweep Scheduling (Startup Cleanup)
```
Type: Non-Preemptive, Event-Triggered Batch
Trigger: Server lifespan startup event
Frequency: Once per restart (can be extended to periodic via APScheduler)
Operations: 
  - Sweep 1: PENDING_PAYMENT with expired TTL → CANCELLED
  - Sweep 2: CONFIRMED/ACTIVE with elapsed end_time → COMPLETED
Used in: main.py lifespan(), BookingRepository.cleanup_stale()
```

#### 3. Fixed-Rate Periodic Scheduling (Telemetry)
```
Type: Preemptive (cancellable via asyncio.CancelledError)
Interval: TWIN_WS_PUSH_INTERVAL_SECONDS (default: 5 seconds)
Mechanism: asyncio.create_task() + asyncio.sleep()
Cancellation: On unsubscribe or WebSocket disconnect
Used in: ws.py push_twin_updates()
```

#### 4. Event-Driven Scheduling (WebSocket Broadcasts)
```
Type: Reactive, Non-Blocking
Events: FACILITY_UPDATED, DIGITAL_TWIN_SAVED, DIGITAL_TWIN_PUBLISHED
Mechanism: Pub/Sub fan-out to all subscribers in a channel
Used in: websocket_manager.py broadcast_to_facility()
```

#### 5. ASGI Event Loop Scheduling (Uvicorn)
```
Type: Cooperative Multitasking (asyncio)
Scheduler: Python asyncio event loop
Concurrency Model: Single-threaded, non-blocking I/O
All API requests are scheduled cooperatively on the event loop.
Used in: Entire FastAPI application
```

---

## 20. Algorithm Complexity Analysis

| Algorithm | Time Complexity | Space Complexity | Notes |
|-----------|----------------|-----------------|-------|
| Haversine Distance | O(1) per computation | O(1) | Pure mathematical |
| Bounding Box Filter | O(n) with index → O(log n) | O(m) | m = results in box |
| Nearby Sort | O(m log m) | O(m) | m = nearby facilities |
| Overlap Detection | O(k) per slot | O(1) | k = active bookings on slot |
| Row-Level Locking | O(1) | O(1) | Database-level lock |
| Pricing Calculation | O(1) | O(1) | Constant time math |
| HMAC-SHA256 | O(n) | O(1) | n = message length |
| JWT Encode/Decode | O(n) | O(n) | n = payload size |
| BCrypt Hash | O(2^cost) | O(1) | cost = 12 by default |
| Booking Categorization | O(n) | O(n) | n = user's bookings |
| WebSocket Broadcast | O(k) | O(k) | k = channel subscribers |
| Digital Twin Auto-Sync | O(f × s) | O(f × s) | f = floors, s = slots/floor |
| Batch Cleanup | O(n) | O(1) | n = stale bookings |

---

## 21. Algorithm-to-Feature Mapping Table

| Feature | Algorithm(s) Used | Source File(s) |
|---------|------------------|----------------|
| **Find Nearby Parking** | Bounding Box Pre-Filter + Haversine Formula + Distance Sorting | `facility_repository.py` |
| **Slot Availability Check** | Temporal Interval Overlap Detection (SQL subquery) | `slot_repository.py`, `booking_repository.py` |
| **Book a Slot** | Pessimistic Locking (SELECT FOR UPDATE NOWAIT) + Overlap Detection + FSM State Transition | `booking_service.py`, `slot_repository.py` |
| **Calculate Price** | Ceiling-Based Time-Quantum Pricing + Priority Fallback Chain | `pricing_service.py` |
| **Process Payment** | Razorpay Order Creation + HMAC-SHA256 Signature Verification + Idempotency Check | `payment_service.py` |
| **Verify Payment** | HMAC-SHA256 Digital Signature Algorithm | `payment_service.py` |
| **User Login/Auth** | Firebase RS256 Token Verification + HS256 Custom JWT Issuance | `firebase.py`, `security.py`, `auth_service.py` |
| **Password Storage** | BCrypt Adaptive Hashing (Blowfish-based) | Passlib library |
| **Booking Lifecycle** | Finite State Machine (5 states, 7 transitions) | `enums.py`, `booking_service.py` |
| **Payment Timeout** | Deadline-Based Resource Reservation Scheduling (5-min TTL) | `booking_service.py`, `config.py` |
| **Stale Cleanup** | Batch Sweep Algorithm (mark-and-update) | `booking_repository.py`, `main.py` |
| **Real-Time Updates** | Pub/Sub Channel Broadcasting (WebSocket) | `websocket_manager.py` |
| **Digital Twin Live Data** | Fixed-Rate Periodic Push + Strategy Pattern (SimulatorProvider) | `ws.py`, `digital_twin_service.py` |
| **Auto-Sync Slots** | Lazy Materialization / On-Demand Sync | `slots.py` |
| **Classify Slot Type** | Rule-Based Pattern Matching (If-Else Chain) | `facilities.py` |
| **Multi-Tenant Isolation** | Tenant-Scoped Query Filtering (Row-Level Security) | All repositories |
| **Booking Categorization** | Multi-Criteria Dynamic Classification | `booking_service.py` |
| **QR Code Ticket** | UUID v4 Token Generation + Reed-Solomon Error Correction (QR standard) | `booking_service.py`, `qrcode.react` |
| **Location Search** | Google Places Autocomplete (Trie) + Geocoding | Frontend (Google Maps API) |
| **Request Scheduling** | ASGI Event Loop (asyncio cooperative multitasking) | Uvicorn + FastAPI |

---

## 22. Short Algorithm Summary for Presentation

This condensed table highlights the most critical algorithms used in ParkEase AI, formatted specifically for use in pitch decks or presentation slides.

| Core Feature | Algorithm / Mechanism Used | Primary Purpose |
|--------------|---------------------------|-----------------|
| **Nearby Search** | **Haversine Algorithm** + Bounding Box | Find nearest parking facilities using precise GPS distances |
| **Slot Booking** | **Pessimistic Locking** + Interval Overlap | Ensure ACID compliance and prevent double-booking |
| **Dynamic Pricing**| **Ceiling-Based Time-Quantum** Algorithm | Automatically calculate quantized billing durations |
| **Security & Auth**| **HMAC-SHA256** & **RS256/HS256 JWT** | Verify Razorpay payments and authenticate user sessions |
| **Booking State** | **Finite State Machine (FSM)** | Deterministically manage the lifecycle of a booking |
| **Auto-Cleanup** | **Batch Sweep Scheduling** | Automatically free up unpaid or expired slot reservations |
| **Live Data (IoT)**| **Pub/Sub WebSocket** + Periodic Polling | Stream real-time Digital Twin telemetry to clients |

---

> **Document generated from actual ParkEase AI source code.**
> **Every algorithm reference points to the real implementation file.**
