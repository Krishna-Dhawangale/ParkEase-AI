from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List
from app.core.database import get_db
from app.repositories.tenant_repository import TenantRepository
from app.schemas.tenant import TenantResponse, TenantCreate
from app.models.tenant import Tenant
from app.models.user import User
from app.api.deps import get_current_user, require_role, STAFF_ROLES
from app.repositories.user_repository import UserRepository

router = APIRouter()

@router.get("/", response_model=List[TenantResponse])
async def get_tenants(
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(require_role("SUPER_ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    repo = TenantRepository(db)
    rows = await repo.get_all_tenants()
    return rows[offset : offset + limit]

@router.get("/me/customers")
async def get_tenant_customers(
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    if str(current_user.role) not in STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Staff role required")
    if not current_user.tenant_id:
        raise HTTPException(status_code=403, detail="User is not associated with a tenant")
        
    repo = UserRepository(db)
    customers_data = await repo.get_tenant_customers(current_user.tenant_id)
    
    # Format the response
    result = []
    for user, total_bookings, total_spent, last_visit in customers_data:
        result.append({
            "id": user.id,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "email": user.email,
            "phone": user.phone,
            "total_bookings": total_bookings,
            "total_spent": float(total_spent) if total_spent else 0.0,
            "last_visit": last_visit.isoformat() if last_visit else None,
            "created_at": user.created_at.isoformat() if user.created_at else None,
            "account_status": user.account_status
        })
        
    return {"data": result[offset : offset + limit], "message": "Customers retrieved successfully"}

@router.get("/{tenant_id}", response_model=TenantResponse)
async def get_tenant(
    tenant_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if str(current_user.role) != "SUPER_ADMIN" and str(current_user.tenant_id or "") != str(tenant_id):
        raise HTTPException(status_code=403, detail="Not authorized for this organization")
    repo = TenantRepository(db)
    tenant = await repo.get_by_id(tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    return tenant

@router.post("/", response_model=TenantResponse)
async def create_tenant(
    tenant_in: TenantCreate,
    current_user: User = Depends(require_role("SUPER_ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    repo = TenantRepository(db)
    existing = await repo.get_by_id(tenant_in.id)
    if existing:
        raise HTTPException(status_code=400, detail="Tenant with this ID already exists")
    
    tenant = Tenant(**tenant_in.model_dump())
    created = await repo.create_tenant(tenant)
    await db.commit()
    return created

@router.delete("/{tenant_id}")
async def delete_tenant(
    tenant_id: str,
    current_user: User = Depends(require_role("SUPER_ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    repo = TenantRepository(db)
    success = await repo.delete_tenant(tenant_id)
    if not success:
        raise HTTPException(status_code=404, detail="Tenant not found")
    await db.commit()
    return {"message": "Tenant deleted"}
