import os
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import numpy as np
import pytest

from app.models.booking import Booking
from app.models.slot import ParkingSlot
from app.services.vision_twin_provider import (
    SlotBayesianState,
    VehicleDetection,
    VisionTwinProvider,
    bottom_center_of_bbox,
    cleanup_old_thumbnails,
    compute_homography,
    match_detections_to_slots,
    project_bbox_to_twin,
    reconcile_slot_state,
)


# =============================================================================
# 1. Homography Calibration & Projection Tests
# =============================================================================

def test_homography_projection_and_collinear_rejection():
    cam_pts = [[100, 100], [500, 100], [600, 400], [0, 400]]
    twin_pts = [[0, 0], [400, 0], [400, 300], [0, 300]]

    matrix = compute_homography(cam_pts, twin_pts)
    assert len(matrix) == 3 and all(len(row) == 3 for row in matrix)

    # Bottom-center of a car bbox anchored on camera corner [500, 100] should project near [400, 0]
    bx, by = bottom_center_of_bbox((450, 40, 550, 100))
    assert (bx, by) == (500.0, 100.0)
    tx, ty = project_bbox_to_twin((450, 40, 550, 100), matrix)
    assert abs(tx - 400.0) < 1e-2
    assert abs(ty - 0.0) < 1e-2

    # Degenerate collinear points must be rejected
    with pytest.raises(ValueError, match="collinear"):
        compute_homography([[0, 0], [100, 0], [200, 0], [300, 0]], twin_pts)


def test_match_detections_to_slots_via_bottom_center_and_iou():
    cam_pts = [[0, 0], [400, 0], [400, 400], [0, 400]]
    twin_pts = [[0, 0], [400, 0], [400, 400], [0, 400]]
    H = compute_homography(cam_pts, twin_pts)

    slot_a1 = ParkingSlot(id="S1", floor_id="F1", facility_id="FAC1", name="A1", x=50, y=50, w=80, h=120)
    slot_a2 = ParkingSlot(id="S2", floor_id="F1", facility_id="FAC1", name="A2", x=200, y=50, w=80, h=120)

    dets = [
        VehicleDetection(bbox=(60, 70, 120, 155), cls_name="car", confidence=0.91, track_id=1),
        VehicleDetection(bbox=(210, 75, 270, 145), cls_name="truck", confidence=0.87, track_id=2),
        # Non-vehicle class must be ignored
        VehicleDetection(bbox=(210, 75, 270, 145), cls_name="person", confidence=0.99, track_id=3),
    ]
    matched = match_detections_to_slots(dets, [slot_a1, slot_a2], H)
    assert set(matched.keys()) == {"S1", "S2"}
    assert matched["S1"].cls_name == "car"
    assert matched["S2"].cls_name == "truck"


# =============================================================================
# 2. Bayesian Temporal Filter & Hysteresis (>= 3.0s) Tests
# =============================================================================

def test_bayesian_filter_suppresses_transient_blip_and_flips_when_sustained():
    state = SlotBayesianState(slot_id="S1", p_occupied=0.05, committed_occupied=False)

    # Brief 1.5s detection (t=0.0, 0.5, 1.0, 1.5): crosses P>0.85 briefly then stops
    assert state.update(True, 0.95, timestamp=0.0) is None
    assert state.update(True, 0.95, timestamp=0.5) is None
    assert state.update(True, 0.95, timestamp=1.0) is None
    assert state.p_occupied > 0.85
    assert state.update(True, 0.95, timestamp=1.5) is None
    assert state.committed_occupied is False  # Held because duration < 3.0s

    # Now pedestrian walks away (missed detections drop probability below threshold)
    state.update(False, 0.0, timestamp=2.0)
    state.update(False, 0.0, timestamp=2.5)
    assert state.committed_occupied is False

    # Genuine vehicle parks and stays for >= 3.0s after exceeding P > 0.85
    t = 10.0
    flipped = None
    for step in range(12):  # 0.0s .. 5.5s
        res = state.update(True, 0.93, timestamp=t + step * 0.5, occ_threshold=0.85, min_hold_seconds=3.0)
        if res is not None:
            flipped = res
            flip_time = t + step * 0.5
            break
    assert flipped is True
    assert flip_time >= 13.0
    assert state.committed_occupied is True

    # Genuine departure: P < 0.15 sustained >= 3.0s flips back to False
    t2 = 20.0
    flipped_out = None
    for step in range(14):
        res = state.update(False, 0.0, timestamp=t2 + step * 0.5, vac_threshold=0.15, min_hold_seconds=3.0)
        if res is not None:
            flipped_out = res
            break
    assert flipped_out is False
    assert state.committed_occupied is False


# =============================================================================
# 3. Reconciliation State Machine Tests
# =============================================================================

def test_reconciliation_state_machine_all_cases():
    now = datetime(2026, 12, 4, 12, 0, 0, tzinfo=timezone.utc)

    active_bk = Booking(
        id="BK_ACT",
        slot_id="S1",
        status="ACTIVE",
        start_time=now - timedelta(minutes=20),
        end_time=now + timedelta(minutes=40),
    )
    assert reconcile_slot_state("S1", True, [active_bk], now, grace_minutes=10)[0] == "VALID_OCCUPIED"

    # Unbooked occupied -> ROGUE_OCCUPIED + upcoming booking in 15m flagged
    upcoming_bk = Booking(
        id="BK_UP",
        slot_id="S1",
        status="CONFIRMED",
        start_time=now + timedelta(minutes=15),
        end_time=now + timedelta(minutes=75),
    )
    status_rogue, _, up_ref = reconcile_slot_state("S1", True, [upcoming_bk], now, grace_minutes=10)
    assert status_rogue == "ROGUE_OCCUPIED"
    assert up_ref is upcoming_bk

    # Past end_time + grace while still occupied -> OVERSTAY_VIOLATION
    overstay_bk = Booking(
        id="BK_OVR",
        slot_id="S1",
        status="ACTIVE",
        start_time=now - timedelta(minutes=90),
        end_time=now - timedelta(minutes=15),
    )
    assert reconcile_slot_state("S1", True, [overstay_bk], now, grace_minutes=10)[0] == "OVERSTAY_VIOLATION"

    # Vacant past start_time + grace while CONFIRMED -> NO_SHOW_RISK
    noshow_bk = Booking(
        id="BK_NS",
        slot_id="S1",
        status="CONFIRMED",
        start_time=now - timedelta(minutes=20),
        end_time=now + timedelta(minutes=40),
    )
    assert reconcile_slot_state("S1", False, [noshow_bk], now, grace_minutes=10)[0] == "NO_SHOW_RISK"

    # Vacant with future booking -> VACANT
    assert reconcile_slot_state("S1", False, [upcoming_bk], now, grace_minutes=10)[0] == "VACANT"


# =============================================================================
# 4. VisionTwinProvider Integration: Rogue Detection -> Engine 02 Self-Heal
# =============================================================================

@pytest.mark.asyncio
async def test_vision_rogue_vehicle_triggers_self_healing_and_ws_thumbnail(db_session, seed_data, tmp_path):
    fac = seed_data["facility"]
    floor = seed_data["floor"]
    slot_a1 = seed_data["slot"]
    slot_a1.x, slot_a1.y, slot_a1.w, slot_a1.h = 40, 40, 80, 120

    # Add clean neighboring road + second bay A2 so Engine 02 + A* can reassign
    floor.layout_json = {
        "width": 400,
        "height": 300,
        "cell_size": 20,
        "objects": [
            {"id": "gate", "type": "entry-gate", "x": 0, "y": 180, "width": 40, "height": 40},
            {"id": "road1", "type": "road", "x": 0, "y": 160, "width": 360, "height": 80},
        ],
    }
    slot_a2 = ParkingSlot(
        id="slot-a2",
        floor_id=floor.id,
        facility_id=fac.id,
        name="A-02",
        status="AVAILABLE",
        type="STANDARD",
        price_per_hour=60.0,
        x=180,
        y=40,
        w=80,
        h=120,
    )
    db_session.add(slot_a2)

    now = datetime.now(timezone.utc)
    upcoming_booking = Booking(
        id="BK_VIS_UPCOMING",
        user_id=seed_data["customer"].id,
        facility_id=fac.id,
        floor_id=floor.id,
        slot_id=slot_a1.id,
        vehicle_id=seed_data["vehicle"].id,
        vehicle_plate_snapshot=seed_data["vehicle"].license_plate,
        start_time=now + timedelta(minutes=12),
        end_time=now + timedelta(minutes=72),
        total_amount=60.0,
        currency="INR",
        status="CONFIRMED",
        qr_code_token="BK_VIS_UPCOMING",
        gate_otp="1111",
    )
    db_session.add(upcoming_booking)
    await db_session.commit()

    # Identity homography in 400x300
    H = compute_homography([[0, 0], [400, 0], [400, 300], [0, 300]], [[0, 0], [400, 0], [400, 300], [0, 300]])
    frame = np.zeros((300, 400, 3), dtype=np.uint8)
    frame[50:150, 50:110] = (40, 120, 230)

    provider = VisionTwinProvider()
    det = [VehicleDetection(bbox=(50, 50, 110, 150), cls_name="car", confidence=0.94, track_id=9)]
    ws_events = []

    with (
        patch("app.services.vision_twin_provider.settings.VISION_THUMBNAIL_DIR", str(tmp_path)),
        patch(
            "app.services.vision_twin_provider.manager.broadcast_to_facility",
            new=AsyncMock(side_effect=lambda ch, msg: ws_events.append((ch, msg))),
        ),
    ):
        # Pump sustained detections over 4.0 seconds to trigger Bayesian flip
        last_res = None
        for idx, t_s in enumerate([0.0, 0.5, 1.0, 2.0, 3.0, 4.2]):
            last_res = await provider.process_frame(
                db=db_session,
                facility_id=fac.id,
                frame=frame,
                homography_matrix=H,
                floor_id=floor.id,
                timestamp_s=t_s,
                now_dt=now,
                detections_override=det,
            )

    await db_session.refresh(slot_a1)
    await db_session.refresh(upcoming_booking)

    assert slot_a1.status == "OCCUPIED"
    assert upcoming_booking.slot_id == "slot-a2"
    assert upcoming_booking.original_slot_id == slot_a1.id
    assert upcoming_booking.reallocation_reason == "VISION_ROGUE_OCCUPIED"

    # Verify WS events & thumbnail crop generated
    evt_types = {m.get("type") for _, m in ws_events}
    assert "VISION_SLOT_STATE_CHANGED" in evt_types
    assert "ROGUE_VEHICLE_DETECTED" in evt_types
    rogue_msgs = [m for ch, m in ws_events if m.get("type") == "ROGUE_VEHICLE_DETECTED" and ch == fac.id]
    assert rogue_msgs and str(rogue_msgs[0]["thumbnail_b64"]).startswith("data:image/jpeg;base64,")
    assert rogue_msgs[0]["self_healed"] is True
    assert last_res["reconciliation"][slot_a1.id] == "ROGUE_OCCUPIED"


# =============================================================================
# 5. Calibration, Snapshot, Vision Toggle Endpoints & Thumbnail Retention
# =============================================================================

@pytest.mark.asyncio
async def test_camera_calibrate_snapshot_and_vision_toggle_endpoints(client, seed_data):
    fac_id = seed_data["facility"].id
    fl_id = seed_data["floor"].id
    admin_hdr = {"Authorization": f"Bearer {seed_data['tokens']['owner_a']}"}
    cust_hdr = {"Authorization": f"Bearer {seed_data['tokens']['customer']}"}

    # Customer blocked (403)
    res_cust = await client.get(f"/api/v1/facilities/{fac_id}/cameras/snapshot", headers=cust_hdr)
    assert res_cust.status_code == 403

    # Toggle before calibration -> 400
    res_uncal = await client.post(
        f"/api/v1/facilities/{fac_id}/vision/toggle",
        json={"enabled": True, "floor_id": fl_id},
        headers=admin_hdr,
    )
    assert res_uncal.status_code == 400

    # Calibrate 4 points
    cal_payload = {
        "floor_id": fl_id,
        "stream_url": "synthetic",
        "cam_points": [[160, 140], [780, 140], [880, 460], [60, 460]],
        "twin_points": [[0, 0], [800, 0], [800, 400], [0, 400]],
    }
    res_cal = await client.post(
        f"/api/v1/facilities/{fac_id}/cameras/calibrate",
        json=cal_payload,
        headers=admin_hdr,
    )
    assert res_cal.status_code == 200
    cal_data = res_cal.json()["data"]
    assert len(cal_data["homography_matrix"]) == 3

    # Capture snapshot
    res_snap = await client.get(
        f"/api/v1/facilities/{fac_id}/cameras/snapshot?floor_id={fl_id}",
        headers=admin_hdr,
    )
    assert res_snap.status_code == 200
    snap_data = res_snap.json()["data"]
    assert snap_data["image_b64"].startswith("data:image/jpeg;base64,")
    assert snap_data["calibration"] is not None

    # Activate then deactivate Vision-Twin
    with (
        patch("app.api.v1.endpoints.facilities.vision_twin_provider.start_stream", new=AsyncMock()) as mock_start,
        patch("app.api.v1.endpoints.facilities.vision_twin_provider.stop_stream", new=AsyncMock()) as mock_stop,
    ):
        res_on = await client.post(
            f"/api/v1/facilities/{fac_id}/vision/toggle",
            json={"enabled": True, "floor_id": fl_id},
            headers=admin_hdr,
        )
        assert res_on.status_code == 200
        assert res_on.json()["data"]["is_active"] is True
        mock_start.assert_awaited_once()

        res_off = await client.post(
            f"/api/v1/facilities/{fac_id}/vision/toggle",
            json={"enabled": False, "floor_id": fl_id},
            headers=admin_hdr,
        )
        assert res_off.status_code == 200
        assert res_off.json()["data"]["is_active"] is False
        mock_stop.assert_awaited_once()


def test_cleanup_old_thumbnails_respects_retention_days(tmp_path):
    old_file = tmp_path / "rogue_old.jpg"
    new_file = tmp_path / "rogue_new.jpg"
    old_file.write_bytes(b"old")
    new_file.write_bytes(b"new")

    now_ts = time.time()
    # Set old_file mtime to 10 days ago, new_file to 1 day ago
    os.utime(old_file, (now_ts - 10 * 86400, now_ts - 10 * 86400))
    os.utime(new_file, (now_ts - 1 * 86400, now_ts - 1 * 86400))

    deleted = cleanup_old_thumbnails(retention_days=7, directory=str(tmp_path), now_ts=now_ts)
    assert deleted == 1
    assert not old_file.exists()
    assert new_file.exists()
