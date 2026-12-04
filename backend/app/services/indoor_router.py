"""
ParkEase AI — Engine 02 Indoor A* Router
Rasterizes floors.layout_json into a weighted 2D navigation grid and computes
shortest road-only A* routes simplified via Douglas-Peucker.
"""
from __future__ import annotations

import heapq
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from fastapi import HTTPException, status
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import ACTIVE_BOOKING_STATUSES, BookingStatus
from app.models.booking import Booking
from app.models.facility import Facility, Floor
from app.models.slot import ParkingSlot

COST_ROAD = 1.0
COST_CONGESTED_AISLE = 3.5
IMPASSABLE = -1.0


def _point_line_distance(
    pt: Tuple[float, float],
    start: Tuple[float, float],
    end: Tuple[float, float],
) -> float:
    if start == end:
        return math.hypot(pt[0] - start[0], pt[1] - start[1])
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    num = abs(dy * pt[0] - dx * pt[1] + end[0] * start[1] - end[1] * start[0])
    den = math.hypot(dx, dy)
    return num / den if den > 1e-9 else 0.0


def douglas_peucker(
    points: List[Tuple[float, float]],
    epsilon: float = 2.0,
) -> List[Tuple[float, float]]:
    """Simplify a 2D polyline while preserving turns above `epsilon`."""
    if len(points) <= 2:
        return list(points)

    max_dist = -1.0
    split_idx = 0
    start = points[0]
    end = points[-1]

    for i in range(1, len(points) - 1):
        d = _point_line_distance(points[i], start, end)
        if d > max_dist:
            max_dist = d
            split_idx = i

    if max_dist > epsilon:
        left = douglas_peucker(points[: split_idx + 1], epsilon)
        right = douglas_peucker(points[split_idx:], epsilon)
        return left[:-1] + right

    return [start, end]


def polyline_length(points: Sequence[Tuple[float, float]]) -> float:
    total = 0.0
    for i in range(1, len(points)):
        total += math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1])
    return round(total, 2)


def _rect_cells(
    x: float,
    y: float,
    w: float,
    h: float,
    cell_size: float,
    cols: int,
    rows: int,
    pad: float = 0.0,
) -> List[Tuple[int, int]]:
    x1 = x - pad
    y1 = y - pad
    x2 = x + max(w, 1.0) + pad
    y2 = y + max(h, 1.0) + pad
    c1 = max(0, int(math.floor(x1 / cell_size)))
    c2 = min(cols - 1, int(math.floor(max(x1, x2 - 0.01) / cell_size)))
    r1 = max(0, int(math.floor(y1 / cell_size)))
    r2 = min(rows - 1, int(math.floor(max(y1, y2 - 0.01) / cell_size)))
    cells: List[Tuple[int, int]] = []
    for r in range(r1, r2 + 1):
        for c in range(c1, c2 + 1):
            cells.append((r, c))
    return cells


def _extract_attr(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def rasterize_floor_layout(
    layout_json: Optional[Dict[str, Any]],
    slots: Sequence[Any] = (),
    target_slot_id: Optional[str] = None,
    occupied_slot_ids: Optional[Set[str]] = None,
    congested_zones: Optional[List[Dict[str, Any]]] = None,
    cell_size: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Rasterize floors.layout_json into a 2D weighted cost grid:
      - road / walkway / ramp / gate: 1.0
      - congested aisle: 3.5
      - walls, pillars, lifts, other/occupied slots: IMPASSABLE (-1.0)
      - target slot: passable (1.0)
    """
    layout = layout_json or {}
    occupied_ids = set(occupied_slot_ids or set())

    # Format 1: Explicit 2D grid array
    if isinstance(layout.get("grid"), list) and layout["grid"]:
        raw_grid = layout["grid"]
        rows = len(raw_grid)
        cols = len(raw_grid[0]) if rows > 0 else 0
        csize = int(cell_size or layout.get("cell_size", 20))
        cost_grid: List[List[float]] = [[COST_ROAD for _ in range(cols)] for _ in range(rows)]
        entry_cell: Optional[Tuple[int, int]] = None
        target_cell: Optional[Tuple[int, int]] = None

        for r in range(rows):
            for c in range(cols):
                token = str(raw_grid[r][c] or "EMPTY").upper()
                if token in ("WALL", "PILLAR", "COLUMN", "LIFT", "STAIRS", "BLOCKED", "OCCUPIED"):
                    cost_grid[r][c] = IMPASSABLE
                elif token in ("CONGESTED", "CONGESTED_AISLE", "CONGESTED_ROAD"):
                    cost_grid[r][c] = COST_CONGESTED_AISLE
                elif token == "ENTRY":
                    cost_grid[r][c] = COST_ROAD
                    entry_cell = (r, c)
                elif token in ("ROAD", "EXIT", "RAMP", "WALKWAY"):
                    cost_grid[r][c] = COST_ROAD
                elif token == "EMPTY":
                    cost_grid[r][c] = IMPASSABLE

        # Overlay DB/layout slots onto grid
        for s in slots:
            sid = _extract_attr(s, "id")
            sc = int(_extract_attr(s, "x", 0) or 0)
            sr = int(_extract_attr(s, "y", 0) or 0)
            if 0 <= sr < rows and 0 <= sc < cols:
                if sid == target_slot_id:
                    cost_grid[sr][sc] = COST_ROAD
                    target_cell = (sr, sc)
                else:
                    cost_grid[sr][sc] = IMPASSABLE

        if entry_cell is None:
            entry_cell = (rows // 2, 0)
            if rows > 0 and cols > 0:
                cost_grid[entry_cell[0]][entry_cell[1]] = COST_ROAD

        return {
            "grid": cost_grid,
            "rows": rows,
            "cols": cols,
            "cell_size": csize,
            "width": cols * csize,
            "height": rows * csize,
            "entry_cell": entry_cell,
            "entry_xy": ((entry_cell[1] + 0.5) * csize, (entry_cell[0] + 0.5) * csize),
            "target_cell": target_cell,
            "target_xy": ((target_cell[1] + 0.5) * csize, (target_cell[0] + 0.5) * csize) if target_cell else None,
        }

    # Format 2: Canvas objects layout_json (TwinBuilderProject objects + ParkingSlot rows)
    width = float(layout.get("width", 1120) or 1120)
    height = float(layout.get("height", 820) or 820)
    csize = int(cell_size or layout.get("cell_size") or layout.get("gridSize") or 20)
    cols = max(4, int(math.ceil(width / csize)))
    rows = max(4, int(math.ceil(height / csize)))

    objects = [o for o in (layout.get("objects") or []) if not o.get("hidden")]
    road_types = {"road", "walkway", "ramp", "entry-gate", "exit-gate", "barrier", "congested", "congested-aisle", "congested-road"}
    has_roads = any(str(o.get("type", "")).lower() in road_types for o in objects)

    # When explicit roads exist, non-road void stays impassable so routes stay strictly on roads.
    default_cost = IMPASSABLE if has_roads else COST_ROAD
    cost_grid = [[default_cost for _ in range(cols)] for _ in range(rows)]

    entry_xy: Optional[Tuple[float, float]] = None
    entry_cell: Optional[Tuple[int, int]] = None

    # 1. Paint roads, congested aisles, and gates first
    for obj in objects:
        otype = str(obj.get("type", "")).lower()
        if otype not in road_types:
            continue
        ox = float(obj.get("x", 0) or 0)
        oy = float(obj.get("y", 0) or 0)
        ow = float(obj.get("width", csize) or csize)
        oh = float(obj.get("height", csize) or csize)

        is_congested = (
            bool(obj.get("congested"))
            or otype in {"congested", "congested-aisle", "congested-road"}
            or float(obj.get("congestion", 0) or 0) >= 0.6
        )
        tile_cost = COST_CONGESTED_AISLE if is_congested else COST_ROAD
        pad = min(4.0, csize * 0.2)

        for r, c in _rect_cells(ox, oy, ow, oh, csize, cols, rows, pad=pad):
            # Congested aisle wins over clean road if overlapping
            if cost_grid[r][c] == IMPASSABLE or tile_cost > cost_grid[r][c]:
                cost_grid[r][c] = tile_cost

        if otype in {"entry-gate", "barrier"} and entry_xy is None:
            entry_xy = (ox + ow / 2.0, oy + oh / 2.0)
            entry_cell = (
                max(0, min(rows - 1, int(entry_xy[1] // csize))),
                max(0, min(cols - 1, int(entry_xy[0] // csize))),
            )

    # Apply explicit congested zones if provided
    for zone in congested_zones or []:
        zx = float(zone.get("x", 0) or 0)
        zy = float(zone.get("y", 0) or 0)
        zw = float(zone.get("width", csize) or csize)
        zh = float(zone.get("height", csize) or csize)
        for r, c in _rect_cells(zx, zy, zw, zh, csize, cols, rows):
            if cost_grid[r][c] > 0:
                cost_grid[r][c] = COST_CONGESTED_AISLE

    # 2. Paint walls, pillars, and non-road obstacles AFTER roads so blockers truly block roads
    blocker_types = {"wall", "pillar", "column", "lift", "stairs", "security-cabin"}
    for obj in objects:
        otype = str(obj.get("type", "")).lower()
        if otype not in blocker_types:
            continue
        ox = float(obj.get("x", 0) or 0)
        oy = float(obj.get("y", 0) or 0)
        ow = float(obj.get("width", csize) or csize)
        oh = float(obj.get("height", csize) or csize)
        for r, c in _rect_cells(ox, oy, ow, oh, csize, cols, rows, pad=0.0):
            cost_grid[r][c] = IMPASSABLE

    # 3. Paint parking slots (all slots from layout_json + DB ParkingSlot records)
    all_slots: Dict[str, Dict[str, float]] = {}
    for obj in objects + list(layout.get("slots") or []):
        otype = str(obj.get("type", "")).lower()
        olayer = str(obj.get("layer", ""))
        if olayer == "Parking Slots" or "slot" in otype or obj.get("is_slot"):
            sid = str(obj.get("id", ""))
            if sid:
                all_slots[sid] = {
                    "id": sid,
                    "x": float(obj.get("x", 0) or 0),
                    "y": float(obj.get("y", 0) or 0),
                    "w": float(obj.get("width", obj.get("w", 40)) or 40),
                    "h": float(obj.get("height", obj.get("h", 60)) or 60),
                    "occupied": 1.0 if obj.get("status") in ("occupied", "OCCUPIED", "MAINTENANCE", "maintenance") else 0.0,
                }

    for s in slots:
        sid = str(_extract_attr(s, "id", ""))
        if not sid:
            continue
        all_slots[sid] = {
            "id": sid,
            "x": float(_extract_attr(s, "x", 0) or 0),
            "y": float(_extract_attr(s, "y", 0) or 0),
            "w": float(_extract_attr(s, "w", _extract_attr(s, "width", 40)) or 40),
            "h": float(_extract_attr(s, "h", _extract_attr(s, "height", 60)) or 60),
            "occupied": 1.0 if (sid in occupied_ids or _extract_attr(s, "status") == "MAINTENANCE") else 0.0,
        }

    target_cell: Optional[Tuple[int, int]] = None
    target_xy: Optional[Tuple[float, float]] = None

    for sid, sdata in all_slots.items():
        if target_slot_id and (sid == target_slot_id or sid.endswith(f"_{target_slot_id}")):
            tx = sdata["x"] + sdata["w"] / 2.0
            ty = sdata["y"] + sdata["h"] / 2.0
            target_xy = (tx, ty)
            target_cell = (
                max(0, min(rows - 1, int(ty // csize))),
                max(0, min(cols - 1, int(tx // csize))),
            )
            # Only open the target slot cells if not completely sealed by an overlapping wall/pillar
            for r, c in _rect_cells(sdata["x"], sdata["y"], sdata["w"], sdata["h"], csize, cols, rows, pad=2.0):
                cost_grid[r][c] = COST_ROAD
            cost_grid[target_cell[0]][target_cell[1]] = COST_ROAD
        else:
            # Other / occupied bays cannot be driven across
            for r, c in _rect_cells(sdata["x"], sdata["y"], sdata["w"], sdata["h"], csize, cols, rows, pad=0.0):
                cost_grid[r][c] = IMPASSABLE

    if entry_xy is None:
        entry_xy = (csize * 0.5, height / 2.0)
        entry_cell = (
            max(0, min(rows - 1, int(entry_xy[1] // csize))),
            max(0, min(cols - 1, int(entry_xy[0] // csize))),
        )
        if cost_grid[entry_cell[0]][entry_cell[1]] == IMPASSABLE and not has_roads:
            cost_grid[entry_cell[0]][entry_cell[1]] = COST_ROAD

    return {
        "grid": cost_grid,
        "rows": rows,
        "cols": cols,
        "cell_size": csize,
        "width": width,
        "height": height,
        "entry_cell": entry_cell,
        "entry_xy": entry_xy,
        "target_cell": target_cell,
        "target_xy": target_xy,
    }


def astar_grid(
    cost_grid: List[List[float]],
    start: Tuple[int, int],
    goal: Tuple[int, int],
) -> Tuple[Optional[List[Tuple[int, int]]], float]:
    """
    4-directional weighted A* over `cost_grid`.
    Returns (path_cells, weighted_cost), or (None, inf) if no valid route exists.
    """
    rows = len(cost_grid)
    cols = len(cost_grid[0]) if rows > 0 else 0
    if rows == 0 or cols == 0:
        return None, float("inf")

    sr, sc = start
    gr, gc = goal
    if not (0 <= sr < rows and 0 <= sc < cols and 0 <= gr < rows and 0 <= gc < cols):
        return None, float("inf")
    if cost_grid[sr][sc] < 0 or cost_grid[gr][gc] < 0:
        return None, float("inf")

    open_heap: List[Tuple[float, float, Tuple[int, int]]] = [
        (float(abs(sr - gr) + abs(sc - gc)), 0.0, start)
    ]
    came_from: Dict[Tuple[int, int], Tuple[int, int]] = {}
    g_score: Dict[Tuple[int, int], float] = {start: 0.0}
    closed: Set[Tuple[int, int]] = set()

    while open_heap:
        _, g_curr, curr = heapq.heappop(open_heap)
        if curr == goal:
            path: List[Tuple[int, int]] = []
            node: Optional[Tuple[int, int]] = goal
            while node is not None:
                path.append(node)
                node = came_from.get(node)
            path.reverse()
            return path, round(g_curr, 2)

        if curr in closed:
            continue
        closed.add(curr)

        cr, cc = curr
        for dr, dc in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            nr, nc = cr + dr, cc + dc
            if not (0 <= nr < rows and 0 <= nc < cols):
                continue
            nxt = (nr, nc)
            if nxt in closed:
                continue
            step_cost = cost_grid[nr][nc]
            if step_cost < 0:
                continue

            tentative_g = g_curr + step_cost
            if tentative_g < g_score.get(nxt, float("inf")):
                came_from[nxt] = curr
                g_score[nxt] = tentative_g
                h = float(abs(nr - gr) + abs(nc - gc))
                heapq.heappush(open_heap, (tentative_g + h, tentative_g, nxt))

    return None, float("inf")


def compute_route_from_layout(
    layout_json: Optional[Dict[str, Any]],
    slots: Sequence[Any],
    target_slot_id: str,
    occupied_slot_ids: Optional[Set[str]] = None,
    congested_zones: Optional[List[Dict[str, Any]]] = None,
    epsilon: float = 4.0,
    cell_size: Optional[int] = None,
) -> Dict[str, Any]:
    """Pure in-memory route computation from a floor layout_json + slot list."""
    raster = rasterize_floor_layout(
        layout_json=layout_json,
        slots=slots,
        target_slot_id=target_slot_id,
        occupied_slot_ids=occupied_slot_ids,
        congested_zones=congested_zones,
        cell_size=cell_size,
    )
    entry_cell = raster["entry_cell"]
    target_cell = raster["target_cell"]
    csize = raster["cell_size"]

    if entry_cell is None or target_cell is None:
        return {
            "reachable": False,
            "polyline": [],
            "distance": 0.0,
            "weighted_cost": float("inf"),
            "entry_gate": {"x": raster["entry_xy"][0], "y": raster["entry_xy"][1]},
            "target": None,
        }

    cells, weighted_cost = astar_grid(raster["grid"], entry_cell, target_cell)
    if not cells:
        return {
            "reachable": False,
            "polyline": [],
            "distance": 0.0,
            "weighted_cost": float("inf"),
            "entry_gate": {"x": raster["entry_xy"][0], "y": raster["entry_xy"][1]},
            "target": {"x": raster["target_xy"][0], "y": raster["target_xy"][1]} if raster["target_xy"] else None,
        }

    raw_points: List[Tuple[float, float]] = [
        (round((c + 0.5) * csize, 2), round((r + 0.5) * csize, 2)) for r, c in cells
    ]
    if raster["entry_xy"]:
        raw_points[0] = (round(raster["entry_xy"][0], 2), round(raster["entry_xy"][1], 2))
    if raster["target_xy"]:
        raw_points[-1] = (round(raster["target_xy"][0], 2), round(raster["target_xy"][1], 2))

    simplified = douglas_peucker(raw_points, epsilon=epsilon)
    dist = polyline_length(simplified)
    return {
        "reachable": True,
        "polyline": [{"x": round(px, 2), "y": round(py, 2)} for px, py in simplified],
        "distance": dist,
        "weighted_cost": weighted_cost,
        "entry_gate": {"x": round(raw_points[0][0], 2), "y": round(raw_points[0][1], 2)},
        "target": {"x": round(raw_points[-1][0], 2), "y": round(raw_points[-1][1], 2)},
    }


class IndoorRouterService:
    """Async service wrapper computing routes for persisted bookings and slots."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def compute_slot_route(
        self,
        facility_id: str,
        slot: ParkingSlot,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        floor = await self.db.get(Floor, slot.floor_id)
        if not floor:
            return {
                "reachable": False,
                "polyline": [],
                "distance": 0.0,
                "weighted_cost": None,
                "floor_id": slot.floor_id,
                "floor_name": "",
                "slot_id": slot.id,
                "slot_name": slot.name,
            }

        slot_stmt = select(ParkingSlot).where(
            ParkingSlot.floor_id == floor.id,
            ParkingSlot.deleted_at.is_(None),
        )
        slot_res = await self.db.execute(slot_stmt)
        floor_slots = list(slot_res.scalars().all())

        occupied_ids: Set[str] = {s.id for s in floor_slots if s.status == "MAINTENANCE" and s.id != slot.id}
        if start_time and end_time:
            active_statuses = [st.value for st in ACTIVE_BOOKING_STATUSES]
            occ_stmt = select(Booking.slot_id).where(
                Booking.facility_id == facility_id,
                Booking.floor_id == floor.id,
                Booking.status.in_(active_statuses),
                Booking.start_time < end_time,
                Booking.end_time > start_time,
                Booking.deleted_at.is_(None),
                Booking.slot_id.isnot(None),
            )
            occ_res = await self.db.execute(occ_stmt)
            for row_sid in occ_res.scalars().all():
                if row_sid and row_sid != slot.id:
                    occupied_ids.add(row_sid)

        layout_json = floor.layout_json
        if not layout_json:
            facility = await self.db.get(Facility, facility_id)
            draft = (facility.draft_digital_twin_json or {}) if facility else {}
            for fl_obj in (draft.get("project") or {}).get("floors") or []:
                if fl_obj.get("name") == floor.name or fl_obj.get("level") == floor.level:
                    layout_json = {"objects": fl_obj.get("objects") or []}
                    break

        import asyncio
        route = await asyncio.to_thread(
            compute_route_from_layout,
            layout_json=layout_json,
            slots=floor_slots,
            target_slot_id=slot.id,
            occupied_slot_ids=occupied_ids,
        )
        if not math.isfinite(route["weighted_cost"]):
            route["weighted_cost"] = None

        route.update(
            {
                "floor_id": floor.id,
                "floor_name": floor.name,
                "slot_id": slot.id,
                "slot_name": slot.name,
            }
        )
        return route

    async def compute_booking_route(self, booking_id: str, actor: Any) -> Dict[str, Any]:
        booking = await self.db.get(Booking, booking_id)
        if not booking or booking.deleted_at is not None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")

        actor_role = str(getattr(actor, "role", "") or "")
        is_owner = booking.user_id == actor.id
        is_super = actor_role == "SUPER_ADMIN"
        facility = await self.db.get(Facility, booking.facility_id)
        is_tenant_staff = (
            actor_role in {"CLIENT_OWNER", "CLIENT_ADMIN", "PARKING_MANAGER", "SECURITY_GUARD", "ATTENDANT"}
            and facility is not None
            and getattr(actor, "tenant_id", None) == facility.tenant_id
        )
        if not (is_owner or is_super or is_tenant_staff):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to view this route")

        if not booking.slot_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No slot assigned to booking")

        slot = await self.db.get(ParkingSlot, booking.slot_id)
        if not slot:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assigned slot not found")

        route = await self.compute_slot_route(
            facility_id=booking.facility_id,
            slot=slot,
            start_time=booking.start_time,
            end_time=booking.end_time,
        )
        route["booking_id"] = booking.id
        route["facility_id"] = booking.facility_id
        return route
