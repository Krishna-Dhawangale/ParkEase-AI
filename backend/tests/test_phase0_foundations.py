import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from app.core.config import settings
from app.core.security import create_refresh_token, decode_access_token, hash_device_key
from app.main import _ttl_cleanup_loop
from app.models.booking import Booking
from app.repositories.booking_repository import BookingRepository
from app.services.pricing_service import PricingService


async def _create_booking(
    db_session,
    seed_data,
    booking_id: str = "BK_test_1",
    status: str = "CONFIRMED",
    start_offset_min: int = -10,
    end_offset_min: int = 50,
    gate_otp: str = "4321",
    payment_expires_at=None,
) -> Booking:
    now = datetime.now(timezone.utc)
    booking = Booking(
        id=booking_id,
        user_id=seed_data["customer"].id,
        facility_id=seed_data["facility"].id,
        floor_id=seed_data["floor"].id,
        slot_id=seed_data["slot"].id,
        vehicle_id=seed_data["vehicle"].id,
        vehicle_plate_snapshot=seed_data["vehicle"].license_plate,
        start_time=now + timedelta(minutes=start_offset_min),
        end_time=now + timedelta(minutes=end_offset_min),
        total_amount=60.0,
        currency="INR",
        status=status,
        qr_code_token=booking_id,
        gate_otp=gate_otp,
        payment_expires_at=payment_expires_at,
    )
    db_session.add(booking)
    await db_session.commit()
    return booking


# =============================================================================
# 0.1 Public QR Verify Redaction
# =============================================================================

@pytest.mark.asyncio
async def test_verify_qr_redacted_for_public_and_customer_and_other_tenant(client, db_session, seed_data):
    booking = await _create_booking(db_session, seed_data, booking_id="BK_qr_1")

    # 1. Unauthenticated caller -> only {valid, slot_label, start, end}
    res_pub = await client.get(f"/api/v1/bookings/verify-qr/{booking.id}")
    assert res_pub.status_code == 200
    data_pub = res_pub.json()["data"]
    assert set(data_pub.keys()) == {"valid", "slot_label", "start", "end"}
    assert data_pub["valid"] is True
    assert data_pub["slot_label"] == "A-01"
    assert "owner_phone" not in data_pub
    assert "owner_email" not in data_pub

    # 2. Customer caller -> still redacted
    res_cust = await client.get(
        f"/api/v1/bookings/verify-qr/{booking.id}",
        headers={"Authorization": f"Bearer {seed_data['tokens']['customer']}"},
    )
    assert res_cust.status_code == 200
    assert set(res_cust.json()["data"].keys()) == {"valid", "slot_label", "start", "end"}

    # 3. Owner from DIFFERENT tenant -> still redacted
    res_other = await client.get(
        f"/api/v1/bookings/verify-qr/{booking.id}",
        headers={"Authorization": f"Bearer {seed_data['tokens']['owner_b']}"},
    )
    assert res_other.status_code == 200
    assert set(res_other.json()["data"].keys()) == {"valid", "slot_label", "start", "end"}


@pytest.mark.asyncio
async def test_verify_qr_full_details_for_owner_and_security_roles(client, db_session, seed_data):
    booking = await _create_booking(db_session, seed_data, booking_id="BK_qr_2")

    for role_key in ("owner_a", "security_a", "super_admin"):
        res = await client.get(
            f"/api/v1/bookings/verify-qr/{booking.id}",
            headers={"Authorization": f"Bearer {seed_data['tokens'][role_key]}"},
        )
        assert res.status_code == 200
        data = res.json()["data"]
        assert data["valid"] is True
        assert data["owner_phone"] == "9876543210"
        assert data["owner_email"] == "driver@example.com"
        assert data["vehicle_plate"] == "MH 12 AB 1234"


# =============================================================================
# 0.2 & 0.3 IoT Device Key Auth, Key Rotation, OTP Window, Lockout & Rate Limit
# =============================================================================

@pytest.mark.asyncio
async def test_device_key_rotation_and_iot_auth(client, db_session, seed_data):
    fac_id = seed_data["facility"].id
    booking = await _create_booking(db_session, seed_data, booking_id="BK_iot_1", gate_otp="5678")

    # Customer cannot rotate device key
    res_forbidden = await client.post(
        f"/api/v1/facilities/{fac_id}/device-key",
        headers={"Authorization": f"Bearer {seed_data['tokens']['customer']}"},
    )
    assert res_forbidden.status_code == 403

    # Wrong-tenant owner cannot rotate device key
    res_other_owner = await client.post(
        f"/api/v1/facilities/{fac_id}/device-key",
        headers={"Authorization": f"Bearer {seed_data['tokens']['owner_b']}"},
    )
    assert res_other_owner.status_code == 403

    # Missing X-Device-Key with dev demo password disabled -> DENY
    with patch.object(settings, "ENABLE_IOT_DEMO_PASSWORD", False):
        res_no_key = await client.post(
            "/api/v1/iot/verify",
            json={"facility_id": fac_id, "booking_id": booking.id, "otp": "5678"},
        )
        assert res_no_key.status_code == 200
        assert res_no_key.json()["action"] == "DENY"
        assert res_no_key.json()["message"] == "Device API Key Required"

    # Rotate device key as owner_a -> returns plaintext key once & stores hash
    res_rot = await client.post(
        f"/api/v1/facilities/{fac_id}/device-key",
        headers={"Authorization": f"Bearer {seed_data['tokens']['owner_a']}"},
    )
    assert res_rot.status_code == 200
    new_key = res_rot.json()["data"]["device_api_key"]
    assert new_key != seed_data["raw_device_key"]

    await db_session.refresh(seed_data["facility"])
    assert seed_data["facility"].device_api_key_hash == hash_device_key(new_key)

    # Old key is now rejected
    res_old = await client.post(
        "/api/v1/iot/verify",
        headers={"X-Device-Key": seed_data["raw_device_key"]},
        json={"facility_id": fac_id, "booking_id": booking.id, "otp": "5678"},
    )
    assert res_old.json()["action"] == "DENY"
    assert res_old.json()["message"] == "Invalid Device Key"

    # New key + valid OTP inside booking window -> OPEN_GATE
    res_ok = await client.post(
        "/api/v1/iot/verify",
        headers={"X-Device-Key": new_key},
        json={"facility_id": fac_id, "booking_id": booking.id, "otp": "5678"},
    )
    assert res_ok.status_code == 200
    assert res_ok.json()["success"] is True
    assert res_ok.json()["action"] == "OPEN_GATE"

    await db_session.refresh(booking)
    assert booking.status == "ACTIVE"
    assert booking.check_in_time is not None


@pytest.mark.asyncio
async def test_iot_otp_window_and_lockout_and_ip_rate_limit(client, db_session, seed_data):
    fac_id = seed_data["facility"].id
    dev_key = seed_data["raw_device_key"]

    # Booking that hasn't started yet -> denied even with right OTP
    future_booking = await _create_booking(
        db_session, seed_data, booking_id="BK_future", start_offset_min=30, end_offset_min=90, gate_otp="1111"
    )
    res_early = await client.post(
        "/api/v1/iot/verify",
        headers={"X-Device-Key": dev_key},
        json={"facility_id": fac_id, "booking_id": future_booking.id, "otp": "1111"},
    )
    assert res_early.json()["action"] == "DENY"
    assert res_early.json()["message"].startswith("Starts ")

    # Active window booking: 5 wrong attempts lock for 15 minutes
    target_booking = await _create_booking(
        db_session, seed_data, booking_id="BK_lock", start_offset_min=-10, end_offset_min=50, gate_otp="9999"
    )
    for attempt in range(1, 6):
        res_bad = await client.post(
            "/api/v1/iot/verify",
            headers={"X-Device-Key": dev_key},
            json={"facility_id": fac_id, "booking_id": target_booking.id, "otp": "0000"},
        )
        assert res_bad.status_code == 200
        assert res_bad.json()["action"] == "DENY"
        if attempt < 5:
            assert res_bad.json()["message"] == "Invalid OTP"
        else:
            assert res_bad.json()["message"] == "OTP Locked"

    await db_session.refresh(target_booking)
    assert target_booking.failed_otp_attempts == 5
    assert target_booking.otp_locked_until is not None

    # Correct OTP must still be rejected while locked
    res_locked = await client.post(
        "/api/v1/iot/verify",
        headers={"X-Device-Key": dev_key},
        json={"facility_id": fac_id, "booking_id": target_booking.id, "otp": "9999"},
    )
    assert res_locked.json()["action"] == "DENY"
    assert res_locked.json()["message"] == "OTP Locked"

    # Per-IP rate limit triggers 429 once limit exceeded
    from app.api.v1.endpoints.iot import iot_ip_limiter
    iot_ip_limiter.reset()
    for _ in range(settings.IOT_RATE_LIMIT_MAX_REQUESTS):
        ok_resp = await client.post(
            "/api/v1/iot/verify",
            headers={"X-Device-Key": dev_key},
            json={"facility_id": fac_id, "booking_id": target_booking.id, "otp": "0000"},
        )
        assert ok_resp.status_code == 200

    rate_limited = await client.post(
        "/api/v1/iot/verify",
        headers={"X-Device-Key": dev_key},
        json={"facility_id": fac_id, "booking_id": target_booking.id, "otp": "0000"},
    )
    assert rate_limited.status_code == 429


# =============================================================================
# 0.4 Short Access JWT (30 min) + Refresh Token Rotation
# =============================================================================

@pytest.mark.asyncio
async def test_jwt_30_min_lifetime_and_refresh_flow(client, seed_data):
    assert settings.ACCESS_TOKEN_EXPIRE_MINUTES == 30

    refresh_tok = create_refresh_token(seed_data["customer"].id, claims={"role": "CUSTOMER"})
    # Refresh token must NOT be accepted as an access token
    assert decode_access_token(refresh_tok) is None

    res_protected = await client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {refresh_tok}"},
    )
    assert res_protected.status_code == 401

    # Exchange refresh token for fresh 30-min access + rotated refresh token
    res_refresh = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_tok})
    assert res_refresh.status_code == 200
    body = res_refresh.json()
    assert body["expires_in"] == 1800
    assert body["access_token"]
    assert body["refresh_token"]
    assert body["refresh_token"] != refresh_tok

    decoded = decode_access_token(body["access_token"])
    assert decoded["sub"] == seed_data["customer"].id
    assert decoded["type"] == "access"


# =============================================================================
# 0.5 Periodic TTL Cleanup & Graceful Shutdown
# =============================================================================

@pytest.mark.asyncio
async def test_ttl_cleanup_and_loop_cancellation(db_session, seed_data):
    now = datetime.now(timezone.utc)
    # Expired PENDING_PAYMENT hold
    expired_hold = await _create_booking(
        db_session,
        seed_data,
        booking_id="BK_ttl_exp",
        status="PENDING_PAYMENT",
        start_offset_min=10,
        end_offset_min=70,
        payment_expires_at=now - timedelta(minutes=1),
    )
    # Past CONFIRMED booking
    past_confirmed = await _create_booking(
        db_session,
        seed_data,
        booking_id="BK_past_conf",
        status="CONFIRMED",
        start_offset_min=-120,
        end_offset_min=-30,
    )

    repo = BookingRepository(db_session)
    cleaned = await repo.cleanup_stale()
    await db_session.commit()
    assert cleaned == 2

    await db_session.refresh(expired_hold)
    await db_session.refresh(past_confirmed)
    assert expired_hold.status == "CANCELLED"
    assert expired_hold.cancellation_reason == "Payment TTL expired"
    assert past_confirmed.status == "COMPLETED"

    # Loop runs periodically and cancels cleanly without hanging
    calls = 0

    async def fake_cleanup():
        nonlocal calls
        calls += 1
        return 0

    with patch("app.main.run_stale_cleanup_once", side_effect=fake_cleanup):
        task = asyncio.create_task(_ttl_cleanup_loop(0.02))
        await asyncio.sleep(0.07)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert calls >= 1


# =============================================================================
# 0.6 Exit Checkout & Overstay Billing Math
# =============================================================================

def test_overstay_fee_math():
    end = datetime(2026, 12, 3, 12, 0, 0, tzinfo=timezone.utc)

    # Within 10-min grace window -> 0 fee
    assert PricingService.calculate_overstay(end, end + timedelta(minutes=8), slot_rate=60.0) == (0, 0.0)
    assert PricingService.calculate_overstay(end, end + timedelta(minutes=10), slot_rate=60.0) == (0, 0.0)

    # 25 min past end_time -> 15 min overstay -> ceil(15/30)=1 block * 60 * 1.5 = 90.0
    assert PricingService.calculate_overstay(end, end + timedelta(minutes=25), slot_rate=60.0) == (15, 90.0)

    # 45 min past end_time -> 35 min overstay -> ceil(35/30)=2 blocks * 60 * 1.5 = 180.0
    assert PricingService.calculate_overstay(end, end + timedelta(minutes=45), slot_rate=60.0) == (35, 180.0)


@pytest.mark.asyncio
async def test_checkout_endpoint_computes_overstay_and_completes(client, db_session, seed_data):
    # Booking ended 45 minutes ago (so 35 overstay minutes beyond 10-min grace -> 2 * 60 * 1.5 = 180.0)
    overstay_booking = await _create_booking(
        db_session,
        seed_data,
        booking_id="BK_overstay",
        status="ACTIVE",
        start_offset_min=-105,
        end_offset_min=-45,
    )

    res = await client.post(
        f"/api/v1/bookings/{overstay_booking.id}/checkout",
        headers={"Authorization": f"Bearer {seed_data['tokens']['customer']}"},
    )
    assert res.status_code == 200
    data = res.json()["data"]
    assert data["status"] == "COMPLETED"
    assert data["check_out_time"] is not None
    assert data["overstay_minutes"] >= 35
    assert data["overstay_fee"] == 180.0
    assert data["payment_due"] is True

    # On-time checkout within grace period -> 0 fee, payment_due=False
    ontime_booking = await _create_booking(
        db_session,
        seed_data,
        booking_id="BK_ontime",
        status="ACTIVE",
        start_offset_min=-50,
        end_offset_min=10,
    )
    res_on = await client.post(
        f"/api/v1/bookings/{ontime_booking.id}/checkout",
        headers={"Authorization": f"Bearer {seed_data['tokens']['owner_a']}"},
    )
    assert res_on.status_code == 200
    on_data = res_on.json()["data"]
    assert on_data["status"] == "COMPLETED"
    assert on_data["overstay_minutes"] == 0
    assert on_data["overstay_fee"] == 0.0
    assert on_data["payment_due"] is False
