import uuid
from typing import List, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.vehicle import Vehicle
from app.schemas.vehicle import VehicleCreate

class VehicleRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, vehicle_id: str) -> Optional[Vehicle]:
        result = await self.db.execute(select(Vehicle).where(Vehicle.id == vehicle_id))
        return result.scalars().first()

    async def get_all_by_user(self, user_id: str) -> List[Vehicle]:
        result = await self.db.execute(select(Vehicle).where(Vehicle.user_id == user_id))
        return list(result.scalars().all())

    async def create(self, user_id: str, data: VehicleCreate) -> Vehicle:
        # If this is set as default, we might want to unset others, but for simplicity we'll just add it
        db_vehicle = Vehicle(
            id=str(uuid.uuid4()),
            user_id=user_id,
            license_plate=data.license_plate,
            make=data.make,
            model=data.model,
            color=data.color,
            type=data.type,
            is_default=data.is_default
        )
        self.db.add(db_vehicle)
        await self.db.flush()
        return db_vehicle

    async def delete(self, vehicle_id: str) -> bool:
        vehicle = await self.get_by_id(vehicle_id)
        if vehicle:
            await self.db.delete(vehicle)
            await self.db.flush()
            return True
        return False
