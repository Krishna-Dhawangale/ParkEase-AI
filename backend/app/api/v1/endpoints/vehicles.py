from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List
from app.core.database import get_db
from app.repositories.vehicle_repository import VehicleRepository
from app.schemas.vehicle import VehicleResponse, VehicleCreate
from app.api.deps import get_current_user_id

router = APIRouter()

@router.get("/", response_model=List[VehicleResponse])
async def get_my_vehicles(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    uid: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    repo = VehicleRepository(db)
    rows = await repo.get_all_by_user(uid)
    return rows[offset : offset + limit]

@router.post("/", response_model=VehicleResponse)
async def create_vehicle(
    data: VehicleCreate,
    uid: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    repo = VehicleRepository(db)
    vehicle = await repo.create(uid, data)
    await db.commit()
    return vehicle

@router.delete("/{vehicle_id}")
async def delete_vehicle(
    vehicle_id: str,
    uid: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    repo = VehicleRepository(db)
    vehicle = await repo.get_by_id(vehicle_id)
    if not vehicle:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    
    # Ensure the user owns the vehicle
    if vehicle.user_id != uid:
        raise HTTPException(status_code=403, detail="Not authorized to delete this vehicle")
        
    await repo.delete(vehicle_id)
    await db.commit()
    return {"message": "Vehicle deleted successfully"}
