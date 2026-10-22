import asyncio
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text
from app.core.config import settings
from app.services.payment_service import PaymentService

async def main():
    engine = create_async_engine(settings.DATABASE_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with async_session() as session:
        service = PaymentService(session)
        try:
            order = await service.create_razorpay_order('BK_25bad6eefd4a4fed993fe4a1cd94a7bb', 'siSrAiEGkVNwT5qmyOnB0HaiKcD3')
            print("Order:", order)
        except Exception as e:
            print("Error:", repr(e))
    await engine.dispose()

asyncio.run(main())
