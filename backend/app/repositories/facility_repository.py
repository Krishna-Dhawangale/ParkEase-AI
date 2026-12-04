from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from typing import Dict, List, Optional, Tuple
import math
import time
from app.core.config import settings
from app.models.facility import Facility, Floor
from app.models.slot import ParkingSlot

_CACHE_TTL_SECONDS = 5.0
_LIVE_FACILITIES_CACHE: Optional[Tuple[float, List[Facility]]] = None


def invalidate_facility_cache() -> None:
    global _LIVE_FACILITIES_CACHE
    _LIVE_FACILITIES_CACHE = None


class FacilityRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_all_facilities(self) -> List[Facility]:
        stmt = (
            select(Facility)
            .options(selectinload(Facility.floors).selectinload(Floor.slots))
            .order_by(Facility.created_at.desc())
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_live_facilities_cached(self) -> List[Facility]:
        global _LIVE_FACILITIES_CACHE
        now_mono = time.monotonic()
        if (
            not settings.DATABASE_URL.startswith("sqlite")
            and _LIVE_FACILITIES_CACHE is not None
            and (now_mono - _LIVE_FACILITIES_CACHE[0]) < _CACHE_TTL_SECONDS
        ):
            return _LIVE_FACILITIES_CACHE[1]

        stmt = (
            select(Facility)
            .where(Facility.status.in_(["LIVE", "PUBLISHED"]))
            .options(selectinload(Facility.floors).selectinload(Floor.slots))
            .order_by(Facility.created_at.desc())
        )
        result = await self.db.execute(stmt)
        rows = list(result.scalars().all())
        if not settings.DATABASE_URL.startswith("sqlite"):
            _LIVE_FACILITIES_CACHE = (now_mono, rows)
        return rows

    async def get_by_id(self, facility_id: str) -> Optional[Facility]:
        stmt = select(Facility).where(Facility.id == facility_id).options(selectinload(Facility.floors).selectinload(Floor.slots))
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def get_nearby_facilities(self, lat: float, lng: float, radius_km: float = 5.0) -> List[Facility]:
        # Bounding box calculation for initial SQL filter (guard cosine near poles)
        lat_diff = radius_km / 111.0
        cos_lat = max(0.05, abs(math.cos(math.radians(lat))))
        lng_diff = min(180.0, radius_km / (111.0 * cos_lat))

        stmt = select(Facility).where(
            Facility.status == 'LIVE',
            Facility.latitude >= lat - lat_diff,
            Facility.latitude <= lat + lat_diff,
            Facility.longitude >= lng - lng_diff,
            Facility.longitude <= lng + lng_diff
        ).options(selectinload(Facility.floors).selectinload(Floor.slots))

        result = await self.db.execute(stmt)
        facilities = result.scalars().all()

        # In-memory precise Haversine filter
        nearby = []
        for f in facilities:
            if f.latitude is not None and f.longitude is not None:
                dlat = math.radians(f.latitude - lat)
                dlng = math.radians(f.longitude - lng)
                a = math.sin(dlat/2)**2 + math.cos(math.radians(lat)) * math.cos(math.radians(f.latitude)) * math.sin(dlng/2)**2
                c = 2 * math.asin(math.sqrt(a))
                dist = 6371 * c # Earth radius in km
                if dist <= radius_km:
                    # attach distance dynamically (optional, but good if we needed it)
                    f.distance_km = dist
                    nearby.append(f)
                    
        # Sort by distance
        nearby.sort(key=lambda x: getattr(x, 'distance_km', 0))
        return nearby

    async def create_facility(self, facility: Facility) -> Facility:
        self.db.add(facility)
        await self.db.flush()
        invalidate_facility_cache()
        return await self.get_by_id(facility.id)

    async def update_facility(self, facility: Facility) -> Facility:
        await self.db.flush()
        invalidate_facility_cache()
        return await self.get_by_id(facility.id)

    async def delete_facility(self, facility_id: str) -> bool:
        facility = await self.get_by_id(facility_id)
        if facility:
            await self.db.delete(facility)
            await self.db.flush()
            return True
        return False
