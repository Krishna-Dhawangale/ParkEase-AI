"""
Phase 4 - Engine 01 Evaluation Script (`eval_vision.py`).

Evaluates Vision-Twin homography projection + Bayesian temporal filter against
a labeled frames CSV (~200 frames) and prints per-slot Precision, Recall, and F1
along with overall macro/micro metrics.

CSV schema:
  frame_id,timestamp_s,slot_id,bbox_x1,bbox_y1,bbox_x2,bbox_y2,cls_name,confidence,ground_truth_occupied

When run with `--generate-sample` (or if the default benchmark CSV does not yet exist),
generates a reproducible 200-frame multi-slot synthetic camera trace with realistic
transient occlusion noise (<3s blips) to verify hysteresis & homography accuracy.

Usage:
  python backend/scripts/eval_vision.py
  python backend/scripts/eval_vision.py --csv path/to/labeled_frames.csv --frames 200
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

# Ensure backend/ is importable when run from repo root or backend/
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.vision_twin_provider import (
    SlotBayesianState,
    VehicleDetection,
    compute_homography,
    match_detections_to_slots,
)


@dataclass
class EvalSlot:
    id: str
    name: str
    x: float
    y: float
    w: float
    h: float


DEFAULT_EVAL_SLOTS = [
    EvalSlot(id="A1", name="A1", x=100, y=100, w=80, h=120),
    EvalSlot(id="A2", name="A2", x=220, y=100, w=80, h=120),
    EvalSlot(id="A3", name="A3", x=340, y=100, w=80, h=120),
    EvalSlot(id="A4", name="A4", x=460, y=100, w=80, h=120),
]

# Perspective camera trapezoid -> twin deck rectangle
DEFAULT_CAM_POINTS = [[160, 140], [780, 140], [880, 460], [60, 460]]
DEFAULT_TWIN_POINTS = [[80, 80], [560, 80], [560, 260], [80, 260]]


def generate_benchmark_csv(out_path: Path, num_frames: int = 200, seed: int = 42) -> Path:
    """Create a seeded 200-frame benchmark CSV with perspective boxes + brief noise blips."""
    rng = np.random.default_rng(seed)
    homography = np.asarray(
        compute_homography(DEFAULT_CAM_POINTS, DEFAULT_TWIN_POINTS),
        dtype=np.float64,
    )
    inv_h = np.linalg.inv(homography)

    def twin_to_cam(tx: float, ty: float) -> Tuple[float, float]:
        vec = inv_h @ np.array([tx, ty, 1.0], dtype=np.float64)
        return float(vec[0] / vec[2]), float(vec[1] / vec[2])

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "frame_id",
                "timestamp_s",
                "slot_id",
                "bbox_x1",
                "bbox_y1",
                "bbox_x2",
                "bbox_y2",
                "cls_name",
                "confidence",
                "ground_truth_occupied",
            ]
        )

        # Frame rate 2 FPS -> 0.5s per frame (200 frames = 100s)
        for frame_idx in range(num_frames):
            t_s = round(frame_idx * 0.5, 2)
            for s_idx, slot in enumerate(DEFAULT_EVAL_SLOTS):
                # True occupancy schedule with sustained blocks (>= 12s each)
                if s_idx == 0:
                    gt = 1 if (10 <= t_s <= 45 or 60 <= t_s <= 90) else 0
                elif s_idx == 1:
                    gt = 1 if (20 <= t_s <= 75) else 0
                elif s_idx == 2:
                    gt = 1 if (5 <= t_s <= 35 or 55 <= t_s <= 85) else 0
                else:
                    gt = 1 if (30 <= t_s <= 68) else 0

                # Simulate 1.5% missed detections during true occupied, and rare 1-frame false detections
                if gt == 1:
                    detected = bool(rng.random() > 0.015)
                else:
                    # Brief single-frame passerby false blip (~2%) that Bayesian hysteresis should suppress
                    detected = bool(rng.random() < 0.02)

                if detected:
                    bx_twin = slot.x + slot.w * 0.5 + float(rng.normal(0, 4.0))
                    by_twin = slot.y + slot.h * 0.72 + float(rng.normal(0, 4.0))
                    cx, cy = twin_to_cam(bx_twin, by_twin)
                    w_cam, h_cam = 72.0, 56.0
                    x1 = round(cx - w_cam * 0.5, 2)
                    x2 = round(cx + w_cam * 0.5, 2)
                    y2 = round(cy, 2)
                    y1 = round(y2 - h_cam, 2)
                    conf = round(float(rng.uniform(0.76, 0.96)), 3)
                    writer.writerow([frame_idx, t_s, slot.id, x1, y1, x2, y2, "car", conf, gt])
                else:
                    writer.writerow([frame_idx, t_s, slot.id, "", "", "", "", "", 0.0, gt])
    return out_path


def evaluate_csv(
    csv_path: Path,
    occ_threshold: float = 0.85,
    vac_threshold: float = 0.15,
    min_hold_seconds: float = 3.0,
) -> Dict[str, Dict[str, float]]:
    """Run homography + Bayesian temporal filter over a labeled CSV and compute Precision/Recall/F1."""
    homography = compute_homography(DEFAULT_CAM_POINTS, DEFAULT_TWIN_POINTS)

    frames: Dict[int, Tuple[float, List[VehicleDetection], Dict[str, int]]] = {}
    with csv_path.open("r", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            fid = int(row["frame_id"])
            t_s = float(row["timestamp_s"])
            slot_id = row["slot_id"].strip()
            gt = int(row["ground_truth_occupied"])
            if fid not in frames:
                frames[fid] = (t_s, [], {})
            frames[fid][2][slot_id] = gt
            if row.get("bbox_x1", "").strip():
                det = VehicleDetection(
                    bbox=(
                        float(row["bbox_x1"]),
                        float(row["bbox_y1"]),
                        float(row["bbox_x2"]),
                        float(row["bbox_y2"]),
                    ),
                    cls_name=(row.get("cls_name") or "car").strip(),
                    confidence=float(row.get("confidence") or 0.85),
                )
                frames[fid][1].append(det)

    states = {s.id: SlotBayesianState(slot_id=s.id) for s in DEFAULT_EVAL_SLOTS}
    counts: Dict[str, Dict[str, int]] = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0, "tn": 0})

    for fid in sorted(frames.keys()):
        t_s, dets, gt_map = frames[fid]
        matched = match_detections_to_slots(dets, DEFAULT_EVAL_SLOTS, homography)
        for slot in DEFAULT_EVAL_SLOTS:
            st = states[slot.id]
            det = matched.get(slot.id)
            st.update(
                detected=det is not None,
                confidence=det.confidence if det is not None else 0.0,
                timestamp=t_s,
                occ_threshold=occ_threshold,
                vac_threshold=vac_threshold,
                min_hold_seconds=min_hold_seconds,
            )
            pred = 1 if st.committed_occupied else 0
            gt = gt_map.get(slot.id, 0)
            if pred == 1 and gt == 1:
                counts[slot.id]["tp"] += 1
            elif pred == 1 and gt == 0:
                counts[slot.id]["fp"] += 1
            elif pred == 0 and gt == 1:
                counts[slot.id]["fn"] += 1
            else:
                counts[slot.id]["tn"] += 1

    metrics: Dict[str, Dict[str, float]] = {}
    tot_tp = tot_fp = tot_fn = 0
    for slot_id, c in sorted(counts.items()):
        tp, fp, fn, tn = c["tp"], c["fp"], c["fn"], c["tn"]
        tot_tp += tp
        tot_fp += fp
        tot_fn += fn
        prec = tp / max(1, tp + fp)
        rec = tp / max(1, tp + fn)
        f1 = (2 * prec * rec) / max(1e-9, prec + rec)
        metrics[slot_id] = {
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "tn": tn,
        }

    m_prec = tot_tp / max(1, tot_tp + tot_fp)
    m_rec = tot_tp / max(1, tot_tp + tot_fn)
    m_f1 = (2 * m_prec * m_rec) / max(1e-9, m_prec + m_rec)
    metrics["OVERALL"] = {
        "precision": round(m_prec, 4),
        "recall": round(m_rec, 4),
        "f1": round(m_f1, 4),
        "frames": len(frames),
    }
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate ParkEase Engine 01 Vision-Twin per-slot accuracy.")
    parser.add_argument(
        "--csv",
        type=Path,
        default=BACKEND_DIR / "results" / "vision_labeled_frames.csv",
        help="Path to labeled frames CSV.",
    )
    parser.add_argument("--frames", type=int, default=200, help="Number of frames when generating sample CSV.")
    parser.add_argument("--generate-sample", action="store_true", help="Regenerate sample CSV before evaluating.")
    args = parser.parse_args()

    if args.generate_sample or not args.csv.exists():
        generate_benchmark_csv(args.csv, num_frames=args.frames)
        print(f"Generated labeled benchmark CSV ({args.frames} frames): {args.csv}")

    results = evaluate_csv(args.csv)
    print("\n=== Engine 01 Vision-Twin Per-Slot Evaluation ===")
    print(f"{'Slot':<10} {'Precision':>10} {'Recall':>10} {'F1':>10}   (TP / FP / FN)")
    print("-" * 58)
    for key, val in results.items():
        if key == "OVERALL":
            print("-" * 58)
            print(
                f"{'OVERALL':<10} {val['precision']:>10.4f} {val['recall']:>10.4f} {val['f1']:>10.4f}   ({val['frames']} frames)"
            )
        else:
            print(
                f"{key:<10} {val['precision']:>10.4f} {val['recall']:>10.4f} {val['f1']:>10.4f}   ({int(val['tp'])} / {int(val['fp'])} / {int(val['fn'])})"
            )


if __name__ == "__main__":
    main()
