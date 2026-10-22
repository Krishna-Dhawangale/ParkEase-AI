from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import Optional
from app.models.user import User
from app.models.booking import Booking
from app.models.facility import Facility
from sqlalchemy import func

class UserRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_all_users(self) -> list[User]:
        result = await self.db.execute(select(User))
        return result.scalars().all()

    async def get_by_id(self, user_id: str) -> Optional[User]:
        result = await self.db.execute(select(User).where(User.id == user_id))
        return result.scalars().first()

    async def get_by_email(self, email: str) -> Optional[User]:
        result = await self.db.execute(select(User).where(User.email == email))
        return result.scalars().first()

    async def create(self, user: User) -> User:
        self.db.add(user)
        await self.db.flush()
        await self.db.refresh(user)
        return user

    async def update(self, user: User) -> User:
        await self.db.flush()
        await self.db.refresh(user)
        return user

    async def delete(self, user_id: str) -> bool:
        user = await self.get_by_id(user_id)
        if user:
            await self.db.delete(user)
            await self.db.flush()
            return True
        return False

    async def get_tenant_customers(self, tenant_id: str):
        stmt = (
            select(
                User,
                func.count(Booking.id).label('total_bookings'),
                func.sum(Booking.total_amount).label('total_spent'),
                func.max(Booking.end_time).label('last_visit')
            )
            .join(Booking, User.id == Booking.user_id)
            .join(Facility, Booking.facility_id == Facility.id)
            .where(
                Facility.tenant_id == tenant_id,
                Booking.deleted_at.is_(None)
            )
            .group_by(User.id)
        )
        result = await self.db.execute(stmt)
        return result.all()

