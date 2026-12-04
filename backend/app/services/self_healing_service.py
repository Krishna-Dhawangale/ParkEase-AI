"""
ParkEase AI — Engine 02 Self-Healing Slot Reallocation Service
Automatically moves affected CONFIRMED bookings from blocked slots to optimal
compatible free slots using SciPy linear_sum_assignment and deadlock-free
atomic row locking (sorted SELECT ... FOR UPDATE NOWAIT).
"""
from __future__ import annotations

import asyncio
import logging
import math
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, List, Optional, Sequence, Set, Tuple
from uuid import uuid4

import numpy as np
from fastapi import HTTPException, status
from scipy.optimize import linear_sum_assignment
from sqlalchemy import and_, select
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import ACTIVE_BOOKING_STATUSES, BookingStatus, SlotPhysicalStatus
from app.models.booking import Booking
from app.models.facility import Facility, Floor
from app.models.slot import ParkingSlot
from app.services.indoor_router import IndoorRouterService
from app.services.websocket_manager import manager

logger = logging.getLogger(__name__)

INFEASIBLE_COST = 1e9
SAME_FLOOR_PREFERENCE_PENALTY = 50.0

# Recent conflict resolution feed for /admin/ai PredictionDashboard
RECENT_CONFLICTS: Deque[Dict[str, Any]] = deque(maxlen=100)
_FACILITY_LOOP_LOCKS: Dict[Tuple[int, str], asyncio.Lock] = {}


def _get_facility_lock(facility_id: str) -> asyncio.Lock:
    loop_id = id(asyncio.get_running_loop())
    key = (loop_id, facility_id)
    lock = _FACILITY_LOOP_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _FACILITY_LOOP_LOCKS[key] = lock
    return lock


class SlotLockContentionError(Exception):
    """Raised when a target slot cannot be locked immediately via FOR UPDATE NOWAIT."""


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _norm_type(raw_type: Optional[str]) -> str:
    val = str(raw_type or "STANDARD").strip().upper()
    if "EV" in val:
        return "EV"
    if "ACCESS" in val or "DISABL" in val:
        return "ACCESSIBLE"
    if "BIKE" in val or "MOTOR" in val:
        return "MOTORCYCLE"
    if "VIP" in val:
        return "VIP"
    if "COMPACT" in val:
        return "COMPACT"
    return "STANDARD"


def type_compatibility_penalty(
    source_type: Optional[str],
    candidate_type: Optional[str],
) -> Tuple[Optional[float], bool]:
    """
    Return (penalty, is_free_upgrade).
    Returns (None, False) when the transition is strictly forbidden (infinite penalty).
    Rules:
      - EV -> EV only
      - ACCESSIBLE -> ACCESSIBLE only
      - MOTORCYCLE -> MOTORCYCLE only
      - STANDARD / COMPACT -> STANDARD, COMPACT, or VIP (free upgrade!)
      - VIP -> VIP (0.0) or STANDARD (fallback penalty 15.0)
    """
    src = _norm_type(source_type)
    dst = _norm_type(candidate_type)

    if src == "EV":
        return (0.0, False) if dst == "EV" else (None, False)
    if src == "ACCESSIBLE":
        return (0.0, False) if dst == "ACCESSIBLE" else (None, False)
    if src == "MOTORCYCLE":
        return (0.0, False) if dst == "MOTORCYCLE" else (None, False)
    if src in ("STANDARD", "COMPACT"):
        if dst == "VIP":
            return (0.0, True)
        if dst in ("STANDARD", "COMPACT"):
            return (0.0 if dst == src else 2.0, False)
        return (None, False)
    if src == "VIP":
        if dst == "VIP":
            return (0.0, False)
        if dst in ("STANDARD", "COMPACT"):
            return (15.0, False)
        return (None, False)

    return (0.0, False)


def _find_floor_exit_xy(floor: Optional[Floor]) -> Tuple[float, float]:
    if not floor or not floor.layout_json:
        return (0.0, 0.0)
    for obj in (floor.layout_json.get("objects") or []):
        otype = str(obj.get("type", "")).lower()
        if otype in ("exit-gate", "exit"):
            x = float(obj.get("x", 0) or 0) + float(obj.get("width", 0) or 0) / 2.0
            y = float(obj.get("y", 0) or 0) + float(obj.get("height", 0) or 0) / 2.0
            return (x, y)
    return (0.0, 0.0)


def solve_optimal_reallocation(
    bookings: Sequence[Dict[str, Any]],
    candidates: Sequence[Dict[str, Any]],
    weights: Tuple[float, float, float] = (1.0, 0.5, 10.0),
) -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    """
    Pure matching solver using scipy.optimize.linear_sum_assignment.

    Each item in `bookings`:
      {id, original_slot_id, original_type, floor_id, orig_x, orig_y, unavailable_candidate_ids?}
    Each item in `candidates`:
      {id, name, type, floor_id, x, y, exit_x, exit_y, congestion}

    Returns:
      assignments: {booking_id -> candidate_dict_with_cost_and_upgrade}
      unassigned_booking_ids: [booking_id, ...]
    """
    if not bookings:
        return {}, []
    if not candidates:
        return {}, [b["id"] for b in bookings]

    w1, w2, w3 = weights
    n_b = len(bookings)
    n_c = len(candidates)

    cost_matrix = np.full((n_b, n_c), INFEASIBLE_COST, dtype=float)
    meta_matrix: List[List[Optional[Dict[str, Any]]]] = [[None] * n_c for _ in range(n_b)]

    for i, b in enumerate(bookings):
        blocked_for_b = set(b.get("unavailable_candidate_ids") or set())
        for j, c in enumerate(candidates):
            if c["id"] in blocked_for_b or c["id"] == b.get("original_slot_id"):
                continue

            penalty, free_upgrade = type_compatibility_penalty(b.get("original_type"), c.get("type"))
            if penalty is None:
                continue

            dist_orig = math.hypot(
                float(c.get("x", 0)) - float(b.get("orig_x", 0)),
                float(c.get("y", 0)) - float(b.get("orig_y", 0)),
            )
            dist_exit = math.hypot(
                float(c.get("x", 0)) - float(c.get("exit_x", 0)),
                float(c.get("y", 0)) - float(c.get("exit_y", 0)),
            )
            congestion = float(c.get("congestion", 0.0) or 0.0)
            floor_penalty = 0.0 if c.get("floor_id") == b.get("floor_id") else SAME_FLOOR_PREFERENCE_PENALTY

            total_cost = w1 * dist_orig + w2 * dist_exit + w3 * congestion + penalty + floor_penalty
            cost_matrix[i, j] = total_cost
            meta_matrix[i][j] = {
                "cost": round(total_cost, 3),
                "free_upgrade": free_upgrade,
                "dist_from_original": round(dist_orig, 2),
                "dist_to_exit": round(dist_exit, 2),
            }

    row_ind, col_ind = linear_sum_assignment(cost_matrix)
    assignments: Dict[str, Dict[str, Any]] = {}
    assigned_set: Set[str] = set()

    for r, c in zip(row_ind, col_ind):
        if cost_matrix[r, c] >= INFEASIBLE_COST * 0.5 or meta_matrix[r][c] is None:
            continue
        b = bookings[r]
        cand = candidates[c]
        meta = meta_matrix[r][c]
        assignments[b["id"]] = {
            **cand,
            **meta,
        }
        assigned_set.add(b["id"])

    unassigned = [b["id"] for b in bookings if b["id"] not in assigned_set]
    return assignments, unassigned


def get_recent_conflicts(facility_id: Optional[str] = None) -> List[Dict[str, Any]]:
    items = list(RECENT_CONFLICTS)
    if facility_id:
        items = [c for c in items if c.get("facility_id") == facility_id]
    return list(reversed(items))


class SelfHealingService:
    """Orchestrates Engine 02 conflict detection, Hungarian assignment, and atomic swap."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.router = IndoorRouterService(db)

    async def _get_busy_slot_ids_for_window(
        self,
        facility_id: str,
        start_time: datetime,
        end_time: datetime,
        exclude_booking_ids: Set[str],
        now: datetime,
    ) -> Set[str]:
        active_statuses = [st.value for st in ACTIVE_BOOKING_STATUSES]
        stmt = select(Booking.slot_id).where(
            Booking.facility_id == facility_id,
            Booking.status.in_(active_statuses),
            Booking.start_time < end_time,
            Booking.end_time > start_time,
            Booking.deleted_at.is_(None),
            Booking.slot_id.isnot(None),
            ~and_(
                Booking.status == BookingStatus.PENDING_PAYMENT.value,
                Booking.payment_expires_at.isnot(None),
                Booking.payment_expires_at < now,
            ),
        )
        if exclude_booking_ids:
            stmt = stmt.where(~Booking.id.in_(list(exclude_booking_ids)))
        res = await self.db.execute(stmt)
        return {sid for sid in res.scalars().all() if sid}

    async def _lock_slots_sorted_nowait(self, slot_ids: Sequence[str]) -> Dict[str, ParkingSlot]:
        if not slot_ids:
            return {}
        ordered_ids = sorted(set(slot_ids))
        try:
            stmt = (
                select(ParkingSlot)
                .where(ParkingSlot.id.in_(ordered_ids), ParkingSlot.deleted_at.is_(None))
                .order_by(ParkingSlot.id.asc())
                .with_for_update(nowait=True)
            )
            res = await self.db.execute(stmt)
            locked = list(res.scalars().all())
            return {s.id: s for s in locked}
        except (OperationalError, DBAPIError) as exc:
            msg = str(exc).lower()
            if "lock" in msg or "nowait" in msg or "busy" in msg:
                raise SlotLockContentionError(str(exc)) from exc
            raise

    async def _record_refund_required(
        self,
        booking: Booking,
        blocked_slot_name: str,
        reason: str,
        now: datetime,
    ) -> Dict[str, Any]:
        booking.original_slot_id = booking.original_slot_id or booking.slot_id
        booking.reallocated_at = now
        booking.reallocation_reason = f"{reason}: NO_COMPATIBLE_SLOT"
        booking.reallocation_status = "REFUND_REQUIRED"
        booking.updated_at = now

        event_payload = {
            "type": "CONFLICT_RESOLVED",
            "id": f"CONF_{uuid4().hex[:10]}",
            "facility_id": booking.facility_id,
            "booking_id": booking.id,
            "slot": blocked_slot_name,
            "old_slot": blocked_slot_name,
            "new_slot": None,
            "vehicle_plate": booking.vehicle_plate_snapshot,
            "free_upgrade": False,
            "status": "REFUND_REQUIRED",
            "action": "ADMIN_ALERT_MANUAL_REFUND",
            "reason": booking.reallocation_reason,
            "timestamp": now.isoformat(),
        }
        RECENT_CONFLICTS.append(event_payload)
        return event_payload

    async def handle_blocked_slot(
        self,
        facility_id: str,
        blocked_slot_id: str,
        reason: str = "ROGUE_OCCUPANCY",
        predicted_buffer_minutes: int = 0,
        congestion_score: float = 0.0,
        excluded_slot_ids: Optional[Set[str]] = None,
        target_booking_id: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        Reallocate CONFIRMED bookings starting within 30 minutes on `blocked_slot_id`.
        Uses SciPy linear_sum_assignment + single-transaction sorted FOR UPDATE NOWAIT.
        Retries once on lock failure.
        """
        cur_now = now or datetime.now(timezone.utc)
        window_cutoff = cur_now + timedelta(minutes=30)
        initial_blocked_slot = await self.db.get(ParkingSlot, blocked_slot_id)
        if not initial_blocked_slot or initial_blocked_slot.facility_id != facility_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Blocked slot not found in facility")
        blocked_slot_name = initial_blocked_slot.name

        stmt = select(Booking).where(
            Booking.facility_id == facility_id,
            Booking.slot_id == blocked_slot_id,
            Booking.status == BookingStatus.CONFIRMED.value,
            Booking.deleted_at.is_(None),
            Booking.start_time <= window_cutoff,
            Booking.end_time > cur_now,
        )
        if target_booking_id:
            stmt = stmt.where(Booking.id == target_booking_id)

        stmt = stmt.order_by(Booking.start_time.asc())
        affected_res = await self.db.execute(stmt)
        if not list(affected_res.scalars().all()):
            return {
                "facility_id": facility_id,
                "blocked_slot_id": blocked_slot_id,
                "blocked_slot_name": blocked_slot_name,
                "reallocated": [],
                "refund_required": [],
                "message": "No CONFIRMED bookings starting within 30 minutes on this slot.",
            }

        extra_excluded = set(excluded_slot_ids or set())
        extra_excluded.add(blocked_slot_id)
        buffer_delta = timedelta(minutes=max(0, int(predicted_buffer_minutes or 0)))

        reallocated_results: List[Dict[str, Any]] = []
        refund_results: List[Dict[str, Any]] = []
        pending_ws_messages: List[Dict[str, Any]] = []

        # Per-(loop, facility) async lock serializes concurrent local/SQLite coroutines,
        # while sorted SELECT ... FOR UPDATE NOWAIT enforces cross-process locking in PostgreSQL.
        async with _get_facility_lock(facility_id):
          # Attempt atomic swap, retrying once on FOR UPDATE NOWAIT contention
          for attempt in range(2):
            try:
                blocked_slot = await self.db.get(ParkingSlot, blocked_slot_id)
                if not blocked_slot or blocked_slot.facility_id != facility_id:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Blocked slot not found in facility")

                affected_res = await self.db.execute(stmt)
                affected_bookings = list(affected_res.scalars().all())
                if not affected_bookings:
                    reallocated_results.clear()
                    refund_results.clear()
                    pending_ws_messages.clear()
                    break

                floors_res = await self.db.execute(
                    select(Floor).where(Floor.facility_id == facility_id)
                )
                floors_by_id = {f.id: f for f in floors_res.scalars().all()}
                exit_by_floor = {fid: _find_floor_exit_xy(f) for fid, f in floors_by_id.items()}

                slots_res = await self.db.execute(
                    select(ParkingSlot).where(
                        ParkingSlot.facility_id == facility_id,
                        ParkingSlot.status == SlotPhysicalStatus.AVAILABLE.value,
                        ParkingSlot.deleted_at.is_(None),
                        ~ParkingSlot.id.in_(list(extra_excluded)),
                    )
                )
                available_slots = list(slots_res.scalars().all())

                # Estimate per-floor congestion if caller didn't override
                floor_congestion: Dict[str, float] = {}
                for fid in floors_by_id:
                    floor_congestion[fid] = float(congestion_score or 0.0)

                candidate_dicts: List[Dict[str, Any]] = []
                for s in available_slots:
                    ex, ey = exit_by_floor.get(s.floor_id, (0.0, 0.0))
                    candidate_dicts.append(
                        {
                            "id": s.id,
                            "name": s.name,
                            "type": s.type,
                            "floor_id": s.floor_id,
                            "x": float(s.x or 0),
                            "y": float(s.y or 0),
                            "exit_x": ex,
                            "exit_y": ey,
                            "congestion": floor_congestion.get(s.floor_id, 0.0),
                        }
                    )

                affected_ids = {b.id for b in affected_bookings}
                booking_dicts: List[Dict[str, Any]] = []
                booking_by_id: Dict[str, Booking] = {}

                min_win_start = min(_ensure_utc(b.start_time) - buffer_delta for b in affected_bookings)
                max_win_end = max(_ensure_utc(b.end_time) + buffer_delta for b in affected_bookings)
                active_statuses = [st.value for st in ACTIVE_BOOKING_STATUSES]
                span_stmt = select(
                    Booking.id,
                    Booking.slot_id,
                    Booking.start_time,
                    Booking.end_time,
                ).where(
                    Booking.facility_id == facility_id,
                    Booking.status.in_(active_statuses),
                    Booking.start_time < max_win_end,
                    Booking.end_time > min_win_start,
                    Booking.deleted_at.is_(None),
                    Booking.slot_id.isnot(None),
                    ~and_(
                        Booking.status == BookingStatus.PENDING_PAYMENT.value,
                        Booking.payment_expires_at.isnot(None),
                        Booking.payment_expires_at < cur_now,
                    ),
                )
                if affected_ids:
                    span_stmt = span_stmt.where(~Booking.id.in_(list(affected_ids)))
                span_rows = (await self.db.execute(span_stmt)).all()

                for b in affected_bookings:
                    booking_by_id[b.id] = b
                    win_start = _ensure_utc(b.start_time) - buffer_delta
                    win_end = _ensure_utc(b.end_time) + buffer_delta
                    busy_ids = {
                        row_sid
                        for _, row_sid, row_st, row_et in span_rows
                        if row_sid
                        and _ensure_utc(row_st) < win_end
                        and _ensure_utc(row_et) > win_start
                    }
                    booking_dicts.append(
                        {
                            "id": b.id,
                            "original_slot_id": blocked_slot.id,
                            "original_type": blocked_slot.type,
                            "floor_id": blocked_slot.floor_id,
                            "orig_x": float(blocked_slot.x or 0),
                            "orig_y": float(blocked_slot.y or 0),
                            "unavailable_candidate_ids": busy_ids,
                        }
                    )

                assignments, unassigned_ids = await asyncio.to_thread(
                    solve_optimal_reallocation,
                    booking_dicts,
                    candidate_dicts,
                )

                # Single transaction: lock all target slots in ascending sorted ID order
                target_slot_ids = [info["id"] for info in assignments.values()]
                locked_slots = await self._lock_slots_sorted_nowait(target_slot_ids)

                reallocated_results.clear()
                refund_results.clear()
                pending_ws_messages.clear()

                contended_ids: Set[str] = set()
                for b_id, cand_info in assignments.items():
                    b = booking_by_id[b_id]
                    new_slot = locked_slots.get(cand_info["id"])
                    if not new_slot or new_slot.status != SlotPhysicalStatus.AVAILABLE.value:
                        contended_ids.add(cand_info["id"])
                        continue

                    win_start = _ensure_utc(b.start_time) - buffer_delta
                    win_end = _ensure_utc(b.end_time) + buffer_delta
                    busy_now = await self._get_busy_slot_ids_for_window(
                        facility_id=facility_id,
                        start_time=win_start,
                        end_time=win_end,
                        exclude_booking_ids={b.id},
                        now=cur_now,
                    )
                    if new_slot.id in busy_now:
                        contended_ids.add(new_slot.id)
                        continue

                    # Perform atomic swap (price total_amount remains unchanged)
                    b.original_slot_id = b.original_slot_id or blocked_slot.id
                    b.slot_id = new_slot.id
                    b.floor_id = new_slot.floor_id
                    b.reallocated_at = cur_now
                    b.reallocation_reason = reason
                    b.reallocation_status = "PENDING_ACCEPT"
                    b.updated_at = cur_now

                    route_info = await self.router.compute_slot_route(
                        facility_id=facility_id,
                        slot=new_slot,
                        start_time=b.start_time,
                        end_time=b.end_time,
                    )

                    reallocated_item = {
                        "booking_id": b.id,
                        "user_id": b.user_id,
                        "facility_id": facility_id,
                        "old_slot_id": blocked_slot.id,
                        "old_slot": blocked_slot.name,
                        "new_slot_id": new_slot.id,
                        "new_slot": new_slot.name,
                        "free_upgrade": bool(cand_info.get("free_upgrade", False)),
                        "total_amount": float(b.total_amount or 0.0),
                        "reallocation_status": b.reallocation_status,
                        "reason": reason,
                        "route_polyline": route_info.get("polyline", []),
                        "distance": route_info.get("distance", 0.0),
                    }
                    reallocated_results.append(reallocated_item)

                    ws_customer = {
                        "type": "BOOKING_REALLOCATED",
                        **reallocated_item,
                    }
                    ws_admin = {
                        "type": "CONFLICT_RESOLVED",
                        "id": f"CONF_{uuid4().hex[:10]}",
                        "facility_id": facility_id,
                        "booking_id": b.id,
                        "slot": blocked_slot.name,
                        "old_slot": blocked_slot.name,
                        "new_slot": new_slot.name,
                        "vehicle_plate": b.vehicle_plate_snapshot,
                        "expectedVehicle": b.vehicle_plate_snapshot,
                        "detectedVehicle": "ROGUE_BLOCK",
                        "free_upgrade": reallocated_item["free_upgrade"],
                        "status": "RESOLVED",
                        "reason": reason,
                        "distance": reallocated_item["distance"],
                        "timestamp": cur_now.isoformat(),
                    }
                    RECENT_CONFLICTS.append(ws_admin)
                    pending_ws_messages.extend([ws_customer, ws_admin])

                if contended_ids and attempt == 0:
                    await self.db.rollback()
                    extra_excluded.update(contended_ids)
                    continue

                for b_id in unassigned_ids:
                    b = booking_by_id[b_id]
                    admin_alert = await self._record_refund_required(b, blocked_slot.name, reason, cur_now)
                    refund_item = {
                        "booking_id": b.id,
                        "user_id": b.user_id,
                        "old_slot_id": blocked_slot.id,
                        "old_slot": blocked_slot.name,
                        "reallocation_status": "REFUND_REQUIRED",
                        "refund_eligible": True,
                        "refund_amount": float(b.total_amount or 0.0),
                        "reason": b.reallocation_reason,
                    }
                    refund_results.append(refund_item)
                    pending_ws_messages.append(admin_alert)

                await self.db.commit()
                break
            except SlotLockContentionError:
                await self.db.rollback()
                if attempt == 0:
                    logger.warning(f"SlotLockContention on facility={facility_id} slot={blocked_slot_id}; retrying once")
                    continue
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Target slot lock contention persisted after retry",
                )

        # Broadcast notifications after atomic commit
        for msg in pending_ws_messages:
            await manager.broadcast_to_facility(facility_id, msg)
            await manager.broadcast_to_facility("global", msg)

        return {
            "facility_id": facility_id,
            "blocked_slot_id": blocked_slot_id,
            "blocked_slot_name": blocked_slot_name,
            "reallocated": reallocated_results,
            "refund_required": refund_results,
        }

    async def accept_reallocation(self, booking_id: str, user_id: str) -> Dict[str, Any]:
        booking = await self.db.get(Booking, booking_id)
        if not booking or booking.deleted_at is not None or booking.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
        if not booking.original_slot_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Booking has not been reallocated")

        booking.reallocation_status = "ACCEPTED"
        booking.updated_at = datetime.now(timezone.utc)
        await self.db.commit()

        slot = await self.db.get(ParkingSlot, booking.slot_id) if booking.slot_id else None
        route = (
            await self.router.compute_slot_route(
                facility_id=booking.facility_id,
                slot=slot,
                start_time=booking.start_time,
                end_time=booking.end_time,
            )
            if slot
            else {"polyline": [], "distance": 0.0}
        )
        payload = {
            "booking_id": booking.id,
            "slot_id": booking.slot_id,
            "slot_name": slot.name if slot else "",
            "reallocation_status": booking.reallocation_status,
            "route_polyline": route.get("polyline", []),
            "distance": route.get("distance", 0.0),
        }
        await manager.broadcast_to_facility(
            booking.facility_id,
            {"type": "REALLOCATION_ACCEPTED", **payload},
        )
        return payload

    async def decline_reallocation(self, booking_id: str, user_id: str) -> Dict[str, Any]:
        """
        Decline current reallocated slot:
        1) Try next-best free compatible slot (excluding original_slot_id and currently declined slot_id).
        2) If none exists, mark REFUND_REQUIRED and return refund option.
        """
        booking = await self.db.get(Booking, booking_id)
        if not booking or booking.deleted_at is not None or booking.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found")
        if not booking.original_slot_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Booking has not been reallocated")

        cur_now = datetime.now(timezone.utc)
        declined_slot_id = booking.slot_id
        excluded: Set[str] = {booking.original_slot_id}
        if declined_slot_id:
            excluded.add(declined_slot_id)

        orig_slot = await self.db.get(ParkingSlot, booking.original_slot_id)
        if not orig_slot:
            orig_slot = await self.db.get(ParkingSlot, declined_slot_id) if declined_slot_id else None

        floors_res = await self.db.execute(select(Floor).where(Floor.facility_id == booking.facility_id))
        floors_by_id = {f.id: f for f in floors_res.scalars().all()}
        exit_by_floor = {fid: _find_floor_exit_xy(f) for fid, f in floors_by_id.items()}

        slots_res = await self.db.execute(
            select(ParkingSlot).where(
                ParkingSlot.facility_id == booking.facility_id,
                ParkingSlot.status == SlotPhysicalStatus.AVAILABLE.value,
                ParkingSlot.deleted_at.is_(None),
                ~ParkingSlot.id.in_(list(excluded)),
            )
        )
        available_slots = list(slots_res.scalars().all())
        busy_ids = await self._get_busy_slot_ids_for_window(
            facility_id=booking.facility_id,
            start_time=_ensure_utc(booking.start_time),
            end_time=_ensure_utc(booking.end_time),
            exclude_booking_ids={booking.id},
            now=cur_now,
        )

        candidate_dicts = [
            {
                "id": s.id,
                "name": s.name,
                "type": s.type,
                "floor_id": s.floor_id,
                "x": float(s.x or 0),
                "y": float(s.y or 0),
                "exit_x": exit_by_floor.get(s.floor_id, (0.0, 0.0))[0],
                "exit_y": exit_by_floor.get(s.floor_id, (0.0, 0.0))[1],
                "congestion": 0.0,
            }
            for s in available_slots
        ]

        booking_dict = {
            "id": booking.id,
            "original_slot_id": booking.original_slot_id,
            "original_type": orig_slot.type if orig_slot else "STANDARD",
            "floor_id": orig_slot.floor_id if orig_slot else booking.floor_id,
            "orig_x": float(orig_slot.x or 0) if orig_slot else 0.0,
            "orig_y": float(orig_slot.y or 0) if orig_slot else 0.0,
            "unavailable_candidate_ids": busy_ids | excluded,
        }

        assignments, _ = solve_optimal_reallocation([booking_dict], candidate_dicts)
        next_cand = assignments.get(booking.id)

        if next_cand:
            locked = await self._lock_slots_sorted_nowait([next_cand["id"]])
            new_slot = locked.get(next_cand["id"])
            if new_slot and new_slot.status == SlotPhysicalStatus.AVAILABLE.value:
                booking.slot_id = new_slot.id
                booking.floor_id = new_slot.floor_id
                booking.reallocated_at = cur_now
                booking.reallocation_reason = "DRIVER_DECLINED_NEXT_BEST"
                booking.reallocation_status = "PENDING_ACCEPT"
                booking.updated_at = cur_now
                await self.db.commit()

                route = await self.router.compute_slot_route(
                    facility_id=booking.facility_id,
                    slot=new_slot,
                    start_time=booking.start_time,
                    end_time=booking.end_time,
                )
                ws_msg = {
                    "type": "BOOKING_REALLOCATED",
                    "booking_id": booking.id,
                    "user_id": booking.user_id,
                    "facility_id": booking.facility_id,
                    "old_slot_id": orig_slot.id if orig_slot else declined_slot_id,
                    "old_slot": orig_slot.name if orig_slot else "",
                    "new_slot_id": new_slot.id,
                    "new_slot": new_slot.name,
                    "free_upgrade": bool(next_cand.get("free_upgrade", False)),
                    "total_amount": float(booking.total_amount or 0.0),
                    "reallocation_status": booking.reallocation_status,
                    "reason": booking.reallocation_reason,
                    "route_polyline": route.get("polyline", []),
                    "distance": route.get("distance", 0.0),
                }
                await manager.broadcast_to_facility(booking.facility_id, ws_msg)
                await manager.broadcast_to_facility("global", ws_msg)
                return {
                    "action": "REALLOCATED_NEXT_BEST",
                    "booking_id": booking.id,
                    "new_slot_id": new_slot.id,
                    "new_slot": new_slot.name,
                    "free_upgrade": ws_msg["free_upgrade"],
                    "reallocation_status": booking.reallocation_status,
                    "route_polyline": route.get("polyline", []),
                }

        # No next-best slot left -> offer refund
        booking.reallocation_status = "DECLINED"
        booking.reallocation_reason = "DRIVER_DECLINED_NO_ALTERNATIVE"
        booking.updated_at = cur_now
        admin_alert = {
            "type": "CONFLICT_RESOLVED",
            "id": f"CONF_{uuid4().hex[:10]}",
            "facility_id": booking.facility_id,
            "booking_id": booking.id,
            "slot": orig_slot.name if orig_slot else "",
            "old_slot": orig_slot.name if orig_slot else "",
            "new_slot": None,
            "vehicle_plate": booking.vehicle_plate_snapshot,
            "free_upgrade": False,
            "status": "REFUND_REQUIRED",
            "reason": booking.reallocation_reason,
            "timestamp": cur_now.isoformat(),
        }
        RECENT_CONFLICTS.append(admin_alert)
        await self.db.commit()

        await manager.broadcast_to_facility(booking.facility_id, admin_alert)
        await manager.broadcast_to_facility("global", admin_alert)

        return {
            "action": "REFUND_OFFERED",
            "booking_id": booking.id,
            "refund_eligible": True,
            "refund_amount": float(booking.total_amount or 0.0),
            "reallocation_status": booking.reallocation_status,
            "message": "No further compatible slots available. Full refund offered.",
        }
