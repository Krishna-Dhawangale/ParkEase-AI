import os
import sys
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.dialects.postgresql import ENUM as PG_ENUM
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

# Ensure backend/ is importable
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

# Compile PostgreSQL ENUM cleanly to VARCHAR on in-memory SQLite during tests
@compiles(PG_ENUM, "sqlite")
def _compile_pg_enum_sqlite(element, compiler, **kw):
    return "VARCHAR(64)"


from app.core.database import Base, get_db  # noqa: E402
from app.core.security import create_access_token, hash_device_key  # noqa: E402
from app.api.v1.endpoints.iot import iot_ip_limiter  # noqa: E402
from app.main import app  # noqa: E402
from app.models.facility import Facility, Floor  # noqa: E402
from app.models.slot import ParkingSlot  # noqa: E402
from app.models.tenant import Tenant  # noqa: E402
from app.models.user import User  # noqa: E402
from app.models.vehicle import Vehicle  # noqa: E402


@pytest_asyncio.fixture
async def test_engine():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(test_engine):
    session_factory = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autocommit=False,
        autoflush=False,
    )
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def client(db_session):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    iot_ip_limiter.reset()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
    app.dependency_overrides.clear()
    iot_ip_limiter.reset()


@pytest_asyncio.fixture
async def seed_data(db_session: AsyncSession):
    now = datetime.now(timezone.utc)

    tenant_a = Tenant(
        id="tenant-a",
        name="Alpha Parking Corp",
        slug="alpha-parking",
        contact_email="alpha@example.com",
        contact_phone="9000000001",
    )
    tenant_b = Tenant(
        id="tenant-b",
        name="Beta Parking Corp",
        slug="beta-parking",
        contact_email="beta@example.com",
        contact_phone="9000000002",
    )

    customer = User(
        id="user-cust-1",
        email="driver@example.com",
        role="CUSTOMER",
        first_name="Ravi",
        last_name="Verma",
        phone="9876543210",
        account_status="ACTIVE",
    )
    owner_a = User(
        id="user-owner-a",
        email="owner.a@example.com",
        role="CLIENT_ADMIN",
        first_name="Owner",
        last_name="Alpha",
        tenant_id="tenant-a",
        account_status="ACTIVE",
    )
    security_a = User(
        id="user-sec-a",
        email="guard.a@example.com",
        role="SECURITY_GUARD",
        first_name="Guard",
        last_name="Alpha",
        tenant_id="tenant-a",
        account_status="ACTIVE",
    )
    owner_b = User(
        id="user-owner-b",
        email="owner.b@example.com",
        role="CLIENT_ADMIN",
        first_name="Owner",
        last_name="Beta",
        tenant_id="tenant-b",
        account_status="ACTIVE",
    )
    super_admin = User(
        id="user-sa",
        email="sa@example.com",
        role="SUPER_ADMIN",
        first_name="Super",
        last_name="Admin",
        account_status="ACTIVE",
    )

    raw_device_key = "pk_dev_test_initial_key_12345"
    facility = Facility(
        id="fac-a1",
        tenant_id="tenant-a",
        name="Alpha Hub",
        base_price_per_hour=40.0,
        currency="INR",
        status="PUBLISHED",
        device_api_key_hash=hash_device_key(raw_device_key),
    )
    floor = Floor(
        id="fl-a1",
        facility_id="fac-a1",
        name="Ground Floor",
        level=1,
        capacity=2,
    )
    slot = ParkingSlot(
        id="slot-a1",
        floor_id="fl-a1",
        facility_id="fac-a1",
        name="A-01",
        status="AVAILABLE",
        type="STANDARD",
        price_per_hour=60.0,
    )
    vehicle = Vehicle(
        id="veh-1",
        user_id="user-cust-1",
        license_plate="MH 12 AB 1234",
        make="Tata",
        model="Nexon",
        color="Blue",
        type="CAR",
        is_default=True,
    )

    db_session.add_all(
        [tenant_a, tenant_b, customer, owner_a, security_a, owner_b, super_admin, facility, floor, slot, vehicle]
    )
    await db_session.commit()

    return {
        "now": now,
        "raw_device_key": raw_device_key,
        "facility": facility,
        "floor": floor,
        "slot": slot,
        "vehicle": vehicle,
        "customer": customer,
        "owner_a": owner_a,
        "security_a": security_a,
        "owner_b": owner_b,
        "super_admin": super_admin,
        "tokens": {
            "customer": create_access_token(customer.id, claims={"role": customer.role, "email": customer.email}),
            "owner_a": create_access_token(owner_a.id, claims={"role": owner_a.role, "tenant_id": owner_a.tenant_id}),
            "security_a": create_access_token(security_a.id, claims={"role": security_a.role, "tenant_id": security_a.tenant_id}),
            "owner_b": create_access_token(owner_b.id, claims={"role": owner_b.role, "tenant_id": owner_b.tenant_id}),
            "super_admin": create_access_token(super_admin.id, claims={"role": super_admin.role}),
        },
    }
