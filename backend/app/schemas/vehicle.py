from pydantic import BaseModel
from typing import Optional
from datetime import datetime

class VehicleBase(BaseModel):
    license_plate: str
    make: Optional[str] = None
    model: Optional[str] = None
    color: Optional[str] = None
    type: str = "CAR"
    is_default: bool = False

class VehicleCreate(VehicleBase):
    pass

class VehicleUpdate(BaseModel):
    license_plate: Optional[str] = None
    make: Optional[str] = None
    model: Optional[str] = None
    color: Optional[str] = None
    type: Optional[str] = None
    is_default: Optional[bool] = None

class VehicleResponse(VehicleBase):
    id: str
    user_id: str
    created_at: datetime

    class Config:
        from_attributes = True
