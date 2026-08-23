# ParkEase AI — System Architecture (Mermaid Diagrams)

Based on the complete project documentation, here are the architecture diagrams you can render at https://mermaid.live

---

## DIAGRAM 1: High-Level System Architecture (For PPT Overview Slide)

```mermaid
flowchart TB
    %% === USER LAYER ===
    U["👤 Customer<br>(Driver)"] --> F
    C["🅿️ Client-Admin<br>(Facility Owner)"] --> F
    A["⚙️ Super Admin<br>(Platform)"] --> F

    %% === FRONTEND ===
    F["React.js + Vite + TypeScript<br>Tailwind CSS • Radix UI • Framer Motion"]

    %% === FRONTEND TO BACKEND ===
    F <--"REST API + WebSockets"--> B["FastAPI (Python)<br>Uvicorn ASGI Server"]

    %% === BACKEND TO CORE LOGIC ===
    B --> L["ParkEase Core Logic"]

    %% === CORE LOGIC MODULES ===
    L --> BK["BookingService<br>Row-Level Locking<br>PENDING → CONFIRMED → COMPLETED"]
    L --> DT["DigitalTwinService<br>Canvas Layout Sync"]
    L --> PR["PricingService<br>Rate × ceil(hrs) Algorithm"]
    L --> PM["PaymentService<br>Razorpay Order + HMAC Verify"]
    L --> AS["AuthService<br>Firebase Token → Custom JWT"]
    L --> WS["WebSocketManager<br>Real-time Slot Updates"]

    %% === SERVICES TO DATABASE ===
    BK --> DB[("PostgreSQL<br>Users • Tenants • Facilities<br>Floors • Slots • Bookings<br>Vehicles • Payments")]
    DT --> DB
    PR --> DB
    PM --> DB
    AS --> DB

    %% === EXTERNAL SERVICES ===
    F <--> GM["🗺️ Google Maps API<br>Places • Directions"]
    PM <--> RP["💳 Razorpay API<br>UPI • Cards • Netbanking"]
    AS <--> FB["🔥 Firebase Auth<br>Google Login • Email/Password"]
    F -.-> RP

    %% === IoT / HARDWARE LAYER ===
    IOT["📡 IoT / Hardware Layer<br>ESP32 • Cameras • Barrier Gates"]
    IOT -.-> B

    %% === STYLING ===
    classDef portal fill:#ffffff,stroke:#1f3b63,stroke-width:2px,color:#111
    classDef frontend fill:#eef4fb,stroke:#4472a8,stroke-width:2px,color:#111
    classDef backend fill:#dbeafe,stroke:#2563eb,stroke-width:2px,color:#111
    classDef logic fill:#eef7ed,stroke:#6aa84f,stroke-width:2px,color:#111
    classDef service fill:#e8f5e9,stroke:#388e3c,stroke-width:1.5px,color:#111
    classDef data fill:#fff6e5,stroke:#d99200,stroke-width:2px,color:#111
    classDef ext fill:#f4f4f4,stroke:#777,stroke-width:1.5px,color:#111
    classDef iot fill:#f0f0f0,stroke:#555,stroke-width:1.5px,color:#111

    class U,C,A portal
    class F frontend
    class B backend
    class L logic
    class BK,DT,PR,PM,AS,WS service
    class DB data
    class GM,RP,FB ext
    class IOT iot
```

---

## DIAGRAM 2: Detailed 8-Layer Architecture (For Technical Depth Slide)

```mermaid
flowchart TB
    %% === LAYER 1: CLIENT LAYER ===
    subgraph L1 ["1. Client Layer"]
        direction LR
        U1["👤 Customer Portal<br>/customer/*"]
        U2["🅿️ Client-Admin Portal<br>/admin/*"]
        U3["⚙️ Super Admin Portal<br>/super-admin/*"]
    end

    %% === LAYER 2: PRESENTATION LAYER ===
    subgraph L2 ["2. Presentation Layer — React.js + Vite"]
        direction LR
        P1["Tailwind CSS<br>Responsive UI"]
        P2["HTML5 Canvas<br>Digital Twin Builder"]
        P3["Recharts<br>Analytics Dashboards"]
        P4["Framer Motion<br>Animations"]
        P5["Radix UI<br>Accessible Components"]
        P6["Zustand<br>State Management"]
    end

    %% === LAYER 3: API LAYER ===
    subgraph L3 ["3. API Layer — FastAPI (Python)"]
        direction LR
        A1["/api/v1/auth"]
        A2["/api/v1/facilities"]
        A3["/api/v1/bookings"]
        A4["/api/v1/slots"]
        A5["/api/v1/payments"]
        A6["/api/v1/vehicles"]
        A7["/api/v1/tenants"]
        A8["/api/v1/users"]
        A9["/ws WebSocket"]
    end

    %% === LAYER 4: BUSINESS LOGIC LAYER ===
    subgraph L4 ["4. Business Logic Layer — Services"]
        direction LR
        S1["AuthService<br>Firebase → JWT"]
        S2["BookingService<br>Lifecycle + Locking"]
        S3["PricingService<br>Dynamic Pricing"]
        S4["PaymentService<br>Razorpay Integration"]
        S5["DigitalTwinService<br>Layout Sync"]
        S6["WebSocketManager<br>Real-time Push"]
    end

    %% === LAYER 5: DATA LAYER ===
    subgraph L5 ["5. Data Layer"]
        direction LR
        DB[("PostgreSQL<br>7 Tables")]
        RD["Redis<br>Cache (Optional)"]
    end

    %% === LAYER 6: SECURITY LAYER ===
    subgraph L6 ["6. Security Layer"]
        direction LR
        SEC1["Firebase Auth"]
        SEC2["Custom JWT (HS256)"]
        SEC3["BCrypt Passwords"]
        SEC4["RBAC Enforcement"]
        SEC5["HMAC-SHA256<br>Payment Verification"]
        SEC6["CORS Middleware"]
    end

    %% === LAYER 7: EXTERNAL INTEGRATIONS ===
    subgraph L7 ["7. External Services"]
        direction LR
        E1["🗺️ Google Maps API"]
        E2["💳 Razorpay API"]
        E3["🔥 Firebase Admin SDK"]
    end

    %% === LAYER 8: IOT / HARDWARE LAYER ===
    subgraph L8 ["8. IoT / Hardware Layer"]
        direction LR
        I1["📷 Cameras"]
        I2["📡 Sensors"]
        I3["🚧 Barrier Gates"]
        I4["🎛️ ESP32 Controllers"]
    end

    %% === CONNECTIONS ===
    L1 --> L2
    L2 --> L3
    L3 --> L4
    L4 --> L5
    L3 -.-> L6
    L5 -.-> L6
    L4 <--> L7
    L2 <--> E1
    L8 -.-> L3

    %% === STYLING ===
    classDef clientStyle fill:#ffffff,stroke:#1f3b63,stroke-width:2px,color:#111
    classDef presentStyle fill:#eef4fb,stroke:#4472a8,stroke-width:2px,color:#111
    classDef apiStyle fill:#dbeafe,stroke:#2563eb,stroke-width:2px,color:#111
    classDef logicStyle fill:#eef7ed,stroke:#6aa84f,stroke-width:2px,color:#111
    classDef dataStyle fill:#fff6e5,stroke:#d99200,stroke-width:2px,color:#111
    classDef secStyle fill:#fde8e8,stroke:#c0392b,stroke-width:2px,color:#111
    classDef extStyle fill:#f4f4f4,stroke:#777,stroke-width:1.5px,color:#111
    classDef iotStyle fill:#f0f0f0,stroke:#555,stroke-width:1.5px,color:#111

    class U1,U2,U3 clientStyle
    class P1,P2,P3,P4,P5,P6 presentStyle
    class A1,A2,A3,A4,A5,A6,A7,A8,A9 apiStyle
    class S1,S2,S3,S4,S5,S6 logicStyle
    class DB,RD dataStyle
    class SEC1,SEC2,SEC3,SEC4,SEC5,SEC6 secStyle
    class E1,E2,E3 extStyle
    class I1,I2,I3,I4 iotStyle
```

---

## DIAGRAM 3: Booking Flow (Sequence Diagram)

```mermaid
sequenceDiagram
    participant D as 👤 Driver
    participant FE as React Frontend
    participant API as FastAPI Backend
    participant DB as PostgreSQL
    participant RP as Razorpay

    D->>FE: Select slot + time on Digital Twin
    FE->>API: POST /api/v1/bookings (slot_id, start, end)
    API->>DB: SELECT FOR UPDATE NOWAIT (lock slot row)
    DB-->>API: Slot locked ✅
    API->>DB: Check overlapping bookings
    DB-->>API: No overlap ✅
    API->>API: PricingService.calculate_amount()
    API->>DB: INSERT Booking (PENDING_PAYMENT, 5-min TTL)
    DB-->>API: Booking created
    API-->>FE: BookingResponse (booking_id, amount)

    FE->>API: POST /api/v1/payments/create-order
    API->>RP: Create Razorpay Order (amount in paise)
    RP-->>API: order_id
    API->>DB: INSERT Payment (PENDING)
    API-->>FE: order_id + key

    FE->>RP: Open Razorpay Checkout Popup
    D->>RP: Pay via UPI / Card
    RP-->>FE: payment_id + signature

    FE->>API: POST /api/v1/payments/verify
    API->>API: HMAC-SHA256 signature check ✅
    API->>DB: UPDATE Payment → SUCCESS
    API->>DB: UPDATE Booking → CONFIRMED + QR token
    API-->>FE: Success + booking_id

    FE->>D: Show QR Code Digital Ticket 🎫
```

---

## DIAGRAM 4: Database ER Diagram

```mermaid
erDiagram
    TENANTS ||--o{ USERS : "has"
    TENANTS ||--o{ FACILITIES : "owns"
    FACILITIES ||--o{ FLOORS : "contains"
    FACILITIES ||--o{ PARKING_SLOTS : "has"
    FLOORS ||--o{ PARKING_SLOTS : "contains"
    USERS ||--o{ BOOKINGS : "makes"
    USERS ||--o{ VEHICLES : "owns"
    FACILITIES ||--o{ BOOKINGS : "receives"
    PARKING_SLOTS ||--o{ BOOKINGS : "reserved_in"
    BOOKINGS ||--o{ PAYMENTS : "paid_via"

    TENANTS {
        string id PK
        string name
        string slug UK
        string contact_email
        string plan
        string status
    }

    USERS {
        string id PK
        string email UK
        enum role
        string tenant_id FK
        string first_name
        string account_status
    }

    FACILITIES {
        string id PK
        string tenant_id FK
        string name
        float latitude
        float longitude
        float base_price_per_hour
        string status
        json draft_digital_twin_json
    }

    FLOORS {
        string id PK
        string facility_id FK
        string name
        int level
        json layout_json
    }

    PARKING_SLOTS {
        string id PK
        string floor_id FK
        string facility_id FK
        string name
        string type
        string status
        float price_per_hour
        int x
        int y
    }

    BOOKINGS {
        string id PK
        string user_id FK
        string facility_id FK
        string slot_id FK
        string vehicle_id FK
        datetime start_time
        datetime end_time
        float total_amount
        string status
        string qr_code_token
        datetime payment_expires_at
    }

    VEHICLES {
        string id PK
        string user_id FK
        string license_plate
        string make
        string model
        string type
    }

    PAYMENTS {
        string id PK
        string booking_id FK
        string user_id FK
        float amount
        string payment_method
        string transaction_status
        string gateway_reference
    }
```

---

## How to Use These Diagrams

1. Go to **https://mermaid.live**
2. Copy ONE diagram at a time (the code between the triple backticks)
3. Paste it into the editor
4. Click **Export → PNG** or **SVG** for high-resolution images
5. Insert the exported image into your PowerPoint slide

### Recommended Usage:
| Diagram | Best For |
|---------|----------|
| Diagram 1 (High-Level) | System Architecture PPT slide |
| Diagram 2 (8-Layer) | Technical Depth / Appendix slide |
| Diagram 3 (Sequence) | Booking Flow / System Flowchart slide |
| Diagram 4 (ER Diagram) | Database Design slide |
