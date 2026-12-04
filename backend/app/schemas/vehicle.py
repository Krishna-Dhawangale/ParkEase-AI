from pydantic import BaseModel, ConfigDict, Field
from typing import Optional
from datetime import datetime


class VehicleBase(BaseModel):
    license_plate: str = Field(..., min_length=2, max_length=32)
    make: Optional[str] = Field(default=None, max_length=64)
    model: Optional[str] = Field(default=None, max_length=64)
    color: Optional[str] = Field(default=None, max_length=32)
    type: str = Field(default="CAR", max_length=32)
    is_default: bool = False


class VehicleCreate(VehicleBase):
    model_config = ConfigDict(extra="forbid")


class VehicleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    license_plate: Optional[str] = Field(default=None, min_length=2, max_length=32)
    make: Optional[str] = Field(default=None, max_length=64)
    model: Optional[str] = Field(default=None, max_length=64)
    color: Optional[str] = Field(default=None, max_length=32)
    type: Optional[str] = Field(default=None, max_length=32)
    is_default: Optional[bool] = None

class VehicleResponse(VehicleBase):
    id: str
    user_id: str
    created_at: datetime

    class Config:
        from_attributes = True
