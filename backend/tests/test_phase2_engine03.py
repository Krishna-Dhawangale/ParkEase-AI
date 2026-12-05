from datetime import datetime, timedelta, timezone

import pytest

from app.ml.overstay_forecaster import (
    generate_synthetic_bookings,
    predict_overstay,
    train_and_calibrate_forecaster,
)
from app.models.booking import Booking
from app.models.slot import ParkingSlot
from app.repositories.booking_repository import BookingRepository
from app.repositories.slot_repository import SlotRepository


# =============================================================================
# 1. Synthetic Generator Assumptions & Distribution Test
# =============================================================================

def test_synthetic_generator_shape_tail_and_domain_modifiers():
    df = generate_synthetic_bookings(n_rows=5500, seed=42)
    assert len(df) >= 5000
    assert (df["overstay_minutes"] >= 0).all()

    # ~70% near-zero (<= 5 min), ~30% lognormal tail (> 5 min)
    near_zero_ratio = (df["overstay_minutes"] <= 5.0).mean()
    assert 0.58 <= near_zero_ratio <= 0.78

    # Hospitals and weekend mall peaks overstay more than off-peak offices/metros
    hosp_mean = df[df["facility_type_label"] == "hospital"]["overstay_minutes"].mean()
    mall_wknd_peak = df[
        (df["facility_type_label"] == "mall") & (df["is_weekend"] == 1) & (df["is_peak"] == 1)
    ]["overstay_minutes"].mean()
    office_offpeak = df[
        (df["facility_type_label"] == "office") & (df["is_weekend"] == 0) & (df["is_peak"] == 0)
    ]["overstay_minutes"].mean()

    assert hosp_mean > office_offpeak
    assert mall_wknd_peak > office_offpeak


# =============================================================================
# 2. LightGBM + One-Sided Conformal Coverage Verification (~90%)
# =============================================================================

def test_conformal_calibration_empirical_coverage_near_90_percent(tmp_path):
    artifact_file = tmp_path / "test_overstay.joblib"
    df = generate_synthetic_bookings(n_rows=5200, seed=123)
    artifact = train_and_calibrate_forecaster(df=df, seed=123, artifact_path=artifact_file)

    assert artifact_file.exists()
    metrics = artifact["metrics"]
    assert metrics["mae"] >= 0
    assert metrics["pinball_loss"] >= 0
    assert 0.55 <= metrics["roc_auc"] <= 1.0
    # One-sided conformal interval should achieve ~90% coverage on test split
    assert 0.87 <= metrics["empirical_coverage"] <= 0.94

    now = datetime.now(timezone.utc)
    pred = predict_overstay(
        start_time=now + timedelta(minutes=30),
        end_time=now + timedelta(minutes=150),
        facility_type="hospital",
        slot_type="STANDARD",
        dist_to_exit=120.0,
        user_past_overstay_rate=0.4,
        now=now,
        artifact=artifact,
    )
    assert 0.0 <= pred["risk_prob"] <= 1.0
    assert 0 <= pred["buffer_minutes"] <= 30


# =============================================================================
# 3. Buffer-Aware Availability Overlap & Back-to-Back Booking Creation
# =============================================================================

@pytest.mark.asyncio
async def test_buffer_aware_availability_and_booking_creation(client, db_session, seed_data):
    now = datetime.now(timezone.utc)
    slot1 = seed_data["slot"]
    slot2 = ParkingSlot(
        id="slot-a2",
        floor_id=seed_data["floor"].id,
        facility_id=seed_data["facility"].id,
        name="A-02",
        status="AVAILABLE",
        type="STANDARD",
        price_per_hour=50.0,
        x=40,
        y=20,
    )
    db_session.add(slot2)

    # Booking ending at +120m with a 25-minute predicted_buffer_minutes
    b_early = Booking(
        id="BK_buf_1",
        user_id=seed_data["customer"].id,
        facility_id=seed_data["facility"].id,
        floor_id=seed_data["floor"].id,
        slot_id=slot1.id,
        vehicle_id=seed_data["vehicle"].id,
        vehicle_plate_snapshot=seed_data["vehicle"].license_plate,
        start_time=now,
        end_time=now + timedelta(minutes=120),
        predicted_buffer_minutes=25,
        total_amount=60.0,
        currency="INR",
        status="CONFIRMED",
    )
    # Later future booking on slot2 starting at +240m (so a booking before it must get buffer > 0)
    b_future_on_s2 = Booking(
        id="BK_buf_future_s2",
        user_id=seed_data["customer"].id,
        facility_id=seed_data["facility"].id,
        floor_id=seed_data["floor"].id,
        slot_id=slot2.id,
        vehicle_id=seed_data["vehicle"].id,
        vehicle_plate_snapshot=seed_data["vehicle"].license_plate,
        start_time=now + timedelta(minutes=240),
        end_time=now + timedelta(minutes=300),
        predicted_buffer_minutes=0,
        total_amount=50.0,
        currency="INR",
        status="CONFIRMED",
    )
    db_session.add_all([b_early, b_future_on_s2])
    await db_session.commit()

    repo_b = BookingRepository(db_session)
    repo_s = SlotRepository(db_session)

    # Starting at +130m falls INSIDE end_time (120m) + buffer (25m) = +145m -> NOT available!
    assert await repo_b.check_overlap(
        slot1.id, now + timedelta(minutes=130), now + timedelta(minutes=190)
    ) is True
    avail_130 = await repo_s.get_available_slots(
        seed_data["facility"].id, None, now + timedelta(minutes=130), now + timedelta(minutes=190)
    )
    slot1_row_130 = next(r for r in avail_130 if r[0].id == slot1.id)
    assert slot1_row_130[1] is False

    # Starting at +150m is AFTER end_time + 25m buffer -> IS available!
    assert await repo_b.check_overlap(
        slot1.id, now + timedelta(minutes=150), now + timedelta(minutes=210)
    ) is False

    # Create booking on slot2 BEFORE b_future_on_s2 -> predicted_buffer_minutes must be clamped [0..30] (>0)
    res_with_next = await client.post(
        "/api/v1/bookings/",
        headers={"Authorization": f"Bearer {seed_data['tokens']['customer']}"},
        json={
            "facility_id": seed_data["facility"].id,
            "floor_id": seed_data["floor"].id,
            "slot_id": slot2.id,
            "vehicle_id": seed_data["vehicle"].id,
            "start_time": (now + timedelta(minutes=60)).isoformat(),
            "end_time": (now + timedelta(minutes=180)).isoformat(),
        },
    )
    assert res_with_next.status_code == 201
    buf_val = res_with_next.json()["data"]["predicted_buffer_minutes"]
    assert 0 < buf_val <= 30

    # Create booking on slot1 AFTER b_early (+150m..+210m) with NO next booking after it -> buffer == 0
    res_no_next = await client.post(
        "/api/v1/bookings/",
        headers={"Authorization": f"Bearer {seed_data['tokens']['customer']}"},
        json={
            "facility_id": seed_data["facility"].id,
            "floor_id": seed_data["floor"].id,
            "slot_id": slot1.id,
            "vehicle_id": seed_data["vehicle"].id,
            "start_time": (now + timedelta(minutes=150)).isoformat(),
            "end_time": (now + timedelta(minutes=210)).isoformat(),
        },
    )
    assert res_no_next.status_code == 201
    assert res_no_next.json()["data"]["predicted_buffer_minutes"] == 0


# =============================================================================
# 4. Recommender, 12h AI Forecast & Retrain Endpoint Integration Tests
# =============================================================================

@pytest.mark.asyncio
async def test_recommend_forecast_and_retrain_endpoints(client, db_session, seed_data):
    now = datetime.now(timezone.utc)
    slot1 = seed_data["slot"]
    slot1.x, slot1.y, slot1.price_per_hour = 200, 200, 80.0
    slot2 = ParkingSlot(
        id="slot-cheap-near",
        floor_id=seed_data["floor"].id,
        facility_id=seed_data["facility"].id,
        name="A-02",
        status="AVAILABLE",
        type="STANDARD",
        price_per_hour=30.0,
        x=10,
        y=10,
    )
    db_session.add(slot2)
    await db_session.commit()

    # Cheapest priority ranks cheap + close slot2 above expensive slot1
    res_rec = await client.post(
        "/api/v1/slots/recommend",
        json={
            "facility_id": seed_data["facility"].id,
            "start_time": (now + timedelta(minutes=30)).isoformat(),
            "end_time": (now + timedelta(minutes=150)).isoformat(),
            "vehicle_type": "CAR",
            "priority": "cheapest",
        },
    )
    assert res_rec.status_code == 200
    rec_data = res_rec.json()["data"]
    assert len(rec_data["recommendations"]) == 2
    assert rec_data["best_slot"]["slot_id"] == slot2.id
    assert len(rec_data["best_slot"]["reason"]) > 5

    # 12-hour forecast endpoint returns 12 hourly bands + metrics
    res_fc = await client.get(f"/api/v1/facilities/{seed_data['facility'].id}/ai-forecast")
    assert res_fc.status_code == 200
    fc_data = res_fc.json()["data"]
    assert len(fc_data["forecast"]) == 12
    for pt in fc_data["forecast"]:
        assert pt["lower_band"] <= pt["predicted_occupancy"] <= pt["upper_band"]

    # Retrain hook with <500 real bookings retains synthetic model cleanly
    res_ret = await client.post(
        "/admin/ml/retrain",
        headers={"Authorization": f"Bearer {seed_data['tokens']['owner_a']}"},
    )
    assert res_ret.status_code == 200
    ret_data = res_ret.json()["data"]
    assert ret_data["retrained_on_real_data"] is False
    assert ret_data["minimum_required"] == 500
