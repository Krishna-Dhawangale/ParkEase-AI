from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from app.api.v1.endpoints.auth import auth_ip_limiter
from app.api.v1.endpoints.bookings import booking_ip_limiter
from app.api.v1.endpoints.payments import payment_ip_limiter
from app.core.config import settings
from app.core.security import create_access_token
from app.models.booking import Booking
from app.models.user import User


@pytest.mark.asyncio
async def test_auth_booking_payment_rate_limits_return_429(client, seed_data):
    cust_hdr = {"Authorization": f"Bearer {seed_data['tokens']['customer']}"}

    orig_auth_max = auth_ip_limiter.max_requests
    orig_book_max = booking_ip_limiter.max_requests
    orig_pay_max = payment_ip_limiter.max_requests
    try:
        auth_ip_limiter.reset()
        booking_ip_limiter.reset()
        payment_ip_limiter.reset()
        auth_ip_limiter.max_requests = 2
        booking_ip_limiter.max_requests = 2
        payment_ip_limiter.max_requests = 2

        # Auth limiter triggers on 3rd attempt
        for i in range(2):
            r = await client.post("/api/v1/auth/firebase-login", json={"id_token": "x" * 20})
            assert r.status_code == 401
        r_auth_429 = await client.post("/api/v1/auth/firebase-login", json={"id_token": "x" * 20})
        assert r_auth_429.status_code == 429

        # Booking limiter triggers on 3rd attempt
        now = datetime.now(timezone.utc)
        bad_booking = {
            "facility_id": seed_data["facility"].id,
            "floor_id": seed_data["floor"].id,
            "slot_id": "nonexistent-slot",
            "vehicle_id": seed_data["vehicle"].id,
            "start_time": (now + timedelta(hours=3)).isoformat(),
            "end_time": (now + timedelta(hours=4)).isoformat(),
        }
        for _ in range(2):
            await client.post("/api/v1/bookings/", headers=cust_hdr, json=bad_booking)
        r_book_429 = await client.post("/api/v1/bookings/", headers=cust_hdr, json=bad_booking)
        assert r_book_429.status_code == 429

        # Payment limiter triggers on 3rd attempt
        for _ in range(2):
            await client.post(
                "/api/v1/payments/create-order",
                headers=cust_hdr,
                json={"booking_id": "missing-booking"},
            )
        r_pay_429 = await client.post(
            "/api/v1/payments/create-order",
            headers=cust_hdr,
            json={"booking_id": "missing-booking"},
        )
        assert r_pay_429.status_code == 429
    finally:
        auth_ip_limiter.max_requests = orig_auth_max
        booking_ip_limiter.max_requests = orig_book_max
        payment_ip_limiter.max_requests = orig_pay_max
        auth_ip_limiter.reset()
        booking_ip_limiter.reset()
        payment_ip_limiter.reset()


@pytest.mark.asyncio
async def test_customer_booking_and_vehicle_idor_blocked(client, db_session, seed_data):
    now = datetime.now(timezone.utc)
    other_customer = User(
        id="user-cust-2",
        email="driver2@example.com",
        role="CUSTOMER",
        first_name="Neha",
        last_name="Patel",
        phone="9876500000",
        account_status="ACTIVE",
    )
    bk = Booking(
        id="BK_idor_target",
        user_id=seed_data["customer"].id,
        facility_id=seed_data["facility"].id,
        floor_id=seed_data["floor"].id,
        slot_id=seed_data["slot"].id,
        vehicle_id=seed_data["vehicle"].id,
        vehicle_plate_snapshot=seed_data["vehicle"].license_plate,
        start_time=now + timedelta(minutes=10),
        end_time=now + timedelta(hours=2),
        total_amount=100.0,
        status="ACTIVE",
        check_in_time=now,
    )
    db_session.add(other_customer)
    db_session.add(bk)
    await db_session.commit()

    other_tok = create_access_token(subject=other_customer.id, claims={"role": "CUSTOMER"})
    other_hdr = {"Authorization": f"Bearer {other_tok}"}

    assert (await client.get(f"/api/v1/bookings/{bk.id}", headers=other_hdr)).status_code in (403, 404)
    assert (await client.get(f"/api/v1/bookings/{bk.id}/route", headers=other_hdr)).status_code in (403, 404)
    assert (
        await client.post(
            f"/api/v1/bookings/{bk.id}/cancel",
            headers=other_hdr,
            json={"reason": "hijack"},
        )
    ).status_code in (403, 404)
    assert (await client.post(f"/api/v1/bookings/{bk.id}/checkout", headers=other_hdr)).status_code in (403, 404)
    assert (
        await client.delete(f"/api/v1/vehicles/{seed_data['vehicle'].id}", headers=other_hdr)
    ).status_code in (403, 404)


@pytest.mark.asyncio
async def test_payload_size_limit_cache_headers_and_pagination_bounds(client, seed_data):
    # Payload size limit check (413)
    with patch.object(settings, "MAX_REQUEST_BODY_BYTES", 64):
        res_413 = await client.post(
            "/api/v1/auth/firebase-login",
            json={"id_token": "x" * 120},
        )
        assert res_413.status_code == 413

    # /health DB probe + Cache-Control headers on public vs authenticated reads
    health = await client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "healthy"

    pub_fac = await client.get("/api/v1/facilities/")
    assert pub_fac.status_code == 200
    assert pub_fac.headers.get("cache-control") == "public, max-age=5"

    cust_hdr = {"Authorization": f"Bearer {seed_data['tokens']['customer']}"}
    auth_fac = await client.get("/api/v1/facilities/", headers=cust_hdr)
    assert auth_fac.status_code == 200
    assert auth_fac.headers.get("cache-control") == "private, no-store"

    nearby = await client.get("/api/v1/facilities/nearby?lat=18.52&lng=73.85&radius=10")
    assert nearby.status_code == 200
    assert nearby.headers.get("cache-control") == "public, max-age=5"

    # Pagination bounds validation
    assert (await client.get("/api/v1/facilities/?limit=0")).status_code == 422
    assert (await client.get("/api/v1/facilities/?limit=5000")).status_code == 422
    assert (await client.get("/api/v1/vehicles/?limit=999", headers=cust_hdr)).status_code == 422
