"""
ParkEase AI — Phase 3 Offline SimPy Parking Facility Simulator

Replays Poisson arrivals (weekday & weekend hourly profiles), lognormal stay
durations, and Phase 2 Engine 03 overstays through a multi-floor facility built
from `floors.layout_json`, comparing Policies A/B/C/D and pluggable PricingPolicies.

Reuses the real production Engine 02 (`solve_optimal_reallocation`,
`compute_route_from_layout`) and Engine 03 (`generate_synthetic_bookings`,
`load_or_train_artifact`, `FEATURE_COLS`, `FACILITY_TYPE_MAP`, `SLOT_TYPE_MAP`)
modules without duplicating algorithm logic.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import simpy

from app.ml.overstay_forecaster import (
    FACILITY_TYPE_MAP,
    FEATURE_COLS,
    SLOT_TYPE_MAP,
    generate_synthetic_bookings,
    load_or_train_artifact,
)
from app.services.indoor_router import compute_route_from_layout
from app.services.self_healing_service import solve_optimal_reallocation
from app.sim.pricing_policy import FixedPricingPolicy, PricingPolicy


@dataclass(frozen=True)
class PolicyConfig:
    code: str
    name: str
    use_buffer: bool
    use_healing: bool


POLICIES: Dict[str, PolicyConfig] = {
    "A": PolicyConfig(code="A", name="A: Baseline (No Buffer, No Healing)", use_buffer=False, use_healing=False),
    "B": PolicyConfig(code="B", name="B: Buffer Only (Engine 03)", use_buffer=True, use_healing=False),
    "C": PolicyConfig(code="C", name="C: Healing Only (Engine 02)", use_buffer=False, use_healing=True),
    "D": PolicyConfig(code="D", name="D: Buffer + Healing (Full AI)", use_buffer=True, use_healing=True),
}

# Hourly Poisson arrival rates (vehicles/hour) for a 24-bay 2-floor facility
WEEKDAY_HOURLY_RATES: List[float] = [
    0.8, 0.5, 0.4, 0.4, 0.6, 1.2, 2.5, 4.5,
    7.2, 9.5, 9.8, 8.6, 8.2, 7.5, 6.8, 6.4,
    7.6, 9.8, 10.4, 8.8, 6.5, 4.2, 2.4, 1.3,
]

WEEKEND_HOURLY_RATES: List[float] = [
    1.1, 0.7, 0.5, 0.5, 0.6, 1.0, 1.8, 3.0,
    5.2, 7.6, 9.4, 10.8, 11.4, 11.0, 10.2, 9.6,
    10.4, 11.2, 11.5, 10.2, 7.8, 5.1, 3.0, 1.6,
]


def build_sample_facility_floors() -> List[Dict[str, Any]]:
    """
    Construct a representative 2-floor facility (24 bays total: 12 per floor)
    with full `floors.layout_json` geometry (entry gate, exit gate, roads).
    """
    floors: List[Dict[str, Any]] = []
    for level in (1, 2):
        floor_id = f"fl_sim_{level}"
        layout_json = {
            "width": 640,
            "height": 260,
            "cell_size": 20,
            "objects": [
                {"id": f"gate_in_{level}", "type": "entry-gate", "x": 0, "y": 100, "width": 40, "height": 60},
                {"id": f"road_main_{level}", "type": "road", "x": 40, "y": 100, "width": 560, "height": 60},
                {"id": f"gate_out_{level}", "type": "exit-gate", "x": 600, "y": 100, "width": 40, "height": 60},
            ],
        }
        slots: List[Dict[str, Any]] = []
        row_prefix = "A" if level == 1 else "B"
        # Top row (6 slots) + Bottom row (6 slots)
        types_top = ["VIP", "EV", "STANDARD", "STANDARD", "STANDARD", "ACCESSIBLE"]
        types_bot = ["STANDARD", "EV", "STANDARD", "STANDARD", "VIP", "STANDARD"]
        for idx, stype in enumerate(types_top):
            sx = 80 + idx * 80
            sy = 40
            price = 60.0 if stype == "VIP" else 50.0 if stype == "EV" else 40.0
            slots.append(
                {
                    "id": f"s_{level}_t_{idx}",
                    "name": f"{row_prefix}{idx + 1}",
                    "floor_id": floor_id,
                    "type": stype,
                    "price_per_hour": price,
                    "x": sx,
                    "y": sy,
                    "w": 60,
                    "h": 60,
                }
            )
        for idx, stype in enumerate(types_bot):
            sx = 80 + idx * 80
            sy = 160
            price = 60.0 if stype == "VIP" else 50.0 if stype == "EV" else 40.0
            slots.append(
                {
                    "id": f"s_{level}_b_{idx}",
                    "name": f"{row_prefix}{idx + 7}",
                    "floor_id": floor_id,
                    "type": stype,
                    "price_per_hour": price,
                    "x": sx,
                    "y": sy,
                    "w": 60,
                    "h": 60,
                }
            )
        floors.append(
            {
                "id": floor_id,
                "name": f"Floor {level}",
                "level": level,
                "layout_json": layout_json,
                "slots": slots,
            }
        )
    return floors


def _compute_slot_distances_from_layout(floors: List[Dict[str, Any]]) -> Dict[str, Dict[str, float]]:
    """Precompute A* entry distance and Euclidean exit distance from each floor's layout_json."""
    info: Dict[str, Dict[str, float]] = {}
    for fl in floors:
        layout_json = fl.get("layout_json") or {}
        slots = fl.get("slots") or []
        exit_x, exit_y = 600.0, 130.0
        for obj in (layout_json.get("objects") or []):
            if str(obj.get("type", "")).lower() in ("exit-gate", "exit"):
                exit_x = float(obj.get("x", 0) or 0) + float(obj.get("width", 0) or 0) / 2.0
                exit_y = float(obj.get("y", 0) or 0) + float(obj.get("height", 0) or 0) / 2.0
                break

        for s in slots:
            route = compute_route_from_layout(
                layout_json=layout_json,
                slots=slots,
                target_slot_id=s["id"],
            )
            sx = float(s.get("x", 0)) + float(s.get("w", 40)) / 2.0
            sy = float(s.get("y", 0)) + float(s.get("h", 60)) / 2.0
            dist_exit = math.hypot(sx - exit_x, sy - exit_y)
            route_dist = float(route.get("distance") or dist_exit)
            info[s["id"]] = {
                "route_distance": route_dist,
                "dist_to_exit": dist_exit,
                "exit_x": exit_x,
                "exit_y": exit_y,
            }
    return info


def _generate_inhomogeneous_poisson_arrivals(
    rng: np.random.Generator,
    days: int,
    demand_scale: float = 1.0,
) -> List[Tuple[float, int, int, int]]:
    """
    Generate sorted arrival timestamps (minutes from t=0) via hourly piecewise-constant
    Poisson interarrivals with weekday & weekend hourly profiles.
    Returns list of (arrival_min, day_idx, hour_of_day, is_weekend).
    """
    arrivals: List[Tuple[float, int, int, int]] = []
    for day in range(days):
        dow = day % 7
        is_weekend = 1 if dow >= 5 else 0
        rates = WEEKEND_HOURLY_RATES if is_weekend else WEEKDAY_HOURLY_RATES
        for hour in range(24):
            lam = max(0.05, rates[hour] * demand_scale)
            t_in_hour = 0.0
            while True:
                inter_min = float(rng.exponential(scale=60.0 / lam))
                t_in_hour += inter_min
                if t_in_hour >= 60.0:
                    break
                arrivals.append((day * 1440.0 + hour * 60.0 + t_in_hour, day, hour, is_weekend))
    return arrivals


def run_single_simulation(
    policy_code: str,
    seed: int = 42,
    days: int = 30,
    facility_type: str = "mall",
    demand_scale: float = 1.0,
    floors: Optional[List[Dict[str, Any]]] = None,
    pricing_policy: Optional[PricingPolicy] = None,
    artifact: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Execute one deterministic SimPy discrete-event replication for `policy_code` ('A'|'B'|'C'|'D')
    with fixed `seed`. Identical inputs + seed ALWAYS produce identical outputs.
    """
    policy = POLICIES[policy_code.upper()]
    pricer = pricing_policy or FixedPricingPolicy()
    rng = np.random.Generator(np.random.PCG64(seed))
    sim_floors = floors if floors is not None else build_sample_facility_floors()
    forecaster_art = artifact if artifact is not None else load_or_train_artifact()

    all_slots: List[Dict[str, Any]] = []
    floor_slot_counts: Dict[str, int] = {}
    for fl in sim_floors:
        fid = fl["id"]
        fl_slots = fl.get("slots") or []
        floor_slot_counts[fid] = max(1, len(fl_slots))
        for s in fl_slots:
            all_slots.append({**s, "floor_id": fid})

    total_slots = max(1, len(all_slots))
    dist_map = _compute_slot_distances_from_layout(sim_floors)

    # 1. Sample Poisson arrivals, lognormal durations, and Phase 2 Engine 03 overstays
    raw_arrivals = _generate_inhomogeneous_poisson_arrivals(rng, days=days, demand_scale=demand_scale)
    n_arr = len(raw_arrivals)
    if n_arr == 0:
        return {
            "policy": policy.code,
            "seed": seed,
            "days": days,
            "total_requests": 0,
            "accepted_bookings": 0,
            "rejected_due_to_buffer": 0,
            "buffer_rejection_rate": 0.0,
            "no_park_events": 0,
            "no_park_rate": 0.0,
            "healed_bookings": 0,
            "avg_extra_walk": 0.0,
            "utilization": 0.0,
            "revenue": 0.0,
            "floor_occupancy_variance": 0.0,
        }

    # Lognormal booked durations (median ~95 min, clamped 45..300 min)
    durations = np.clip(np.round(rng.lognormal(mean=4.55, sigma=0.45, size=n_arr) / 15.0) * 15.0, 45.0, 300.0)
    lead_times = np.clip(rng.exponential(scale=120.0, size=n_arr), 15.0, 1440.0)
    user_rates = np.clip(rng.beta(1.5, 5.2, size=n_arr), 0.0, 1.0)
    req_types = rng.choice(
        ["STANDARD", "EV", "VIP", "ACCESSIBLE"],
        size=n_arr,
        p=[0.66, 0.14, 0.12, 0.08],
    )

    # Draw actual overstays directly from Phase 2 Engine 03 generator (split by peak & weekend)
    synth_pool = generate_synthetic_bookings(n_rows=max(5500, n_arr * 2), seed=seed + 10007)
    fac_mask = synth_pool["facility_type_label"] == facility_type
    if not fac_mask.any():
        fac_mask = np.ones(len(synth_pool), dtype=bool)
    pool_sub = synth_pool[fac_mask]

    pool_buckets: Dict[Tuple[int, int], np.ndarray] = {}
    for w in (0, 1):
        for p in (0, 1):
            vals = pool_sub[(pool_sub["is_weekend"] == w) & (pool_sub["is_peak"] == p)]["overstay_minutes"].values
            if len(vals) == 0:
                vals = pool_sub["overstay_minutes"].values
            pool_buckets[(w, p)] = vals

    # Batch-score Engine 03 conformal upper bounds & buffer minutes for all arrivals
    fac_code = float(FACILITY_TYPE_MAP.get(facility_type, 0))
    feat_rows = []
    actual_overstays = np.zeros(n_arr, dtype=float)
    for i, (arr_min, day_idx, hour, is_wknd) in enumerate(raw_arrivals):
        is_pk = 1 if ((9 <= hour <= 11) or (17 <= hour <= 21)) else 0
        bucket = pool_buckets[(is_wknd, is_pk)]
        actual_overstays[i] = float(bucket[int(rng.integers(0, len(bucket)))])

        dow = day_idx % 7
        stype = str(req_types[i])
        feat_rows.append(
            [
                float(hour),
                float(dow),
                float(is_wknd),
                fac_code,
                float(durations[i]),
                float(lead_times[i]),
                float(SLOT_TYPE_MAP.get(stype, 0)),
                80.0,
                float(user_rates[i]),
                float(is_pk),
            ]
        )

    X_arr = pd.DataFrame(feat_rows, columns=FEATURE_COLS)
    q_hats = np.maximum(0.0, forecaster_art["regressor"].predict(X_arr))
    uppers = np.maximum(0.0, q_hats + float(forecaster_art["conformal_c"]))
    pred_buffers = np.clip(np.round(uppers), 0, 30).astype(int)

    # 2. SimPy Discrete-Event Simulation
    env = simpy.Environment()
    horizon_min = float(days * 1440)

    # Per-slot state:
    # - reserved_intervals: list of (booking_id, start, end, buffer_after_end)
    # - physically_busy_until: float simulation timestamp when current vehicle vacates
    slot_reservations: Dict[str, List[Tuple[int, float, float, float]]] = {s["id"]: [] for s in all_slots}
    physically_busy_until: Dict[str, float] = {s["id"]: -1.0 for s in all_slots}
    occupied_slot_minutes: Dict[str, float] = {s["id"]: 0.0 for s in all_slots}
    floor_variances: List[float] = []

    metrics = {
        "total_requests": n_arr,
        "accepted_bookings": 0,
        "rejected_due_to_buffer": 0,
        "no_park_events": 0,
        "healed_bookings": 0,
        "extra_walk_total": 0.0,
        "revenue": 0.0,
    }

    def release_vehicle(slot_id: str, stay_minutes: float):
        yield env.timeout(stay_minutes)

    def handle_arrival(
        req_idx: int,
        start_t: float,
        end_t: float,
        actual_overstay: float,
        req_type: str,
        assigned_slot: Dict[str, Any],
        quoted_revenue: float,
    ):
        yield env.timeout(max(0.0, start_t - env.now))

        sid = assigned_slot["id"]
        is_blocked = physically_busy_until[sid] > env.now + 1e-6

        final_slot = assigned_slot
        if is_blocked:
            if not policy.use_healing:
                metrics["no_park_events"] += 1
                return

            # Call real Engine 02 solve_optimal_reallocation over currently free & unreserved slots
            candidates = []
            for cand in all_slots:
                cid = cand["id"]
                if cid == sid or physically_busy_until[cid] > env.now + 1e-6:
                    continue
                # Ensure candidate is not already reserved by another incoming booking in [start_t, end_t)
                has_res = any(rs < end_t and re > start_t for _, rs, re, _ in slot_reservations[cid])
                if has_res:
                    continue
                dinfo = dist_map[cid]
                candidates.append(
                    {
                        "id": cid,
                        "name": cand["name"],
                        "type": cand["type"],
                        "floor_id": cand["floor_id"],
                        "x": float(cand["x"]),
                        "y": float(cand["y"]),
                        "exit_x": dinfo["exit_x"],
                        "exit_y": dinfo["exit_y"],
                        "congestion": 0.0,
                    }
                )

            bk_payload = [
                {
                    "id": f"sim_bk_{req_idx}",
                    "original_slot_id": sid,
                    "original_type": assigned_slot["type"],
                    "floor_id": assigned_slot["floor_id"],
                    "orig_x": float(assigned_slot["x"]),
                    "orig_y": float(assigned_slot["y"]),
                    "unavailable_candidate_ids": set(),
                }
            ]
            assignments, _ = solve_optimal_reallocation(bk_payload, candidates)
            chosen = assignments.get(f"sim_bk_{req_idx}")
            if not chosen:
                metrics["no_park_events"] += 1
                return

            metrics["healed_bookings"] += 1
            new_cid = chosen["id"]
            orig_walk = dist_map[sid]["route_distance"]
            new_walk = dist_map[new_cid]["route_distance"]
            metrics["extra_walk_total"] += abs(new_walk - orig_walk) * 0.45  # convert px to meters
            final_slot = next(s for s in all_slots if s["id"] == new_cid)

        # Vehicle parks cleanly on final_slot
        final_sid = final_slot["id"]
        actual_depart = max(end_t, end_t + actual_overstay)
        stay_dur = max(15.0, min(horizon_min - env.now, actual_depart - env.now))
        physically_busy_until[final_sid] = max(physically_busy_until[final_sid], env.now + stay_dur)
        occupied_slot_minutes[final_sid] += stay_dur
        metrics["revenue"] += quoted_revenue

        cur_occ = sum(1 for v in physically_busy_until.values() if v > env.now + 1e-6) / total_slots
        pricer.observe_outcome(final_sid, cur_occ, quoted_revenue)
        env.process(release_vehicle(final_sid, stay_dur))

    # Reserve slots in chronological request order (`req_time = max(0, start_t - lead_time)`)
    request_order = sorted(
        range(n_arr),
        key=lambda i: max(0.0, raw_arrivals[i][0] - float(lead_times[i])),
    )

    for idx in request_order:
        start_t = float(raw_arrivals[idx][0])
        if start_t >= horizon_min - 60.0:
            continue
        dur = float(durations[idx])
        end_t = start_t + dur
        req_type = str(req_types[idx])
        buf_min = float(pred_buffers[idx]) if policy.use_buffer else 0.0

        # Eligible slots by vehicle type (STANDARD can also overflow to VIP; EV->EV, ACCESSIBLE->ACCESSIBLE)
        if req_type in ("EV", "ACCESSIBLE"):
            type_pool = [s for s in all_slots if s["type"] == req_type]
        else:
            type_pool = [s for s in all_slots if s["type"] in ("STANDARD", "VIP")]
        if not type_pool:
            type_pool = all_slots

        # Check unbuffered vs buffered availability
        unbuffered_free: List[Dict[str, Any]] = []
        buffered_free: List[Dict[str, Any]] = []

        for s in type_pool:
            sid = s["id"]
            res_list = slot_reservations[sid]
            fits_raw = not any(rs < end_t and re > start_t for _, rs, re, _ in res_list)
            if not fits_raw:
                continue
            unbuffered_free.append(s)
            fits_buf = not any(rs < (end_t + buf_min) and (re + rbuf) > start_t for _, rs, re, rbuf in res_list)
            if fits_buf:
                buffered_free.append(s)

        chosen_pool = buffered_free if policy.use_buffer else unbuffered_free
        if not chosen_pool:
            if policy.use_buffer and len(unbuffered_free) > 0:
                metrics["rejected_due_to_buffer"] += 1
            continue

        # Pick slot closest to floor exit / Floor 1 preference
        chosen_slot = min(chosen_pool, key=lambda s: (0 if s["floor_id"].endswith("1") else 1, dist_map[s["id"]]["dist_to_exit"]))
        chosen_sid = chosen_slot["id"]

        # Store booking + predicted safety buffer when buffer policy is active
        applied_buf = buf_min if policy.use_buffer else 0.0
        slot_reservations[chosen_sid].append((idx, start_t, end_t, applied_buf))
        metrics["accepted_bookings"] += 1

        occ_est = len([v for v in slot_reservations.values() if any(rs <= start_t < re for _, rs, re, _ in v)]) / total_slots
        hourly_rate = pricer.quote_hourly_rate(
            chosen_slot,
            start_t,
            dur,
            {"occupancy_ratio": occ_est, "base_price_per_hour": 40.0},
        )
        quoted_rev = round(hourly_rate * (dur / 60.0), 2)

        env.process(
            handle_arrival(
                req_idx=idx,
                start_t=start_t,
                end_t=end_t,
                actual_overstay=float(actual_overstays[idx]),
                req_type=req_type,
                assigned_slot=chosen_slot,
                quoted_revenue=quoted_rev,
            )
        )

    def floor_monitor():
        while env.now < horizon_min:
            floor_fracs = []
            for fl in sim_floors:
                fl_slots = fl.get("slots") or []
                occ = sum(1 for s in fl_slots if physically_busy_until[s["id"]] > env.now + 1e-6)
                floor_fracs.append(occ / max(1, len(fl_slots)))
            if len(floor_fracs) > 1:
                floor_variances.append(float(np.var(floor_fracs)))
            yield env.timeout(60.0)

    env.process(floor_monitor())
    env.run(until=horizon_min)

    accepted = max(1, metrics["accepted_bookings"])
    total_cap_minutes = float(total_slots) * horizon_min
    utilization = min(1.0, sum(occupied_slot_minutes.values()) / max(1.0, total_cap_minutes))
    avg_extra_walk = (
        metrics["extra_walk_total"] / metrics["healed_bookings"]
        if metrics["healed_bookings"] > 0
        else 0.0
    )

    return {
        "policy": policy.code,
        "policy_name": policy.name,
        "seed": seed,
        "days": days,
        "total_requests": metrics["total_requests"],
        "accepted_bookings": metrics["accepted_bookings"],
        "rejected_due_to_buffer": metrics["rejected_due_to_buffer"],
        "buffer_rejection_rate": round(metrics["rejected_due_to_buffer"] / max(1, metrics["total_requests"]), 4),
        "no_park_events": metrics["no_park_events"],
        "no_park_rate": round(metrics["no_park_events"] / accepted, 4),
        "healed_bookings": metrics["healed_bookings"],
        "avg_extra_walk": round(avg_extra_walk, 2),
        "utilization": round(utilization, 4),
        "revenue": round(metrics["revenue"], 2),
        "floor_occupancy_variance": round(float(np.mean(floor_variances)) if floor_variances else 0.0, 6),
    }
