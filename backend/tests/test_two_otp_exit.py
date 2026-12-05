from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from app.core.security import decode_access_token
from app.models.booking import Booking
from app.repositories.booking_repository import BookingRepository


async def _seed_booking(
    db_session,
    seed_data,
    booking_id: str,
    status: str = "CONFIRMED",
    start_offset_min: int = -10,
    end_offset_min: int = 50,
    gate_otp: str = "2468",
    exit_otp: str | None = None,
    check_in_offset_min: int | None = None,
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
        exit_otp=exit_otp,
        check_in_time=(now + timedelta(minutes=check_in_offset_min)) if check_in_offset_min is not None else None,
    )
    db_session.add(booking)
    await db_session.commit()
    return booking


@pytest.mark.asyncio
async def test_two_otp_on_time_entry_and_exit_flow(client, db_session, seed_data):
    fac_id = seed_data["facility"].id
    dev_key = seed_data["raw_device_key"]

    booking = await _seed_booking(
        db_session,
        seed_data,
        booking_id="BK_two_ontime",
        status="CONFIRMED",
        start_offset_min=-10,
        end_offset_min=50,
        gate_otp="3579",
    )

    # Before entry, exit_otp must NOT be revealed
    res_before = await client.get(
        f"/api/v1/bookings/{booking.id}",
        headers={"Authorization": f"Bearer {seed_data['tokens']['customer']}"},
    )
    assert res_before.status_code == 200
    assert res_before.json()["data"]["exit_otp"] is None

    # 1. Shared keypad Entry OTP -> opens gate, marks ACTIVE, generates distinct exit_otp
    res_entry = await client.post(
        "/api/v1/iot/verify",
        headers={"X-Device-Key": dev_key},
        json={"facility_id": fac_id, "otp": "3579"},
    )
    assert res_entry.status_code == 200
    assert res_entry.json()["success"] is True
    assert res_entry.json()["action"] == "OPEN_GATE"
    assert res_entry.json()["mode"] == "ENTRY"

    await db_session.refresh(booking)
    assert booking.status == "ACTIVE"
    assert booking.check_in_time is not None
    assert booking.exit_otp is not None
    assert booking.exit_otp != "3579"

    # Re-entering Entry OTP must fail with OTP Already Used
    res_reuse_entry = await client.post(
        "/api/v1/iot/verify",
        headers={"X-Device-Key": dev_key},
        json={"facility_id": fac_id, "otp": "3579"},
    )
    assert res_reuse_entry.json()["action"] == "DENY"
    assert res_reuse_entry.json()["message"] == "OTP Already Used"

    # Customer API now reveals exit_otp
    res_after = await client.get(
        f"/api/v1/bookings/{booking.id}",
        headers={"Authorization": f"Bearer {seed_data['tokens']['customer']}"},
    )
    assert res_after.json()["data"]["exit_otp"] == booking.exit_otp

    # 2. Shared keypad Exit OTP on time -> no extra charges, OPEN_GATE, COMPLETED
    res_exit = await client.post(
        "/api/v1/iot/verify",
        headers={"X-Device-Key": dev_key},
        json={"facility_id": fac_id, "otp": booking.exit_otp},
    )
    assert res_exit.status_code == 200
    body = res_exit.json()
    assert body["success"] is True
    assert body["action"] == "OPEN_GATE"
    assert body["mode"] == "EXIT"
    assert body["overstay_fee"] == 0.0
    assert body["payment_due"] is False

    await db_session.refresh(booking)
    assert booking.status == "COMPLETED"
    assert booking.check_out_time is not None

    # Exit OTP is single-use
    res_reuse_exit = await client.post(
        "/api/v1/iot/verify",
        headers={"X-Device-Key": dev_key},
        json={"facility_id": fac_id, "otp": booking.exit_otp},
    )
    assert res_reuse_exit.json()["action"] == "DENY"
    assert res_reuse_exit.json()["message"] == "OTP Already Used"


@pytest.mark.asyncio
async def test_two_otp_overstay_blocks_gate_until_paid_then_opens(client, db_session, seed_data):
    fac_id = seed_data["facility"].id
    dev_key = seed_data["raw_device_key"]

    # Checked in 90 min ago, slot ended 25 min ago -> 15 min past 10-min grace -> 1 * 60 * 1.5 = 90 INR due
    booking = await _seed_booking(
        db_session,
        seed_data,
        booking_id="BK_two_overstay",
        status="ACTIVE",
        start_offset_min=-90,
        end_offset_min=-25,
        gate_otp="1212",
        exit_otp="8989",
        check_in_offset_min=-88,
    )

    # 1. Typing Exit OTP while overstay charges unpaid -> gate DENIED with fee
    res_deny = await client.post(
        "/api/v1/iot/verify",
        headers={"X-Device-Key": dev_key},
        json={"facility_id": fac_id, "otp": "8989"},
    )
    assert res_deny.status_code == 200
    deny_data = res_deny.json()
    assert deny_data["success"] is False
    assert deny_data["action"] == "DENY"
    assert deny_data["mode"] == "EXIT"
    assert deny_data["payment_due"] is True
    assert deny_data["overstay_fee"] == 90.0
    assert deny_data["message"] == "Pay Rs.90"

    await db_session.refresh(booking)
    assert booking.status == "OVERSTAYING"
    assert booking.check_out_time is None
    assert booking.payment_due is True

    # 2. Pay extra charges via Razorpay overstay flow
    with patch("app.services.payment_service.client", None):
        res_order = await client.post(
            "/api/v1/payments/overstay/create-order",
            headers={"Authorization": f"Bearer {seed_data['tokens']['customer']}"},
            json={"booking_id": booking.id},
        )
        assert res_order.status_code == 200
        order_data = res_order.json()["data"]
        assert order_data["amount"] == 9000  # 90 INR in paise

        res_verify = await client.post(
            "/api/v1/payments/overstay/verify",
            headers={"Authorization": f"Bearer {seed_data['tokens']['customer']}"},
            json={
                "razorpay_payment_id": "mock_ovr_pay_123",
                "razorpay_order_id": order_data["order_id"],
                "razorpay_signature": "mock_sig",
            },
        )
        assert res_verify.status_code == 200
        assert res_verify.json()["data"]["payment_due"] is False
        assert res_verify.json()["data"]["overstay_paid_amount"] == 90.0

    # 3. Re-enter Exit OTP at gate -> now gate OPENS and booking completes
    res_open = await client.post(
        "/api/v1/iot/verify",
        headers={"X-Device-Key": dev_key},
        json={"facility_id": fac_id, "otp": "8989"},
    )
    assert res_open.status_code == 200
    open_data = res_open.json()
    assert open_data["success"] is True
    assert open_data["action"] == "OPEN_GATE"
    assert open_data["mode"] == "EXIT"
    assert open_data["payment_due"] is False

    await db_session.refresh(booking)
    assert booking.status == "COMPLETED"
    assert booking.check_out_time is not None


@pytest.mark.asyncio
async def test_cleanup_marks_checked_in_active_overstayers_and_admin_override(client, db_session, seed_data):
    booking = await _seed_booking(
        db_session,
        seed_data,
        booking_id="BK_two_cleanup_ovr",
        status="ACTIVE",
        start_offset_min=-100,
        end_offset_min=-45,
        gate_otp="4141",
        exit_otp="5252",
        check_in_offset_min=-95,
    )

    repo = BookingRepository(db_session)
    await repo.cleanup_stale()
    await db_session.commit()
    await db_session.refresh(booking)

    assert booking.status == "OVERSTAYING"
    assert booking.overstay_minutes >= 35
    assert booking.overstay_fee == 180.0
    assert booking.payment_due is True

    # Customer cannot invoke admin override
    res_forbid = await client.post(
        f"/api/v1/bookings/{booking.id}/admin-override-exit",
        headers={"Authorization": f"Bearer {seed_data['tokens']['customer']}"},
    )
    assert res_forbid.status_code == 403

    # Facility owner can override lost phone & settle gate cash
    res_override = await client.post(
        f"/api/v1/bookings/{booking.id}/admin-override-exit",
        headers={"Authorization": f"Bearer {seed_data['tokens']['owner_a']}"},
    )
    assert res_override.status_code == 200
    data = res_override.json()["data"]
    assert data["status"] == "COMPLETED"
    assert data["payment_due"] is False
    assert data["check_out_time"] is not None
