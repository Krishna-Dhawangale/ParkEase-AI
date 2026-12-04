from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List
from app.core.database import get_db
from app.repositories.user_repository import UserRepository
from app.schemas.user import UserResponse, ClientAdminCreateRequest, UserMeUpdateRequest, UserAdminUpdateRequest
from app.api.deps import get_current_user_id, require_role

router = APIRouter()

@router.get("/", response_model=List[UserResponse])
async def get_users(
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user = Depends(require_role("SUPER_ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    repo = UserRepository(db)
    rows = await repo.get_all_users()
    return rows[offset : offset + limit]

@router.get("/me", response_model=UserResponse)
async def get_me(
    uid: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    repo = UserRepository(db)
    user = await repo.get_by_id(uid)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user

@router.patch("/me", response_model=UserResponse)
async def update_me(
    payload: UserMeUpdateRequest,
    uid: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db)
):
    repo = UserRepository(db)
    user = await repo.get_by_id(uid)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    data = payload.model_dump(exclude_unset=True)
    if "first_name" in data or "firstName" in data:
        val = data.get("first_name") if "first_name" in data else data.get("firstName")
        if val is not None:
            user.first_name = str(val).strip()
    if "last_name" in data or "lastName" in data:
        val = data.get("last_name") if "last_name" in data else data.get("lastName")
        if val is not None:
            user.last_name = str(val).strip()
    if "profile_image" in data or "profileImage" in data:
        img_val = data.get("profile_image") if "profile_image" in data else data.get("profileImage")
        if isinstance(img_val, str) and img_val.strip():
            trimmed = img_val.strip()
            if not (trimmed.startswith("https://") or trimmed.startswith("http://") or trimmed.startswith("/")):
                raise HTTPException(status_code=422, detail="Invalid profile image URL scheme")
            user.profile_image = trimmed
        else:
            user.profile_image = None
    for field in ["phone", "city"]:
        if field in data:
            setattr(user, field, data[field])

    await db.commit()
    await db.refresh(user)
    return user

@router.patch("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: str,
    payload: UserAdminUpdateRequest,
    current_user = Depends(require_role("SUPER_ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    repo = UserRepository(db)
    user = await repo.get_by_id(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    data = payload.model_dump(exclude_unset=True)
    if "role" in data and data["role"] is not None:
        user.role = data["role"]
    if "tenant_id" in data:
        user.tenant_id = data["tenant_id"]
    if "account_status" in data and data["account_status"] is not None:
        user.account_status = data["account_status"]
    
    await db.commit()
    await db.refresh(user)
    return user

@router.post("/client-admin")
async def create_client_admin(
    payload: ClientAdminCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user = Depends(require_role("SUPER_ADMIN"))
):
    from app.services.user_service import UserService
    service = UserService(db)
    
    import secrets
    import string
    password = payload.password
    if not password:
        password = ''.join(secrets.choice(string.ascii_letters + string.digits) for i in range(10)) + "!2a"
        
    user = await service.create_client_admin(
        email=payload.email,
        password=password,
        first_name=payload.first_name,
        last_name=payload.last_name,
        tenant_id=payload.organization_id,
        firebase_uid=payload.id
    )
    await db.commit()
    
    from app.schemas.user import UserResponse
    user_response = UserResponse.model_validate(user).model_dump()
    return {"user": user_response, "temporary_password": password}

@router.post("/me/password-changed")
async def password_changed(
    uid: str = Depends(get_current_user_id), # Wait, we need get_current_user from dependencies
    db: AsyncSession = Depends(get_db)
):
    repo = UserRepository(db)
    user = await repo.get_by_id(uid)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    user.requires_password_change = False
    await db.commit()
    return {"message": "Password changed successfully"}

