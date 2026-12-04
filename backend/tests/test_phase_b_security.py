import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import jwt as pyjwt
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.config import settings
from app.core.security import (
    create_access_token,
    create_refresh_token,
    reset_refresh_jti_store,
)
from app.main import app
from app.models.booking import Booking
from app.models.payment import Payment
from app.models.user import User
from app.models.vehicle import Vehicle


# =============================================================================
# 1. SQL Injection & ILIKE Wildcard Inertness
# =============================================================================


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "sqli_payload",
    [
        "' OR 1=1--",
        "' UNION SELECT NULL,NULL--",
        "'; DROP TABLE bookings;--",
        "' AND pg_sleep(5)--",
        "%",
        "_lpha%",
    ],
)
async def test_sqli_and_wildcard_payloads_are_inert(client, seed_data, sqli_payload):
    with (
        patch.object(settings, "ENABLE_IOT_DEMO_PASSWORD", True),
        patch.object(settings, "ENV", "development"),
        patch.object(settings, "IOT_DEMO_PASSWORD", "1234"),
    ):
        res = await client.post(
            "/api/v1/iot/verify",
            json={"facility_name": sqli_payload, "password": "1234", "otp": "0000"},
        )
        assert res.status_code == 200
        assert res.json()["action"] == "DENY"
        assert res.json()["message"] == "Invalid Facility"

    # Also test SQLi payload in facility_id / booking_id path params
    res_fac = await client.get(f"/api/v1/facilities/{sqli_payload}")
    assert res_fac.status_code in (404, 422)


# =============================================================================
# 2. Firebase Forged Tokens, Privilege Escalation, Disabled User, Refresh Replay
# =============================================================================


@pytest.mark.asyncio
async def test_forged_jwt_and_privilege_escalation_blocked(client, db_session, seed_data):
    # Unsigned / forged JWT claiming super admin must fail Firebase verification
    forged_header = {"alg": "none", "typ": "JWT"}
    forged_payload = {
        "aud": settings.FIREBASE_PROJECT_ID,
        "iss": f"https://securetoken.google.com/{settings.FIREBASE_PROJECT_ID}",
        "sub": "attacker-uid",
        "email": "admin.parkease.ai@gmail.com",
        "exp": int((datetime.now(timezone.utc) + timedelta(hours=1)).timestamp()),
    }
    forged_tok = pyjwt.encode(forged_payload, "", algorithm="none") if False else (
        pyjwt.utils.base64url_encode(json.dumps(forged_header).encode()).decode().rstrip("=")
        + "."
        + pyjwt.utils.base64url_encode(json.dumps(forged_payload).encode()).decode().rstrip("=")
        + "."
    )

    res_forged = await client.post("/api/v1/auth/firebase-login", json={"id_token": forged_tok})
    assert res_forged.status_code == 401

    res_me_forged = await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {forged_tok}"})
    assert res_me_forged.status_code == 401

    # Even with a verified Firebase payload, new user self-assigning SUPER_ADMIN / CLIENT_ADMIN is rejected
    with patch(
        "app.services.auth_service.verify_firebase_id_token_async",
        new=AsyncMock(return_value={"uid": "new-user-1", "email": "new@example.com", "email_verified": True}),
    ):
        res_esc = await client.post(
            "/api/v1/auth/firebase-login",
            json={"id_token": "x" * 60, "role": "SUPER_ADMIN"},
        )
        assert res_esc.status_code == 403

    # Refresh token cannot be used as Bearer access token, and refresh JTI is single-use
    reset_refresh_jti_store()
    ref_tok = create_refresh_token(subject=seed_data["customer"].id)
    res_as_access = await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {ref_tok}"})
    assert res_as_access.status_code == 401

    res_ref1 = await client.post("/api/v1/auth/refresh", json={"refresh_token": ref_tok})
    assert res_ref1.status_code == 200
    res_ref2 = await client.post("/api/v1/auth/refresh", json={"refresh_token": ref_tok})
    assert res_ref2.status_code == 401

    # Disabled user blocked on protected endpoints
    disabled = User(
        id="user-disabled",
        email="disabled@example.com",
        role="CUSTOMER",
        first_name="Dis",
        last_name="Abled",
        account_status="DISABLED",
    )
    db_session.add(disabled)
    await db_session.commit()
    dis_tok = create_access_token(subject=disabled.id, claims={"role": "CUSTOMER"})
    res_dis = await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {dis_tok}"})
    assert res_dis.status_code == 403


# =============================================================================
# 3. RBAC & Cross-Tenant IDOR Protection
# =============================================================================


@pytest.mark.asyncio
async def test_cross_tenant_idor_and_unauth_admin_endpoints_blocked(client, db_session, seed_data):
    fac_a = seed_data["facility"].id
    cust_hdr = {"Authorization": f"Bearer {seed_data['tokens']['customer']}"}
    owner_b_hdr = {"Authorization": f"Bearer {seed_data['tokens']['owner_b']}"}
    owner_a_hdr = {"Authorization": f"Bearer {seed_data['tokens']['owner_a']}"}

    # Unauthenticated calls blocked
    assert (await client.post("/api/v1/facilities/", json={"name": "X", "tenantId": "tenant-a"})).status_code == 401
    assert (await client.patch(f"/api/v1/facilities/{fac_a}", json={"name": "Hacked"})).status_code == 401
    assert (await client.delete(f"/api/v1/facilities/{fac_a}")).status_code == 401
    assert (await client.get("/api/v1/tenants/")).status_code == 401
    assert (await client.get("/api/v1/users/")).status_code == 401
    assert (await client.patch(f"/api/v1/users/{seed_data['customer'].id}", json={"role": "SUPER_ADMIN"})).status_code == 401

    # Cross-tenant owner B cannot touch facility A endpoints
    assert (await client.patch(f"/api/v1/facilities/{fac_a}", json={"name": "Hack"}, headers=owner_b_hdr)).status_code == 403
    assert (await client.delete(f"/api/v1/facilities/{fac_a}", headers=owner_b_hdr)).status_code == 403
    assert (await client.get(f"/api/v1/facilities/{fac_a}/cameras/snapshot", headers=owner_b_hdr)).status_code == 403
    assert (await client.get(f"/api/v1/facilities/{fac_a}/vision/alerts", headers=owner_b_hdr)).status_code == 403
    assert (await client.get(f"/api/v1/facilities/{fac_a}/self-heal/conflicts", headers=owner_b_hdr)).status_code == 403
    assert (await client.get("/api/v1/tenants/tenant-a", headers=owner_b_hdr)).status_code == 403

    # Customer cannot access tenant/user admin endpoints
    assert (await client.get("/api/v1/users/", headers=cust_hdr)).status_code == 403
    assert (await client.get("/api/v1/bookings/tenant", headers=cust_hdr)).status_code == 403
    assert (await client.get("/api/v1/tenants/me/customers", headers=cust_hdr)).status_code == 403

    # Foreign vehicle IDOR blocked on booking creation
    other_veh = Vehicle(
        id="veh-other-owner",
        user_id=seed_data["owner_b"].id,
        license_plate="KA 01 ZZ 9999",
        type="CAR",
    )
    db_session.add(other_veh)
    await db_session.commit()
    now = datetime.now(timezone.utc)
    res_bk_idor = await client.post(
        "/api/v1/bookings/",
        headers=cust_hdr,
        json={
            "facility_id": fac_a,
            "floor_id": seed_data["floor"].id,
            "slot_id": seed_data["slot"].id,
            "vehicle_id": "veh-other-owner",
            "start_time": (now + timedelta(hours=1)).isoformat(),
            "end_time": (now + timedelta(hours=2)).isoformat(),
        },
    )
    assert res_bk_idor.status_code == 403

    # AI forecast redacts booking_id & vehicle_plate for public callers, includes for owner_a
    bk = Booking(
        id="BK_fc_redact",
        user_id=seed_data["customer"].id,
        facility_id=fac_a,
        floor_id=seed_data["floor"].id,
        slot_id=seed_data["slot"].id,
        vehicle_id=seed_data["vehicle"].id,
        vehicle_plate_snapshot=seed_data["vehicle"].license_plate,
        start_time=now - timedelta(minutes=10),
        end_time=now + timedelta(minutes=50),
        total_amount=60.0,
        status="CONFIRMED",
    )
    db_session.add(bk)
    await db_session.commit()

    pub_fc = await client.get(f"/api/v1/facilities/{fac_a}/ai-forecast")
    assert pub_fc.status_code == 200
    for item in pub_fc.json()["data"]["top_risk_slots"]:
        assert "vehicle_plate" not in item
        assert "booking_id" not in item

    own_fc = await client.get(f"/api/v1/facilities/{fac_a}/ai-forecast", headers=owner_a_hdr)
    assert own_fc.status_code == 200
    assert any(item.get("vehicle_plate") == "MH 12 AB 1234" for item in own_fc.json()["data"]["top_risk_slots"])


# =============================================================================
# 4. Strict Validation, Unpaid Confirm Block, & Razorpay Webhook Signature
# =============================================================================


@pytest.mark.asyncio
async def test_mass_assignment_rejected_and_payment_webhook_verified(client, db_session, seed_data):
    cust_hdr = {"Authorization": f"Bearer {seed_data['tokens']['customer']}"}
    now = datetime.now(timezone.utc)

    # Extra unknown field rejected by ConfigDict(extra="forbid")
    res_extra = await client.post(
        "/api/v1/bookings/",
        headers=cust_hdr,
        json={
            "facility_id": seed_data["facility"].id,
            "floor_id": seed_data["floor"].id,
            "slot_id": seed_data["slot"].id,
            "vehicle_id": seed_data["vehicle"].id,
            "start_time": (now + timedelta(hours=2)).isoformat(),
            "end_time": (now + timedelta(hours=3)).isoformat(),
            "status": "CONFIRMED",
        },
    )
    assert res_extra.status_code == 422

    # Direct /confirm without SUCCESS payment is rejected with 402
    pending_bk = Booking(
        id="BK_unpaid_confirm",
        user_id=seed_data["customer"].id,
        facility_id=seed_data["facility"].id,
        floor_id=seed_data["floor"].id,
        slot_id=seed_data["slot"].id,
        vehicle_id=seed_data["vehicle"].id,
        vehicle_plate_snapshot=seed_data["vehicle"].license_plate,
        start_time=now + timedelta(minutes=15),
        end_time=now + timedelta(minutes=75),
        total_amount=60.0,
        status="PENDING_PAYMENT",
        payment_expires_at=now + timedelta(minutes=5),
    )
    pay_row = Payment(
        id="PAY_wh_1",
        booking_id="BK_unpaid_confirm",
        user_id=seed_data["customer"].id,
        amount=60.0,
        currency="INR",
        transaction_status="PENDING",
        gateway_reference="order_wh_1",
    )
    db_session.add(pending_bk)
    db_session.add(pay_row)
    await db_session.commit()

    res_unpaid = await client.post(f"/api/v1/bookings/{pending_bk.id}/confirm", headers=cust_hdr)
    assert res_unpaid.status_code == 402

    # Webhook signature check + idempotent confirmation
    wh_body = json.dumps(
        {
            "event": "payment.captured",
            "payload": {"payment": {"entity": {"id": "pay_wh_ok_1", "order_id": "order_wh_1"}}},
        }
    ).encode("utf-8")

    with patch.object(settings, "RAZORPAY_WEBHOOK_SECRET", "wh_secret_123"):
        bad_wh = await client.post(
            "/api/v1/payments/webhook",
            content=wh_body,
            headers={"X-Razorpay-Signature": "deadbeef", "Content-Type": "application/json"},
        )
        assert bad_wh.status_code == 400

        good_sig = hmac.new(b"wh_secret_123", wh_body, hashlib.sha256).hexdigest()
        ok_wh = await client.post(
            "/api/v1/payments/webhook",
            content=wh_body,
            headers={"X-Razorpay-Signature": good_sig, "Content-Type": "application/json"},
        )
        assert ok_wh.status_code == 200
        assert ok_wh.json()["data"]["status"] == "processed"

        dup_wh = await client.post(
            "/api/v1/payments/webhook",
            content=wh_body,
            headers={"X-Razorpay-Signature": good_sig, "Content-Type": "application/json"},
        )
        assert dup_wh.status_code == 200
        assert dup_wh.json()["data"]["status"] == "already_processed"

    await db_session.refresh(pending_bk)
    assert pending_bk.status == "CONFIRMED"
    assert pending_bk.gate_otp is not None


# =============================================================================
# 5. HTTP Hardening Headers, CORS Allow-List, & TrustedHost
# =============================================================================


@pytest.mark.asyncio
async def test_http_security_headers_cors_and_trusted_host(client):
    res = await client.get("/health", headers={"Origin": "https://evil.example"})
    assert res.status_code == 200
    assert res.headers.get("x-content-type-options") == "nosniff"
    assert res.headers.get("x-frame-options") == "DENY"
    assert res.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert "frame-ancestors 'none'" in (res.headers.get("content-security-policy") or "")
    assert res.headers.get("access-control-allow-origin") is None

    res_bad_host = await client.get("/health", headers={"Host": "evil.example"})
    assert res_bad_host.status_code == 400


def test_websocket_rejects_unauthenticated_and_bad_origin():
    with TestClient(app) as tc:
        # Missing/invalid first-frame AUTH rejected with 1008
        with pytest.raises(WebSocketDisconnect) as exc_info:
            with tc.websocket_connect("/ws?facility_id=global") as ws:
                ws.send_text('{"type":"PING"}')
                ws.receive_text()
        assert exc_info.value.code == 1008

        # Untrusted Origin rejected immediately even with token
        tok = create_access_token(subject="user-cust-1", claims={"role": "CUSTOMER"})
        with pytest.raises(WebSocketDisconnect) as exc_origin:
            with tc.websocket_connect(
                f"/ws?facility_id=global&token={tok}",
                headers={"Origin": "https://evil.example"},
            ):
                pass
        assert exc_origin.value.code == 1008
