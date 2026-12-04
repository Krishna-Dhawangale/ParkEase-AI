from pydantic import BaseModel, ConfigDict, EmailStr, Field
from typing import Optional, List


class UserBase(BaseModel):
    email: EmailStr
    role: str = "CUSTOMER"
    sub_role: Optional[str] = Field(default=None, max_length=64)
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=100)
    profile_image: Optional[str] = Field(default=None, max_length=2048)
    phone: Optional[str] = Field(default=None, max_length=32)
    city: Optional[str] = Field(default=None, max_length=100)
    tenant_id: Optional[str] = Field(default=None, max_length=128)


class ClientAdminCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    organization_id: str = Field(..., min_length=1, max_length=128)
    password: Optional[str] = Field(default=None, min_length=8, max_length=128)
    id: Optional[str] = Field(default=None, max_length=128)


class FirebaseLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id_token: str = Field(..., min_length=20, max_length=8192)
    role: Optional[str] = Field(default=None, max_length=32)
    tenant_id: Optional[str] = Field(default=None, max_length=128)
    first_name: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=100)


class RefreshTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(..., min_length=20, max_length=4096)


class UserMeUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_name: Optional[str] = Field(default=None, max_length=100)
    firstName: Optional[str] = Field(default=None, max_length=100)
    last_name: Optional[str] = Field(default=None, max_length=100)
    lastName: Optional[str] = Field(default=None, max_length=100)
    profile_image: Optional[str] = Field(default=None, max_length=2048)
    profileImage: Optional[str] = Field(default=None, max_length=2048)
    phone: Optional[str] = Field(default=None, max_length=32)
    city: Optional[str] = Field(default=None, max_length=100)


class UserAdminUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Optional[str] = Field(default=None, pattern="^(CUSTOMER|CLIENT_OWNER|CLIENT_ADMIN|PARKING_MANAGER|SECURITY_GUARD|CASHIER|ATTENDANT|SUPER_ADMIN)$")
    tenant_id: Optional[str] = Field(default=None, max_length=128)
    account_status: Optional[str] = Field(default=None, pattern="^(ACTIVE|DISABLED|SUSPENDED)$")

class TokenResponse(BaseModel):
    access_token: str
    refresh_token: Optional[str] = None
    token_type: str = "bearer"
    expires_in: int = 1800
    user: dict

class UserResponse(UserBase):
    id: str
    is_email_verified: bool = False
    requires_password_change: bool = False
    profile_setup_complete: bool = False
    account_status: str = "ACTIVE"
    onboarding_status: str = "ACCOUNT_CREATED"
    permissions: Optional[List[str]] = []

    class Config:
        from_attributes = True
