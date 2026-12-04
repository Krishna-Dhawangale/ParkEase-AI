from pydantic import BaseModel, ConfigDict, EmailStr, Field
from typing import Optional, Any, Dict
from datetime import datetime


class TenantBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=150)
    slug: str = Field(..., min_length=1, max_length=120)
    status: str = Field(default="ACTIVE", max_length=32)
    plan: str = Field(default="BASIC", max_length=32)
    type: Optional[str] = Field(default=None, max_length=64)
    contact_person: Optional[str] = Field(default=None, max_length=120)
    contact_email: EmailStr
    contact_phone: str = Field(..., min_length=5, max_length=32)
    address_json: Optional[Dict[str, Any]] = None
    gst_number: Optional[str] = Field(default=None, max_length=32)
    website: Optional[str] = Field(default=None, max_length=255)
    is_onboarded: bool = False


class TenantCreate(TenantBase):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., min_length=1, max_length=128)

class TenantResponse(TenantBase):
    id: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True
