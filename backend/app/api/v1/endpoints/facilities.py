from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List
from app.core.database import get_db
from app.repositories.facility_repository import FacilityRepository
from app.schemas.facility import FacilityResponse
from app.services.websocket_manager import manager
from sqlalchemy import select, delete
from app.models.facility import Facility, Floor
from app.models.slot import ParkingSlot
import json
import logging

from app.services.websocket_manager import manager

router = APIRouter()
logger = logging.getLogger(__name__)

@router.get("/", response_model=List[FacilityResponse])
async def get_facilities(db: AsyncSession = Depends(get_db)):
    repo = FacilityRepository(db)
    facilities = await repo.get_all_facilities()
    return facilities

@router.get("/nearby", response_model=List[FacilityResponse])
async def get_nearby(
    lat: float, 
    lng: float, 
    radius: float = 5.0, 
    db: AsyncSession = Depends(get_db)
):
    repo = FacilityRepository(db)
    facilities = await repo.get_nearby_facilities(lat, lng, radius)
    return facilities

@router.get("/{facility_id}", response_model=FacilityResponse)
async def get_facility(facility_id: str, db: AsyncSession = Depends(get_db)):
    repo = FacilityRepository(db)
    facility = await repo.get_by_id(facility_id)
    if not facility:
        raise HTTPException(status_code=404, detail="Facility not found")
    return facility

@router.post("/", response_model=FacilityResponse)
async def create_facility(facility_in: dict, db: AsyncSession = Depends(get_db)):
    from app.models.facility import Facility
    import uuid
    import datetime

    repo = FacilityRepository(db)
    
    with open("create_facility_payload.log", "a") as f:
        import json
        f.write(json.dumps(facility_in) + "\n")

    # We accept a dict here for simplicity, in a real app we'd use FacilityCreate schema
    fac_id = facility_in.get("id", str(uuid.uuid4()))
    tenant_id = facility_in.get("tenantId")
    if not tenant_id:
        raise HTTPException(status_code=400, detail="tenantId is required")

    # Determine base_price_per_hour from multiple possible sources in the payload
    price = (
        facility_in.get("base_price_per_hour")
        or facility_in.get("basePricePerHour")
        or (facility_in.get("pricing", {}) or {}).get("hourlyRate")
        or 10.0
    )

    facility = Facility(
        id=fac_id,
        tenant_id=tenant_id,
        name=facility_in.get("name"),
        description=facility_in.get("description"),
        street=facility_in.get("address"),
        city=facility_in.get("city"),
        state=facility_in.get("state"),
        zip_code=facility_in.get("pinCode"),
        latitude=float(facility_in.get("latitude", 0)) if facility_in.get("latitude") else None,
        longitude=float(facility_in.get("longitude", 0)) if facility_in.get("longitude") else None,
        capacity=facility_in.get("totalCapacity", 0),
        base_price_per_hour=float(price),
        currency=facility_in.get("currency", "INR"),
        is_active=facility_in.get("is_active", True),
        status=facility_in.get("status", "DRAFT")
    )
    created = await repo.create_facility(facility)
    await db.commit()
    await manager.broadcast_to_facility("global", {"type": "FACILITY_UPDATED"})
    return created

@router.patch("/{facility_id}", response_model=FacilityResponse)
async def update_facility(facility_id: str, data: dict, db: AsyncSession = Depends(get_db)):
    repo = FacilityRepository(db)
    facility = await repo.get_by_id(facility_id)
    if not facility:
        raise HTTPException(status_code=404, detail="Facility not found")
    
    if "status" in data:
        facility.status = data["status"]
    if "name" in data:
        facility.name = data["name"]
    if "description" in data:
        facility.description = data["description"]
    if "address" in data:
        facility.street = data["address"]
    if "street" in data:
        facility.street = data["street"]
    if "city" in data:
        facility.city = data["city"]
    if "state" in data:
        facility.state = data["state"]
    if "pinCode" in data:
        facility.zip_code = data["pinCode"]
    if "zip_code" in data:
        facility.zip_code = data["zip_code"]
    if "latitude" in data:
        facility.latitude = float(data["latitude"]) if data["latitude"] else None
    if "longitude" in data:
        facility.longitude = float(data["longitude"]) if data["longitude"] else None
    if "totalCapacity" in data:
        facility.capacity = int(data["totalCapacity"])
    if "capacity" in data:
        facility.capacity = int(data["capacity"])
    if "base_price_per_hour" in data:
        facility.base_price_per_hour = float(data["base_price_per_hour"])
    if "basePricePerHour" in data:
        facility.base_price_per_hour = float(data["basePricePerHour"])
    if "currency" in data:
        facility.currency = data["currency"]
    if "is_active" in data:
        facility.is_active = bool(data["is_active"])
    
    if "pricing" in data and isinstance(data["pricing"], dict):
        if "hourlyRate" in data["pricing"]:
            facility.base_price_per_hour = float(data["pricing"]["hourlyRate"])

    updated = await repo.update_facility(facility)
    await db.commit()
    await manager.broadcast_to_facility("global", {"type": "FACILITY_UPDATED"})
    return updated

@router.delete("/{facility_id}")
async def delete_facility(facility_id: str, db: AsyncSession = Depends(get_db)):
    repo = FacilityRepository(db)
    success = await repo.delete_facility(facility_id)
    if not success:
        raise HTTPException(status_code=404, detail="Facility not found")
    await db.commit()
    return {"message": "Facility deleted"}

@router.get("/{facility_id}/digital-twin")
async def get_digital_twin(facility_id: str, db: AsyncSession = Depends(get_db)):
    repo = FacilityRepository(db)
    facility = await repo.get_by_id(facility_id)
    if not facility:
        raise HTTPException(status_code=404, detail="Facility not found")
    return facility.draft_digital_twin_json or {}

@router.post("/{facility_id}/digital-twin")
async def save_digital_twin(facility_id: str, payload: dict, publish: bool = False, db: AsyncSession = Depends(get_db)):
    repo = FacilityRepository(db)
    facility = await repo.get_by_id(facility_id)
    if not facility:
        raise HTTPException(status_code=404, detail="Facility not found")
    
    # Save to draft
    facility.draft_digital_twin_json = payload
    await repo.update_facility(facility)
    
    # Broadcast save event to WebSocket listeners (e.g., Customer Portal)
    await manager.broadcast_to_facility("global", {
        "type": "DIGITAL_TWIN_SAVED",
        "facilityId": facility_id
    })
    
    # Sync floors and slots to PostgreSQL on EVERY save (not just publish)
    # This ensures new facilities' slots are immediately available for booking
    if "project" in payload:
        project = payload["project"]
        floors = project.get("floors", [])
        total_capacity = 0
        
        for floor_data in floors:
            # Make floor_id unique per facility to avoid PK collisions
            raw_floor_id = floor_data.get("id")
            floor_id = raw_floor_id
            if raw_floor_id and not raw_floor_id.startswith("fl_"):
                floor_id = f"fl_{facility_id[:8]}_{raw_floor_id}"
            
            floor_name = floor_data.get("name")
            level = floor_data.get("level", 1)
            objects = floor_data.get("objects", [])
            
            # Check if floor exists (try both prefixed and raw ID)
            stmt = select(Floor).where(Floor.id == floor_id, Floor.facility_id == facility_id)
            result = await db.execute(stmt)
            floor = result.scalar_one_or_none()
            
            if not floor:
                stmt2 = select(Floor).where(Floor.id == raw_floor_id, Floor.facility_id == facility_id)
                result2 = await db.execute(stmt2)
                floor = result2.scalar_one_or_none()
                if floor:
                    floor_id = raw_floor_id
            
            if not floor:
                floor = Floor(id=floor_id, facility_id=facility_id, name=floor_name, level=level)
                db.add(floor)
            else:
                floor.name = floor_name
                floor.level = level
                
            # Save non-slot objects to layout_json
            non_slot_objects = [obj for obj in objects if obj.get("layer") != "Parking Slots" and "slot" not in obj.get("type", "")]
            floor.layout_json = {"objects": non_slot_objects}
            
            # Upsert Parking Slots
            slots_data = [obj for obj in objects if obj.get("layer") == "Parking Slots" or "slot" in obj.get("type", "")]
            
            # Delete existing slots for this floor
            delete_stmt = delete(ParkingSlot).where(ParkingSlot.floor_id == floor_id)
            await db.execute(delete_stmt)
            
            floor_capacity = len(slots_data)
            total_capacity += floor_capacity
            floor.capacity = floor_capacity
            
            for slot_data in slots_data:
                raw_slot_id = slot_data.get("id")
                slot_id = raw_slot_id if raw_slot_id.startswith(f"{facility_id[:8]}_") else f"{facility_id[:8]}_{raw_slot_id}"
                slot_name = slot_data.get("text") or slot_data.get("name") or raw_slot_id[:6]
                
                slot_type = "STANDARD"
                if "ev" in slot_data.get("type", ""): slot_type = "EV"
                elif "disabled" in slot_data.get("type", ""): slot_type = "ACCESSIBLE"
                elif "vip" in slot_data.get("type", ""): slot_type = "VIP"
                elif "bike" in slot_data.get("type", ""): slot_type = "MOTORCYCLE"
                
                new_slot = ParkingSlot(
                    id=slot_id,
                    floor_id=floor_id,
                    facility_id=facility_id,
                    name=slot_name,
                    status="AVAILABLE",
                    type=slot_type,
                    price_per_hour=slot_data.get("price", facility.base_price_per_hour),
                    x=int(slot_data.get("x", 0)),
                    y=int(slot_data.get("y", 0)),
                    w=int(slot_data.get("width", 1)),
                    h=int(slot_data.get("height", 1)),
                )
                db.add(new_slot)
                
        facility.capacity = total_capacity
    
    if publish:
        await db.commit()
        await manager.broadcast_to_facility(facility_id, {"event": "DIGITAL_TWIN_PUBLISHED"})
        await manager.broadcast_to_facility("global", {"type": "FACILITY_UPDATED"})
    else:
        await db.commit()
        
    return {"status": "success", "published": publish}
