"""
ParkEase AI — End-to-End 5-Viewport Browser Smoke Suite
Drives headless Chromium over CDP across login, customer booking/payment/digital-twin,
client-admin dashboard/digital-twin builder, and super-admin portal flows at:
  320x700, 390x844, 768x1024, 1280x800, 1920x1080
"""
import asyncio
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import websockets

BACKEND_DIR = Path(r"d:\ParkEase AI\backend")
FRONTEND_DIR = Path(r"d:\ParkEase AI\frontend")
CHROME_EXE = os.getenv("CHROME_EXE", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
PREVIEW_PORT = 4181
PREVIEW_URL = f"http://127.0.0.1:{PREVIEW_PORT}"

sys.path.insert(0, str(BACKEND_DIR))
from app.core.security import create_access_token  # noqa: E402

VIEWPORTS = [
    (320, 700, "320w"),
    (390, 844, "390w"),
    (768, 1024, "768w"),
    (1280, 800, "1280w"),
    (1920, 1080, "1920w"),
]


def _make_auth_storage(role: str, user_id: str, email: str, tenant_id: str | None = None) -> dict:
    token = create_access_token(subject=user_id, claims={"role": role, "email": email})
    user = {
        "id": user_id,
        "email": email,
        "role": role,
        "firstName": "Smoke",
        "lastName": role.title(),
        "tenantId": tenant_id,
        "accountStatus": "ACTIVE",
        "requiresPasswordChange": False,
        "profileSetupComplete": True,
    }
    return {
        "parkease-token": token,
        "parkease-user": json.dumps(user),
    }


MOCK_FACILITIES = [
    {
        "id": "fac-smoke-1",
        "tenant_id": "tenant-smoke",
        "name": "Smoke Central Garage",
        "address": "100 Smoke Blvd",
        "city": "Bengaluru",
        "latitude": 12.9716,
        "longitude": 77.5946,
        "total_slots": 40,
        "available_slots": 25,
        "base_price_per_hour": 60,
        "status": "ACTIVE",
    }
]

MOCK_SLOTS = [
    {
        "id": "slot-a1",
        "facility_id": "fac-smoke-1",
        "name": "A1",
        "type": "STANDARD",
        "status": "AVAILABLE",
        "price_per_hour": 60,
        "floor_id": "floor-0",
        "floor_name": "Ground Level",
        "is_bookable": True,
        "x": 2,
        "y": 2,
        "w": 1,
        "h": 1,
    },
    {
        "id": "slot-a2",
        "facility_id": "fac-smoke-1",
        "name": "A2",
        "type": "STANDARD",
        "status": "OCCUPIED",
        "price_per_hour": 60,
        "floor_id": "floor-0",
        "floor_name": "Ground Level",
        "is_bookable": False,
        "x": 3,
        "y": 2,
        "w": 1,
        "h": 1,
    },
]

def _build_mock_grid() -> list[list[str]]:
    grid = [["EMPTY" for _ in range(12)] for _ in range(8)]
    grid[3] = ["ROAD" for _ in range(12)]
    grid[3][0] = "ENTRY"
    grid[3][11] = "EXIT"
    for c in range(2, 10):
        grid[2][c] = "EV" if c % 3 == 0 else "STANDARD"
        grid[4][c] = "STANDARD"
    return grid


MOCK_TWIN_PROJECT = {
    "facilityName": "Smoke Central Garage",
    "layoutV2": {
        "version": 2,
        "cols": 12,
        "rows": 8,
        "deckShape": "rectangle",
        "floorCount": 1,
        "rampStyle": "straight",
        "rampSide": "east",
        "grids": [_build_mock_grid()],
    },
}


def _mock_api_response(url: str, method: str) -> tuple[int, str]:
    if method == "OPTIONS":
        return 204, ""
    if "/digital-twin" in url:
        return 200, json.dumps(MOCK_TWIN_PROJECT)
    if "/slots" in url:
        return 200, json.dumps(MOCK_SLOTS)
    if "/facilities" in url:
        return 200, json.dumps(MOCK_FACILITIES)
    if "/bookings" in url or "/payments" in url or "/vehicles" in url or "/tenants" in url or "/users" in url or "/alerts" in url:
        return 200, json.dumps([])
    return 200, json.dumps({})


FLOW_GROUPS = [
    (
        "public_and_login",
        None,
        ["/", "/login/user", "/login/admin", "/login/owner", "/super-admin/login", "/verify/BK_smoke_missing"],
        [],
    ),
    (
        "customer_flows",
        _make_auth_storage("CUSTOMER", "smoke-cust-1", "customer.smoke@parkease.ai"),
        ["/customer/search", "/customer/digital-twin", "/customer/book", "/customer/bookings", "/customer/payments"],
        ["/customer/digital-twin"],
    ),
    (
        "admin_flows",
        _make_auth_storage("CLIENT_ADMIN", "smoke-admin-1", "admin.smoke@parkease.ai", "tenant-smoke"),
        ["/admin/dashboard", "/admin/parking", "/admin/bookings", "/admin/digital-twin"],
        [],
    ),
    (
        "super_admin_flows",
        _make_auth_storage("SUPER_ADMIN", "smoke-sa-1", "sa.smoke@parkease.ai"),
        ["/super-admin/dashboard", "/super-admin/organizations", "/super-admin/facilities"],
        [],
    ),
]


async def run_smoke() -> int:
    if not Path(CHROME_EXE).exists():
        print(f"ERROR: Chrome binary not found at {CHROME_EXE}")
        return 2

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as user_data_dir:
        preview_proc = subprocess.Popen(
            ["npx.cmd", "vite", "preview", "--host", "127.0.0.1", "--port", str(PREVIEW_PORT), "--strictPort"],
            cwd=str(FRONTEND_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        chrome_proc = subprocess.Popen(
            [
                CHROME_EXE,
                "--headless=new",
                "--use-gl=angle",
                "--use-angle=swiftshader",
                "--enable-webgl",
                "--ignore-gpu-blocklist",
                "--no-sandbox",
                "--remote-debugging-port=9231",
                f"--user-data-dir={user_data_dir}",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        try:
            ws_url = None
            for _ in range(35):
                try:
                    urllib.request.urlopen(PREVIEW_URL, timeout=1)
                    targets = json.loads(urllib.request.urlopen("http://127.0.0.1:9231/json", timeout=1).read())
                    if targets:
                        ws_url = targets[0]["webSocketDebuggerUrl"]
                        break
                except Exception:
                    time.sleep(0.4)
            if not ws_url:
                raise RuntimeError("Timed out starting vite preview / headless Chrome")

            async with websockets.connect(ws_url, max_size=4 * 1024 * 1024) as ws:
                msg_id = 0
                uncaught_errors: list[str] = []

                async def handle_event(msg: dict) -> None:
                    method_name = msg.get("method")
                    if method_name == "Runtime.exceptionThrown":
                        desc = msg.get("params", {}).get("exceptionDetails", {}).get("text", "Exception")
                        uncaught_errors.append(desc)
                    elif method_name == "Fetch.requestPaused":
                        params = msg.get("params", {})
                        req_id = params["requestId"]
                        req = params.get("request", {})
                        status, body = _mock_api_response(req.get("url", ""), req.get("method", "GET"))
                        b64_body = base64.b64encode(body.encode("utf-8")).decode("ascii")
                        msg_id_local = msg_id + 100000
                        await ws.send(
                            json.dumps(
                                {
                                    "id": msg_id_local,
                                    "method": "Fetch.fulfillRequest",
                                    "params": {
                                        "requestId": req_id,
                                        "responseCode": status,
                                        "responseHeaders": [
                                            {"name": "Content-Type", "value": "application/json"},
                                            {"name": "Access-Control-Allow-Origin", "value": "*"},
                                            {"name": "Access-Control-Allow-Headers", "value": "*"},
                                            {"name": "Access-Control-Allow-Methods", "value": "*"},
                                        ],
                                        "body": b64_body,
                                    },
                                }
                            )
                        )

                async def cdp(method: str, params: dict | None = None):
                    nonlocal msg_id
                    msg_id += 1
                    cur_id = msg_id
                    await ws.send(json.dumps({"id": cur_id, "method": method, "params": params or {}}))
                    while True:
                        raw = await ws.recv()
                        msg = json.loads(raw)
                        if msg.get("method"):
                            await handle_event(msg)
                        if msg.get("id") == cur_id:
                            return msg.get("result", {})

                async def wait_and_pump(seconds: float) -> None:
                    deadline = time.monotonic() + seconds
                    while True:
                        rem = deadline - time.monotonic()
                        if rem <= 0:
                            break
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=rem)
                            msg = json.loads(raw)
                            if msg.get("method"):
                                await handle_event(msg)
                        except asyncio.TimeoutError:
                            break

                await cdp("Page.enable")
                await cdp("Runtime.enable")
                await cdp(
                    "Fetch.enable",
                    {"patterns": [{"urlPattern": "http://localhost:8000/*"}, {"urlPattern": "http://127.0.0.1:8000/*"}]},
                )

                checked = 0
                failures: list[str] = []

                for group_name, auth_storage, routes, canvas_routes in FLOW_GROUPS:
                    await cdp("Page.navigate", {"url": f"{PREVIEW_URL}/"})
                    await wait_and_pump(0.5)
                    if auth_storage is None:
                        await cdp(
                            "Runtime.evaluate",
                            {"expression": "sessionStorage.clear(); localStorage.clear();"},
                        )
                    else:
                        tok_js = json.dumps(auth_storage["parkease-token"])
                        usr_js = json.dumps(auth_storage["parkease-user"])
                        await cdp(
                            "Runtime.evaluate",
                            {
                                "expression": f"sessionStorage.setItem('parkease-token', {tok_js}); sessionStorage.setItem('parkease-user', {usr_js});"
                            },
                        )

                    for route in routes:
                        await cdp("Page.navigate", {"url": f"{PREVIEW_URL}{route}"})
                        await wait_and_pump(1.4)
                        if route in canvas_routes:
                            for _ in range(12):
                                chk = await cdp(
                                    "Runtime.evaluate",
                                    {
                                        "expression": "document.querySelectorAll('canvas').length",
                                        "returnByValue": True,
                                    },
                                )
                                if chk.get("result", {}).get("value", 0) >= 1:
                                    break
                                await wait_and_pump(0.25)

                        for width, height, label in VIEWPORTS:
                            await cdp(
                                "Emulation.setDeviceMetricsOverride",
                                {
                                    "width": width,
                                    "height": height,
                                    "deviceScaleFactor": 1,
                                    "mobile": width < 768,
                                },
                            )
                            await wait_and_pump(0.12)
                            res = await cdp(
                                "Runtime.evaluate",
                                {
                                    "expression": """
                                    (() => {
                                      const root = document.getElementById('root');
                                      const textLen = (document.body?.innerText || '').trim().length;
                                      const canvasCount = document.querySelectorAll('canvas').length;
                                      const svgCount = document.querySelectorAll('svg').length;
                                      const videoCount = document.querySelectorAll('video').length;
                                      const inputsCount = document.querySelectorAll('input, button, select, textarea').length;
                                      return {
                                        path: window.location.pathname,
                                        sw: document.documentElement.scrollWidth,
                                        iw: window.innerWidth,
                                        hasRoot: Boolean(root && root.children.length > 0),
                                        textLen,
                                        snippet: (document.body?.innerText || '').trim().slice(0, 120),
                                        canvasCount,
                                        svgCount,
                                        videoCount,
                                        inputsCount,
                                      };
                                    })()
                                    """,
                                    "returnByValue": True,
                                },
                            )
                            val = res.get("result", {}).get("value", {})
                            checked += 1
                            if val.get("path") != route:
                                failures.append(f"[{group_name}] {route} @ {label}: unexpected redirect to {val.get('path')}")
                            has_visual = val.get("textLen", 0) > 0 or val.get("canvasCount", 0) > 0 or val.get("videoCount", 0) > 0
                            if not val.get("hasRoot") or not has_visual:
                                failures.append(f"[{group_name}] {route} @ {label}: blank root")
                            if val.get("sw", 9999) > val.get("iw", 0):
                                failures.append(
                                    f"[{group_name}] {route} @ {label}: overflow scrollWidth={val.get('sw')} > innerWidth={val.get('iw')}"
                                )
                            if route in canvas_routes and val.get("canvasCount", 0) < 1:
                                failures.append(f"[{group_name}] {route} @ {label}: expected <canvas> element (text={val.get('snippet')!r})")
                            if route == "/admin/digital-twin" and (val.get("svgCount", 0) < 1 and val.get("canvasCount", 0) < 1):
                                failures.append(f"[{group_name}] {route} @ {label}: expected <svg> or <canvas> twin builder")
                            if route == "/login/user" and val.get("inputsCount", 0) < 2:
                                failures.append(f"[{group_name}] {route} @ {label}: expected interactive login inputs")

                print(f"E2E_SMOKE CHECKED={checked} UNCAUGHT_EXCEPTIONS={len(uncaught_errors)} FAILURES={len(failures)}")
                for f in failures:
                    print("FAIL:", f)
                for e in uncaught_errors:
                    print("JS_EXC:", e)
                return 0 if not failures and not uncaught_errors else 1
        finally:
            chrome_proc.terminate()
            preview_proc.terminate()
            try:
                chrome_proc.wait(timeout=3)
            except Exception:
                chrome_proc.kill()
            try:
                preview_proc.wait(timeout=3)
            except Exception:
                preview_proc.kill()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run_smoke()))
