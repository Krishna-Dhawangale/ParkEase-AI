from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase
from app.core.config import settings

_connect_args = {}
_is_sqlite = settings.DATABASE_URL.startswith("sqlite")
if settings.DATABASE_URL.startswith("postgresql") and settings.DATABASE_SSL_MODE in ("require", "verify-ca", "verify-full"):
    _connect_args["ssl"] = settings.DATABASE_SSL_MODE

_engine_kwargs = {
    "echo": False,
    "future": True,
    "connect_args": _connect_args,
}
if not _is_sqlite:
    _engine_kwargs.update({
        "pool_pre_ping": True,
        "pool_size": 10,
        "max_overflow": 20,
        "pool_recycle": 1800,
    })

engine = create_async_engine(settings.DATABASE_URL, **_engine_kwargs)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)

class Base(DeclarativeBase):
    pass

async def get_db():
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
