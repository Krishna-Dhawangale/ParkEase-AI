import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.database import Base
from app.models.booking import Booking
from app.models.facility import Floor
from app.models.slot import ParkingSlot
from app.services.indoor_router import (
    COST_CONGESTED_AISLE,
    COST_ROAD,
    IMPASSABLE,
    compute_route_from_layout,
    rasterize_floor_layout,
)
from app.services.self_healing_service import (
    SelfHealingService,
    SlotLockContentionError,
    solve_optimal_reallocation,
    type_compatibility_penalty,
)


# =============================================================================
# 1. Indoor A* Router Unit Tests (Blocked Path, Congestion, Unreachable)
# =============================================================================

def test_router_blocked_path_detours_and_prefers_uncongested_road():
    """
    Layout 240x160 (cell_size=20 -> 12x8):
      - Entry gate at (10, 80) [row 4, col 0]
      - Direct middle road across row 4 is blocked at col 5 by a PILLAR
      - Upper corridor (row 1) is uncongested (cost 1.0)
      - Lower corridor (row 6) is congested (cost 3.5)
      - Target slot S1 at (200, 80) [row 4, col 10]
    Verify A* takes the upper clean road detour, never crosses the pillar or S2,
    and simplifies polyline cleanly via Douglas-Peucker.
    """
    layout_json = {
        "width": 240,
        "height": 160,
        "cell_size": 20,
        "objects": [
            {"id": "gate1", "type": "entry-gate", "x": 0, "y": 60, "width": 40, "height": 40},
            # Middle road split by pillar
            {"id": "r_mid", "type": "road", "x": 0, "y": 60, "width": 220, "height": 40},
            {"id": "pil_mid", "type": "pillar", "x": 100, "y": 60, "width": 20, "height": 40},
            # Vertical connectors at left (col 1) and right (col 9)
            {"id": "r_left", "type": "road", "x": 20, "y": 20, "width": 20, "height": 120},
            {"id": "r_right", "type": "road", "x": 180, "y": 20, "width": 20, "height": 120},
            # Upper clean corridor
            {"id": "r_top", "type": "road", "x": 20, "y": 20, "width": 180, "height": 20},
            # Lower congested aisle (cost 3.5)
            {"id": "r_bot", "type": "road", "x": 20, "y": 120, "width": 180, "height": 20, "congested": True},
        ],
    }
    slots = [
        {"id": "S1", "x": 200, "y": 60, "w": 40, "h": 40},
        {"id": "S2", "x": 120, "y": 40, "w": 40, "h": 20},
    ]

    raster = rasterize_floor_layout(layout_json, slots, target_slot_id="S1", cell_size=20)
    assert raster["grid"][3][5] == IMPASSABLE  # Pillar blocked mid road
    assert raster["grid"][6][4] == COST_CONGESTED_AISLE  # Lower aisle marked 3.5
    assert raster["grid"][1][4] == COST_ROAD  # Upper road marked 1.0

    route = compute_route_from_layout(layout_json, slots, target_slot_id="S1", cell_size=20)
    assert route["reachable"] is True
    assert route["distance"] > 0
    assert len(route["polyline"]) >= 3
    # Must detour through upper clean corridor (y < 60), NOT congested lower corridor (y > 100)
    assert any(pt["y"] < 60 for pt in route["polyline"])
    assert not any(pt["y"] > 110 for pt in route["polyline"])


def test_router_no_path_when_target_sealed_by_walls():
    layout_json = {
        "width": 200,
        "height": 120,
        "cell_size": 20,
        "objects": [
            {"id": "gate1", "type": "entry-gate", "x": 0, "y": 40, "width": 20, "height": 40},
            {"id": "r1", "type": "road", "x": 20, "y": 40, "width": 140, "height": 40},
            # Solid wall completely cutting off the right side
            {"id": "w1", "type": "wall", "x": 100, "y": 0, "width": 20, "height": 120},
        ],
    }
    slots = [
        {"id": "S_SEALED", "x": 160, "y": 40, "w": 40, "h": 40},
    ]
    route = compute_route_from_layout(layout_json, slots, target_slot_id="S_SEALED", cell_size=20)
    assert route["reachable"] is False
    assert route["polyline"] == []
    assert route["distance"] == 0.0


# =============================================================================
# 2. Matching Solver Unit Tests (Incompatible Types, Free VIP Upgrade, No Free)
# =============================================================================

def test_matching_incompatible_types_ev_and_accessible_and_free_vip_upgrade():
    # EV cannot move to STANDARD/VIP
    ev_std_pen, _ = type_compatibility_penalty("EV", "STANDARD")
    assert ev_std_pen is None
    acc_vip_pen, _ = type_compatibility_penalty("ACCESSIBLE", "VIP")
    assert acc_vip_pen is None

    # STANDARD -> VIP is free upgrade
    std_vip_pen, is_upgrade = type_compatibility_penalty("STANDARD", "VIP")
    assert std_vip_pen == 0.0
    assert is_upgrade is True

    bookings = [
        {"id": "bk_ev", "original_slot_id": "s_ev0", "original_type": "EV", "floor_id": "fl1", "orig_x": 0, "orig_y": 0},
        {"id": "bk_acc", "original_slot_id": "s_acc0", "original_type": "ACCESSIBLE", "floor_id": "fl1", "orig_x": 10, "orig_y": 0},
        {"id": "bk_std", "original_slot_id": "s_std0", "original_type": "STANDARD", "floor_id": "fl1", "orig_x": 20, "orig_y": 0},
    ]
    # Only a VIP slot and a STANDARD slot are available (no EV or ACCESSIBLE!)
    candidates = [
        {"id": "c_std", "name": "A2", "type": "STANDARD", "floor_id": "fl1", "x": 60, "y": 0, "exit_x": 0, "exit_y": 0, "congestion": 0.0},
        {"id": "c_vip", "name": "V1", "type": "VIP", "floor_id": "fl1", "x": 25, "y": 0, "exit_x": 0, "exit_y": 0, "congestion": 0.0},
    ]
    assignments, unassigned = solve_optimal_reallocation(bookings, candidates)

    assert "bk_ev" in unassigned
    assert "bk_acc" in unassigned
    assert "bk_std" in assignments
    # Closer VIP slot wins with free_upgrade=True
    assert assignments["bk_std"]["id"] == "c_vip"
    assert assignments["bk_std"]["free_upgrade"] is True


@pytest.mark.asyncio
async def test_matching_no_candidates_marks_refund_required(db_session, seed_data):
    now = datetime.now(timezone.utc)
    # Upgrade seed slot to EV, second slot to STANDARD (incompatible for EV)
    ev_slot = seed_data["slot"]
    ev_slot.type = "EV"
    other_slot = ParkingSlot(
        id="slot-a2",
        floor_id=seed_data["floor"].id,
        facility_id=seed_data["facility"].id,
        name="A-02",
        status="AVAILABLE",
        type="STANDARD",
        price_per_hour=60.0,
    )
    db_session.add(other_slot)

    booking = Booking(
        id="BK_ev_blocked",
        user_id=seed_data["customer"].id,
        facility_id=seed_data["facility"].id,
        floor_id=seed_data["floor"].id,
        slot_id=ev_slot.id,
        vehicle_id=seed_data["vehicle"].id,
        vehicle_plate_snapshot=seed_data["vehicle"].license_plate,
        start_time=now + timedelta(minutes=10),
        end_time=now + timedelta(minutes=70),
        total_amount=120.0,
        currency="INR",
        status="CONFIRMED",
    )
    db_session.add(booking)
    await db_session.commit()

    with patch("app.services.self_healing_service.manager.broadcast_to_facility", new=AsyncMock()) as mock_ws:
        svc = SelfHealingService(db_session)
        res = await svc.handle_blocked_slot(
            facility_id=seed_data["facility"].id,
            blocked_slot_id=ev_slot.id,
            reason="ROGUE_OCCUPANCY",
            now=now,
        )

    assert len(res["reallocated"]) == 0
    assert len(res["refund_required"]) == 1
    assert res["refund_required"][0]["booking_id"] == booking.id
    assert res["refund_required"][0]["refund_amount"] == 120.0

    await db_session.refresh(booking)
    assert booking.reallocation_status == "REFUND_REQUIRED"
    assert booking.original_slot_id == ev_slot.id
    assert booking.total_amount == 120.0
    assert mock_ws.await_count >= 1


# =============================================================================
# 3. End-to-End Endpoints: simulate-rogue, GET /route, Accept & Decline Flow
# =============================================================================

@pytest.mark.asyncio
async def test_simulate_rogue_route_and_accept_decline_endpoints(client, db_session, seed_data):
    now = datetime.now(timezone.utc)
    floor = seed_data["floor"]
    floor.layout_json = {
        "width": 300,
        "height": 200,
        "cell_size": 20,
        "objects": [
            {"id": "g1", "type": "entry-gate", "x": 0, "y": 80, "width": 20, "height": 40},
            {"id": "r1", "type": "road", "x": 20, "y": 80, "width": 240, "height": 40},
            {"id": "e1", "type": "exit-gate", "x": 260, "y": 80, "width": 20, "height": 40},
        ],
    }

    s1 = seed_data["slot"]  # A-01
    s1.x, s1.y, s1.w, s1.h = 60, 40, 40, 40
    s2 = ParkingSlot(
        id="slot-a2",
        floor_id=floor.id,
        facility_id=seed_data["facility"].id,
        name="A-02",
        status="AVAILABLE",
        type="STANDARD",
        price_per_hour=60.0,
        x=120,
        y=40,
        w=40,
        h=40,
    )
    s3 = ParkingSlot(
        id="slot-a3",
        floor_id=floor.id,
        facility_id=seed_data["facility"].id,
        name="A-03",
        status="AVAILABLE",
        type="VIP",
        price_per_hour=80.0,
        x=180,
        y=40,
        w=40,
        h=40,
    )
    db_session.add_all([s2, s3])

    # Booking within 30-min window -> MUST be reallocated
    bk_soon = Booking(
        id="BK_soon",
        user_id=seed_data["customer"].id,
        facility_id=seed_data["facility"].id,
        floor_id=floor.id,
        slot_id=s1.id,
        vehicle_id=seed_data["vehicle"].id,
        vehicle_plate_snapshot=seed_data["vehicle"].license_plate,
        start_time=now + timedelta(minutes=15),
        end_time=now + timedelta(minutes=75),
        total_amount=50.0,
        currency="INR",
        status="CONFIRMED",
    )
    # Booking 2 hours away -> MUST NOT be touched
    bk_later = Booking(
        id="BK_later",
        user_id=seed_data["customer"].id,
        facility_id=seed_data["facility"].id,
        floor_id=floor.id,
        slot_id=s1.id,
        vehicle_id=seed_data["vehicle"].id,
        vehicle_plate_snapshot=seed_data["vehicle"].license_plate,
        start_time=now + timedelta(minutes=120),
        end_time=now + timedelta(minutes=180),
        total_amount=50.0,
        currency="INR",
        status="CONFIRMED",
    )
    db_session.add_all([bk_soon, bk_later])
    await db_session.commit()

    with patch("app.services.self_healing_service.manager.broadcast_to_facility", new=AsyncMock()):
        res_sim = await client.post(
            f"/api/v1/facilities/{seed_data['facility'].id}/self-heal/simulate-rogue",
            headers={"Authorization": f"Bearer {seed_data['tokens']['owner_a']}"},
            json={"slot_id": s1.id},
        )
    assert res_sim.status_code == 200
    data_sim = res_sim.json()["data"]
    assert len(data_sim["reallocated"]) == 1
    assert data_sim["reallocated"][0]["booking_id"] == "BK_soon"
    first_new_slot = data_sim["reallocated"][0]["new_slot_id"]
    assert first_new_slot in (s2.id, s3.id)

    await db_session.refresh(bk_soon)
    await db_session.refresh(bk_later)
    assert bk_soon.original_slot_id == s1.id
    assert bk_soon.total_amount == 50.0  # Unchanged price!
    assert bk_soon.reallocation_status == "PENDING_ACCEPT"
    assert bk_later.slot_id == s1.id  # >30 min booking untouched

    # GET /bookings/{id}/route returns simplified A* polyline
    res_route = await client.get(
        f"/api/v1/bookings/{bk_soon.id}/route",
        headers={"Authorization": f"Bearer {seed_data['tokens']['customer']}"},
    )
    assert res_route.status_code == 200
    route_data = res_route.json()["data"]
    assert route_data["reachable"] is True
    assert len(route_data["polyline"]) >= 2

    # Decline #1 -> reassigns to next-best remaining slot
    with patch("app.services.self_healing_service.manager.broadcast_to_facility", new=AsyncMock()):
        res_dec1 = await client.post(
            f"/api/v1/bookings/{bk_soon.id}/reallocation/decline",
            headers={"Authorization": f"Bearer {seed_data['tokens']['customer']}"},
        )
    assert res_dec1.status_code == 200
    assert res_dec1.json()["data"]["action"] == "REALLOCATED_NEXT_BEST"
    second_new_slot = res_dec1.json()["data"]["new_slot_id"]
    assert second_new_slot != first_new_slot

    # Accept the next-best slot
    with patch("app.services.self_healing_service.manager.broadcast_to_facility", new=AsyncMock()):
        res_acc = await client.post(
            f"/api/v1/bookings/{bk_soon.id}/reallocation/accept",
            headers={"Authorization": f"Bearer {seed_data['tokens']['customer']}"},
        )
    assert res_acc.status_code == 200
    assert res_acc.json()["data"]["reallocation_status"] == "ACCEPTED"

    # Decline when no unused slots left (exclude remaining via occupied booking) -> offers refund
    bk_blocker = Booking(
        id="BK_blocker",
        user_id=seed_data["customer"].id,
        facility_id=seed_data["facility"].id,
        floor_id=floor.id,
        slot_id=first_new_slot,
        vehicle_id=seed_data["vehicle"].id,
        vehicle_plate_snapshot="MH 99 ZZ 0001",
        start_time=now + timedelta(minutes=15),
        end_time=now + timedelta(minutes=75),
        total_amount=50.0,
        currency="INR",
        status="CONFIRMED",
    )
    db_session.add(bk_blocker)
    await db_session.commit()

    with patch("app.services.self_healing_service.manager.broadcast_to_facility", new=AsyncMock()):
        res_dec2 = await client.post(
            f"/api/v1/bookings/{bk_soon.id}/reallocation/decline",
            headers={"Authorization": f"Bearer {seed_data['tokens']['customer']}"},
        )
    assert res_dec2.status_code == 200
    assert res_dec2.json()["data"]["action"] == "REFUND_OFFERED"
    assert res_dec2.json()["data"]["refund_eligible"] is True
    assert res_dec2.json()["data"]["refund_amount"] == 50.0


# =============================================================================
# 4. Concurrent Atomic Swap Integration Test (Retry on Lock Contention + Race)
# =============================================================================

@pytest.mark.asyncio
async def test_atomic_swap_concurrent_sessions_and_lock_retry(tmp_path):
    db_file = tmp_path / "concurrent_swap.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False, autocommit=False, autoflush=False
    )

    now = datetime.now(timezone.utc)
    from app.models.tenant import Tenant
    from app.models.user import User
    from app.models.facility import Facility
    from app.models.vehicle import Vehicle

    async with session_factory() as setup_db:
        setup_db.add(Tenant(id="t1", name="T1", slug="t1", contact_email="t@e.com", contact_phone="111"))
        setup_db.add(User(id="u1", email="u1@e.com", role="CUSTOMER"))
        setup_db.add(Vehicle(id="v1", user_id="u1", license_plate="MH01", make="M", model="S", color="W", type="CAR"))
        setup_db.add(Facility(id="f1", tenant_id="t1", name="F1", base_price_per_hour=30.0, status="PUBLISHED"))
        setup_db.add(Floor(id="fl1", facility_id="f1", name="F1", level=1, capacity=4))
        setup_db.add_all([
            ParkingSlot(id="s_blk_1", floor_id="fl1", facility_id="f1", name="B1", status="AVAILABLE", type="STANDARD", x=0, y=0),
            ParkingSlot(id="s_blk_2", floor_id="fl1", facility_id="f1", name="B2", status="AVAILABLE", type="STANDARD", x=20, y=0),
            ParkingSlot(id="s_free_1", floor_id="fl1", facility_id="f1", name="F1", status="AVAILABLE", type="STANDARD", x=40, y=0),
            ParkingSlot(id="s_free_2", floor_id="fl1", facility_id="f1", name="F2", status="AVAILABLE", type="STANDARD", x=60, y=0),
        ])
        setup_db.add_all([
            Booking(
                id="BK_c1", user_id="u1", facility_id="f1", floor_id="fl1", slot_id="s_blk_1",
                vehicle_id="v1", vehicle_plate_snapshot="MH01",
                start_time=now + timedelta(minutes=5), end_time=now + timedelta(minutes=65),
                total_amount=30.0, status="CONFIRMED",
            ),
            Booking(
                id="BK_c2", user_id="u1", facility_id="f1", floor_id="fl1", slot_id="s_blk_2",
                vehicle_id="v1", vehicle_plate_snapshot="MH01",
                start_time=now + timedelta(minutes=5), end_time=now + timedelta(minutes=65),
                total_amount=30.0, status="CONFIRMED",
            ),
        ])
        await setup_db.commit()

    # 1. Verify retry-once on FOR UPDATE NOWAIT lock contention succeeds cleanly
    async with session_factory() as retry_db:
        svc = SelfHealingService(retry_db)
        orig_lock = svc._lock_slots_sorted_nowait
        call_count = 0

        async def flaky_lock(slot_ids):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise SlotLockContentionError("Simulated lock contention on first attempt")
            return await orig_lock(slot_ids)

        with (
            patch.object(svc, "_lock_slots_sorted_nowait", side_effect=flaky_lock),
            patch("app.services.self_healing_service.manager.broadcast_to_facility", new=AsyncMock()),
        ):
            res_retry = await svc.handle_blocked_slot("f1", "s_blk_1", reason="LOCK_RETRY_TEST", now=now)

        assert call_count == 2
        assert len(res_retry["reallocated"]) == 1
        assigned_1 = res_retry["reallocated"][0]["new_slot_id"]
        assert assigned_1 in ("s_free_1", "s_free_2")

    # 2. True concurrent asyncio.gather against shared DB where 2 blocked slots compete for remaining 1 free slot
    async with session_factory() as prep_db:
        # Reset BK_c1 back to s_blk_1 and leave only s_free_1 free (s_free_2 under maintenance)
        bk1 = await prep_db.get(Booking, "BK_c1")
        bk1.slot_id = "s_blk_1"
        bk1.original_slot_id = None
        bk1.reallocation_status = None
        s_free_2 = await prep_db.get(ParkingSlot, "s_free_2")
        s_free_2.status = "MAINTENANCE"
        await prep_db.commit()

    async def run_for_slot(slot_id: str):
        async with session_factory() as s_db:
            with patch("app.services.self_healing_service.manager.broadcast_to_facility", new=AsyncMock()):
                svc_c = SelfHealingService(s_db)
                return await svc_c.handle_blocked_slot("f1", slot_id, reason="CONCURRENT_RACE", now=now)

    res_a, res_b = await asyncio.gather(
        run_for_slot("s_blk_1"),
        run_for_slot("s_blk_2"),
        return_exceptions=True,
    )

    async with session_factory() as verify_db:
        final_bk1 = await verify_db.get(Booking, "BK_c1")
        final_bk2 = await verify_db.get(Booking, "BK_c2")
        assigned_slots = [
            b.slot_id for b in (final_bk1, final_bk2) if b.slot_id == "s_free_1"
        ]
        # Exactly one booking must hold the sole free slot s_free_1; never double-booked!
        assert len(assigned_slots) == 1
        assert not (isinstance(res_a, Exception) and isinstance(res_b, Exception))

    await engine.dispose()
