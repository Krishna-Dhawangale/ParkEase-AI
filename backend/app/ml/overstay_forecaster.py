"""
ParkEase AI — Engine 03: Overstay Forecaster (LightGBM + Conformal Calibration)

Synthetic Data Generation Assumptions (Seeded, Reproducible):
1. Sample Size: Default `n_rows = 6000` (> 5,000 bookings) across 5 facility types:
   - `mall` (35%), `hospital` (20%), `office` (20%), `airport` (15%), `metro` (10%).
2. Zero-Inflated + Heavy-Tail Mixture (~70% / ~30%):
   - ~70% of drivers exit on time or within tiny positive noise (`HalfNormal`, scale ~1.4 min,
     mostly 0–4 minutes).
   - ~30% experience non-trivial delays drawn from a lognormal tail (`exp(mu + sigma * Z)`),
     capturing real-world queue/errand/appointment overruns.
3. Domain Modifiers:
   - **Hospitals** (`facility_type == "hospital"`): higher tail probability (+0.12) and higher
     lognormal location (`+0.35`) due to unpredictable consultation/clinic wait times.
   - **Weekend Mall Peaks** (`facility_type == "mall"` and `is_weekend == 1` and `is_peak == 1`):
     higher tail probability (+0.16) and higher lognormal location (`+0.42`) reflecting cinema,
     dining, and retail congestion.
   - **Chronic Late Drivers** (`user_past_overstay_rate` capped to `[0.0, 1.0]`): positively
     correlates with both tail probability and lognormal severity.
   - **Distance to Exit** (`dist_to_exit`) and shorter `booked_duration` also slightly increase
     exit latency.
4. Features (10 inputs):
   `hour`, `dow`, `is_weekend`, `facility_type`, `booked_duration`, `lead_time`,
   `slot_type`, `dist_to_exit`, `user_past_overstay_rate`, `is_peak`.
5. Split & One-Sided Conformal Calibration:
   - 60% train / 20% calibration / 20% test split.
   - Classifier: `LGBMClassifier` predicting `P(overstay > 10 min)`.
   - Quantile Regressor: `LGBMRegressor(objective="quantile", alpha=0.9)` predicting `q_hat`.
   - Calibration residuals: `scores = y_cal - q_hat_cal`, selecting the
     `ceil((n + 1) * 0.9) / n` empirical quantile `c`. Because physical overstay is >= 0,
     upper bound is one-sided: `upper = max(0.0, q_hat + c)`.
"""
from __future__ import annotations

import asyncio
import logging
import math
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier, LGBMRegressor
from sklearn.metrics import mean_absolute_error, mean_pinball_loss, roc_auc_score
from sklearn.model_selection import train_test_split
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.booking import Booking
from app.models.facility import Facility
from app.models.slot import ParkingSlot

logger = logging.getLogger(__name__)

ARTIFACT_PATH = Path(__file__).resolve().parent / "overstay_model.joblib"

FACILITY_TYPE_MAP: Dict[str, int] = {
    "mall": 0,
    "hospital": 1,
    "office": 2,
    "airport": 3,
    "metro": 4,
}

SLOT_TYPE_MAP: Dict[str, int] = {
    "STANDARD": 0,
    "EV": 1,
    "VIP": 2,
    "ACCESSIBLE": 3,
    "MOTORCYCLE": 4,
    "COMPACT": 5,
}

FEATURE_COLS: List[str] = [
    "hour",
    "dow",
    "is_weekend",
    "facility_type",
    "booked_duration",
    "lead_time",
    "slot_type",
    "dist_to_exit",
    "user_past_overstay_rate",
    "is_peak",
]

_CACHED_ARTIFACT: Optional[Dict[str, Any]] = None
_CACHE_LOCK = threading.Lock()


def infer_facility_type(name: Optional[str]) -> str:
    txt = str(name or "").lower()
    if "hosp" in txt or "clinic" in txt or "med" in txt or "care" in txt:
        return "hospital"
    if "air" in txt or "terminal" in txt:
        return "airport"
    if "metro" in txt or "station" in txt or "rail" in txt:
        return "metro"
    if "tech" in txt or "office" in txt or "corp" in txt or "it " in txt:
        return "office"
    return "mall"


def generate_synthetic_bookings(n_rows: int = 6000, seed: int = 42) -> pd.DataFrame:
    """
    Generate `n_rows` (>= 5000) synthetic parking bookings with ~70% near-zero
    overstay and ~30% lognormal heavy-tail delays (elevated for hospitals and
    weekend mall peaks).
    """
    rng = np.random.default_rng(seed)

    hours = rng.integers(0, 24, size=n_rows)
    dows = rng.integers(0, 7, size=n_rows)  # 0=Mon .. 6=Sun
    is_weekend = (dows >= 5).astype(int)
    is_peak = (
        ((hours >= 9) & (hours <= 11))
        | ((hours >= 17) & (hours <= 21))
    ).astype(int)

    fac_choices = np.array(["mall", "hospital", "office", "airport", "metro"])
    fac_probs = np.array([0.35, 0.20, 0.20, 0.15, 0.10])
    fac_str = rng.choice(fac_choices, size=n_rows, p=fac_probs)
    facility_type = np.array([FACILITY_TYPE_MAP[f] for f in fac_str])

    slot_choices = np.array(["STANDARD", "EV", "VIP", "ACCESSIBLE", "MOTORCYCLE", "COMPACT"])
    slot_probs = np.array([0.55, 0.15, 0.10, 0.08, 0.07, 0.05])
    slot_str = rng.choice(slot_choices, size=n_rows, p=slot_probs)
    slot_type = np.array([SLOT_TYPE_MAP[s] for s in slot_str])

    booked_duration = rng.choice([60, 90, 120, 180, 240, 360], size=n_rows, p=[0.20, 0.15, 0.30, 0.15, 0.12, 0.08]).astype(float)
    lead_time = np.clip(rng.exponential(scale=180.0, size=n_rows), 5.0, 2880.0)
    dist_to_exit = np.clip(rng.uniform(10.0, 260.0, size=n_rows), 5.0, 300.0)
    user_past_overstay_rate = np.clip(rng.beta(1.6, 5.2, size=n_rows), 0.0, 1.0)

    # Tail probability around ~0.30 overall, shifted up for hospitals, weekend mall peaks, & chronic users
    tail_prob = np.full(n_rows, 0.12, dtype=float)
    is_hospital = fac_str == "hospital"
    is_weekend_mall_peak = (fac_str == "mall") & (is_weekend == 1) & (is_peak == 1)
    tail_prob += np.where(is_hospital, 0.22, 0.0)
    tail_prob += np.where(is_weekend_mall_peak, 0.28, 0.0)
    tail_prob += np.where(is_peak == 1, 0.10, 0.0)
    tail_prob += 0.45 * user_past_overstay_rate
    tail_prob += np.where(lead_time <= 60, 0.08, 0.0)
    tail_prob += np.where(booked_duration <= 90, 0.06, 0.0)
    tail_prob = np.clip(tail_prob, 0.04, 0.90)

    in_tail = rng.random(n_rows) < tail_prob

    # 70% near-zero small positive noise
    near_zero = np.abs(rng.normal(loc=0.5, scale=1.4, size=n_rows))
    near_zero = np.clip(near_zero, 0.0, 4.5)

    # 30% lognormal heavy tail
    mu = (
        2.15
        + np.where(is_hospital, 0.38, 0.0)
        + np.where(is_weekend_mall_peak, 0.44, 0.0)
        + 0.45 * user_past_overstay_rate
        + 0.0012 * dist_to_exit
    )
    sigma = 0.45
    tail_vals = np.exp(mu + sigma * rng.standard_normal(n_rows))
    tail_vals = np.clip(tail_vals, 3.0, 90.0)

    overstay_minutes = np.where(in_tail, tail_vals, near_zero)
    overstay_minutes = np.round(np.maximum(0.0, overstay_minutes), 2)

    df = pd.DataFrame(
        {
            "hour": hours,
            "dow": dows,
            "is_weekend": is_weekend,
            "facility_type": facility_type,
            "facility_type_label": fac_str,
            "booked_duration": booked_duration,
            "lead_time": lead_time,
            "slot_type": slot_type,
            "slot_type_label": slot_str,
            "dist_to_exit": dist_to_exit,
            "user_past_overstay_rate": user_past_overstay_rate,
            "is_peak": is_peak,
            "overstay_minutes": overstay_minutes,
        }
    )
    return df


def train_and_calibrate_forecaster(
    df: Optional[pd.DataFrame] = None,
    seed: int = 42,
    artifact_path: Optional[Path] = ARTIFACT_PATH,
    source: str = "synthetic",
) -> Dict[str, Any]:
    """
    Split 60/20/20 (train/calibration/test), fit LightGBM classifier (overstay > 10m)
    and LightGBM quantile regressor (alpha=0.9), apply one-sided conformal correction
    c = quantile(y_cal - q_hat_cal, ceil((n+1)*0.9)/n), evaluate on test split, and save .joblib.
    """
    data = df if df is not None else generate_synthetic_bookings(n_rows=6000, seed=seed)
    X = data[FEATURE_COLS].astype(float)
    y = data["overstay_minutes"].astype(float).values
    y_cls = (y > 10.0).astype(int)

    # 60% train, 40% temp -> split 40% equally into 20% cal + 20% test
    X_train, X_temp, y_train, y_temp, yc_train, yc_temp = train_test_split(
        X, y, y_cls, test_size=0.40, random_state=seed, stratify=y_cls
    )
    X_cal, X_test, y_cal, y_test, _, yc_test = train_test_split(
        X_temp, y_temp, yc_temp, test_size=0.50, random_state=seed, stratify=yc_temp
    )

    clf = LGBMClassifier(
        n_estimators=140,
        learning_rate=0.06,
        num_leaves=31,
        random_state=seed,
        verbose=-1,
    )
    clf.fit(X_train, yc_train)

    reg = LGBMRegressor(
        objective="quantile",
        alpha=0.9,
        n_estimators=160,
        learning_rate=0.06,
        num_leaves=31,
        random_state=seed,
        verbose=-1,
    )
    reg.fit(X_train, y_train)

    # One-sided conformal correction on held-out calibration split
    q_hat_cal = np.maximum(0.0, reg.predict(X_cal))
    cal_scores = y_cal - q_hat_cal
    n_cal = len(cal_scores)
    q_level = min(1.0, math.ceil((n_cal + 1) * 0.9) / max(1, n_cal))
    conformal_c = float(np.quantile(cal_scores, q_level, method="higher"))

    # Evaluate on held-out test split
    q_hat_test = np.maximum(0.0, reg.predict(X_test))
    upper_test = np.maximum(0.0, q_hat_test + conformal_c)
    prob_test = clf.predict_proba(X_test)[:, 1]

    mae = float(mean_absolute_error(y_test, q_hat_test))
    pinball = float(mean_pinball_loss(y_test, q_hat_test, alpha=0.9))
    roc_auc = float(roc_auc_score(yc_test, prob_test)) if len(np.unique(yc_test)) > 1 else 0.5
    empirical_coverage = float(np.mean(y_test <= upper_test))

    metrics = {
        "mae": round(mae, 4),
        "pinball_loss": round(pinball, 4),
        "roc_auc": round(roc_auc, 4),
        "empirical_coverage": round(empirical_coverage, 4),
        "conformal_c": round(conformal_c, 4),
        "train_rows": int(len(X_train)),
        "calibration_rows": int(len(X_cal)),
        "test_rows": int(len(X_test)),
    }

    print(
        f"[OverstayForecaster:{source}] MAE={metrics['mae']:.3f} | "
        f"Pinball(0.9)={metrics['pinball_loss']:.3f} | "
        f"ROC-AUC={metrics['roc_auc']:.3f} | "
        f"EmpiricalCoverage={metrics['empirical_coverage']:.3f} (c={metrics['conformal_c']:.3f})"
    )

    artifact = {
        "classifier": clf,
        "regressor": reg,
        "conformal_c": conformal_c,
        "feature_cols": FEATURE_COLS,
        "facility_type_map": FACILITY_TYPE_MAP,
        "slot_type_map": SLOT_TYPE_MAP,
        "metrics": metrics,
        "source": source,
        "rows_used": int(len(data)),
        "trained_at": datetime.now(timezone.utc).isoformat(),
    }

    if artifact_path is not None:
        artifact_path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(artifact, artifact_path)

    global _CACHED_ARTIFACT
    with _CACHE_LOCK:
        _CACHED_ARTIFACT = artifact

    return artifact


def load_or_train_artifact(artifact_path: Path = ARTIFACT_PATH) -> Dict[str, Any]:
    global _CACHED_ARTIFACT
    with _CACHE_LOCK:
        if _CACHED_ARTIFACT is not None:
            return _CACHED_ARTIFACT
        if artifact_path.exists():
            _CACHED_ARTIFACT = joblib.load(artifact_path)
            return _CACHED_ARTIFACT

    return train_and_calibrate_forecaster(artifact_path=artifact_path, source="synthetic")


def build_feature_row(
    start_time: datetime,
    end_time: datetime,
    facility_type: str = "mall",
    slot_type: str = "STANDARD",
    dist_to_exit: float = 80.0,
    user_past_overstay_rate: float = 0.0,
    now: Optional[datetime] = None,
) -> pd.DataFrame:
    ref_now = now or datetime.now(timezone.utc)
    st = start_time if start_time.tzinfo else start_time.replace(tzinfo=timezone.utc)
    et = end_time if end_time.tzinfo else end_time.replace(tzinfo=timezone.utc)
    rnow = ref_now if ref_now.tzinfo else ref_now.replace(tzinfo=timezone.utc)

    hour = st.hour
    dow = st.weekday()
    is_weekend = 1 if dow >= 5 else 0
    is_peak = 1 if ((9 <= hour <= 11) or (17 <= hour <= 21)) else 0
    booked_duration = max(15.0, (et - st).total_seconds() / 60.0)
    lead_time = max(0.0, (st - rnow).total_seconds() / 60.0)

    fac_code = FACILITY_TYPE_MAP.get(str(facility_type or "mall").lower(), 0)
    slot_code = SLOT_TYPE_MAP.get(str(slot_type or "STANDARD").upper(), 0)
    capped_rate = max(0.0, min(1.0, float(user_past_overstay_rate or 0.0)))

    return pd.DataFrame(
        [
            {
                "hour": float(hour),
                "dow": float(dow),
                "is_weekend": float(is_weekend),
                "facility_type": float(fac_code),
                "booked_duration": float(booked_duration),
                "lead_time": float(lead_time),
                "slot_type": float(slot_code),
                "dist_to_exit": float(max(0.0, dist_to_exit)),
                "user_past_overstay_rate": float(capped_rate),
                "is_peak": float(is_peak),
            }
        ],
        columns=FEATURE_COLS,
    )


def predict_overstay(
    start_time: datetime,
    end_time: datetime,
    facility_type: str = "mall",
    slot_type: str = "STANDARD",
    dist_to_exit: float = 80.0,
    user_past_overstay_rate: float = 0.0,
    now: Optional[datetime] = None,
    artifact: Optional[Dict[str, Any]] = None,
) -> Dict[str, float]:
    art = artifact or load_or_train_artifact()
    X = build_feature_row(
        start_time=start_time,
        end_time=end_time,
        facility_type=facility_type,
        slot_type=slot_type,
        dist_to_exit=dist_to_exit,
        user_past_overstay_rate=user_past_overstay_rate,
        now=now,
    )
    risk_prob = float(art["classifier"].predict_proba(X)[0, 1])
    q_hat = max(0.0, float(art["regressor"].predict(X)[0]))
    upper = max(0.0, q_hat + float(art["conformal_c"]))
    buffer_min = int(max(0, min(30, round(upper))))
    return {
        "risk_prob": round(risk_prob, 4),
        "q_hat": round(q_hat, 2),
        "upper_bound_min": round(upper, 2),
        "buffer_minutes": buffer_min,
    }


async def retrain_from_real_bookings(db: AsyncSession) -> Dict[str, Any]:
    """
    Rebuild overstay model from completed real bookings (`check_out_time - end_time`)
    when >= 500 completed rows exist; otherwise keep the existing synthetic model.
    """
    stmt = select(Booking).where(
        Booking.check_out_time.isnot(None),
        Booking.deleted_at.is_(None),
    )
    res = await db.execute(stmt)
    completed = list(res.scalars().all())
    real_count = len(completed)

    if real_count < 500:
        art = await asyncio.to_thread(load_or_train_artifact)
        return {
            "retrained_on_real_data": False,
            "real_booking_count": real_count,
            "minimum_required": 500,
            "active_model_source": art.get("source", "synthetic"),
            "metrics": art.get("metrics", {}),
            "message": f"Only {real_count} completed bookings (< 500); keeping calibrated synthetic model.",
        }

    fac_res = await db.execute(select(Facility))
    facilities = {f.id: f for f in fac_res.scalars().all()}
    slot_res = await db.execute(select(ParkingSlot))
    slots = {s.id: s for s in slot_res.scalars().all()}

    # Compute per-user historical overstay rate (capped at 1.0)
    user_totals: Dict[str, int] = {}
    user_overstays: Dict[str, int] = {}
    for b in completed:
        uid = b.user_id
        user_totals[uid] = user_totals.get(uid, 0) + 1
        et = b.end_time if b.end_time.tzinfo else b.end_time.replace(tzinfo=timezone.utc)
        co = b.check_out_time if b.check_out_time.tzinfo else b.check_out_time.replace(tzinfo=timezone.utc)
        if (co - et).total_seconds() / 60.0 > 10.0:
            user_overstays[uid] = user_overstays.get(uid, 0) + 1

    rows = []
    for b in completed:
        st = b.start_time if b.start_time.tzinfo else b.start_time.replace(tzinfo=timezone.utc)
        et = b.end_time if b.end_time.tzinfo else b.end_time.replace(tzinfo=timezone.utc)
        co = b.check_out_time if b.check_out_time.tzinfo else b.check_out_time.replace(tzinfo=timezone.utc)
        cr = b.created_at if b.created_at and b.created_at.tzinfo else (b.created_at.replace(tzinfo=timezone.utc) if b.created_at else st)

        overstay_min = max(0.0, (co - et).total_seconds() / 60.0)
        fac = facilities.get(b.facility_id)
        sl = slots.get(b.slot_id) if b.slot_id else None
        fac_type = infer_facility_type(fac.name if fac else "")
        sl_type = (sl.type if sl else "STANDARD") or "STANDARD"
        hour = st.hour
        dow = st.weekday()
        rate = min(1.0, user_overstays.get(b.user_id, 0) / max(1, user_totals.get(b.user_id, 1)))

        rows.append(
            {
                "hour": float(hour),
                "dow": float(dow),
                "is_weekend": float(1 if dow >= 5 else 0),
                "facility_type": float(FACILITY_TYPE_MAP.get(fac_type, 0)),
                "booked_duration": max(15.0, (et - st).total_seconds() / 60.0),
                "lead_time": max(0.0, (st - cr).total_seconds() / 60.0),
                "slot_type": float(SLOT_TYPE_MAP.get(sl_type.upper(), 0)),
                "dist_to_exit": float(math.hypot(sl.x or 0, sl.y or 0)) if sl else 80.0,
                "user_past_overstay_rate": float(rate),
                "is_peak": float(1 if ((9 <= hour <= 11) or (17 <= hour <= 21)) else 0),
                "overstay_minutes": float(overstay_min),
            }
        )

    df_real = pd.DataFrame(rows)
    art = await asyncio.to_thread(train_and_calibrate_forecaster, df=df_real, source="real_bookings")
    return {
        "retrained_on_real_data": True,
        "real_booking_count": real_count,
        "minimum_required": 500,
        "active_model_source": art.get("source"),
        "metrics": art.get("metrics", {}),
        "message": f"Retrained Engine 03 on {real_count} real completed bookings.",
    }
