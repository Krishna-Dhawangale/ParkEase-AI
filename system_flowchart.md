# ParkEase AI — End-to-End System Flowchart

Based on the image you provided, I have translated the entire 19-step flowchart into a high-quality Mermaid diagram. 

I have **corrected the underlying technologies** (FastAPI, PostgreSQL, Firebase) to match your actual architecture, while maintaining the exact visual flow and logical groupings (Booking, Parking, Exit) from your reference image.

---

## 19-Step End-to-End Flowchart (Mermaid Code)

```mermaid
flowchart TB
    %% ================= STYLING =================
    classDef userFlow fill:#eef4fb,stroke:#4472a8,stroke-width:2px,color:#111
    classDef aiFlow fill:#f6eef8,stroke:#8e44ad,stroke-width:2px,color:#111
    classDef paymentFlow fill:#fff6e5,stroke:#d99200,stroke-width:2px,color:#111
    classDef iotFlow fill:#eef7ed,stroke:#6aa84f,stroke-width:2px,color:#111
    classDef dataFlow fill:#fde8e8,stroke:#c0392b,stroke-width:2px,color:#111
    
    %% ================= PHASE 1: DISCOVERY & BOOKING =================
    subgraph P1 ["Phase 1: Pre-Arrival (Search & Booking)"]
        direction LR
        S1["1. User Login / Signup<br>(Firebase Auth)"]:::userFlow
        S2["2. Search Destination<br>(Google Places API)"]:::userFlow
        S3["3. Nearby Parking Discovery<br>(Distance & Price)"]:::userFlow
        S4["4. AI & Pricing Engine<br>(Dynamic Pricing Calculation)"]:::aiFlow
        S5["5. Digital Twin Map<br>(Live View via WebSockets)"]:::userFlow
        
        S1 --> S2 --> S3 --> S4 --> S5
        
        S6["6. Select Slot & Time<br>(Row-level DB lock)"]:::userFlow
        S7["7. Online Payment<br>(Razorpay API)"]:::paymentFlow
        S8["8. Digital Ticket<br>(QR Code Generated)"]:::paymentFlow
        S9["9. Navigation<br>(Drive to Location)"]:::userFlow
        
        S5 --> S6
        S6 --> S7
        S7 --> S8
        S8 --> S9
    end

    %% ================= PHASE 2: ENTRY & PARKING =================
    subgraph P2 ["Phase 2: Physical Arrival (IoT-Ready)"]
        direction LR
        S10["10. Entry Verification<br>(Scan QR Code)"]:::iotFlow
        S11["11. Gate Opens<br>(ESP32 Activates Barrier)"]:::iotFlow
        S12["12. Park Vehicle<br>(Slot Occupied)"]:::iotFlow
        S13["13. Live Monitoring<br>(CCTV / Sensors Sync)"]:::iotFlow
        S14["14. Conflict Resolution<br>(AI Reallocates if Taken)"]:::aiFlow
        
        S10 --> S11 --> S12 --> S13 --> S14
    end

    %% ================= PHASE 3: EXIT & ANALYTICS =================
    subgraph P3 ["Phase 3: Exit & Post-Parking"]
        direction LR
        S15["15. Exit Verification<br>(Scan QR at Exit)"]:::iotFlow
        S16["16. Overstay Payment<br>(If Duration Exceeded)"]:::paymentFlow
        S17["17. Exit Gate Opens<br>(Vehicle Leaves)"]:::iotFlow
        S18["18. Digital Receipt<br>& Feedback"]:::userFlow
        S19["19. Analytics Update<br>(PostgreSQL & Dashboards)"]:::dataFlow
        
        S15 --> S16 --> S17 --> S18 --> S19
    end

    %% ================= PHASE CONNECTIONS =================
    S9 -->|Arrives at facility| S10
    S14 -->|Leaves facility| S15

    %% ================= EXTERNAL LEGENDS (Visual only) =================
    subgraph Legend ["Backend Core Stack"]
        direction LR
        L1["FastAPI (Python)"]
        L2["PostgreSQL DB"]
        L3["Razorpay"]
        L4["Firebase"]
    end
```

---

## How to Use This Code

1. Copy the code starting from ````mermaid```` down to the closing backticks.
2. Go to **https://mermaid.live** and paste the code.
3. You will see a beautiful left-to-right flowchart broken into the exact 3 phases of a parking journey.
4. Click **Export → PNG/SVG** and paste it directly onto your presentation slide!
