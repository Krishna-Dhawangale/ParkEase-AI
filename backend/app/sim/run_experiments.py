"""
ParkEase AI — Phase 3 Evaluation Experiment Runner

Runs N seeded replications per policy (A/B/C/D) using SimPy, computes
means and 95% confidence intervals, prints summary tables, and saves CSVs +
Matplotlib PNG charts under `results/`.

Usage:
    cd backend
    python -m app.sim.run_experiments --days 30 --reps 30
"""
from __future__ import annotations

import argparse
import csv
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy import stats

from app.ml.overstay_forecaster import load_or_train_artifact
from app.sim.pricing_policy import BanditPricingPolicy, FixedPricingPolicy
from app.sim.simulator import (
    POLICIES,
    build_sample_facility_floors,
    run_single_simulation,
)

METRIC_KEYS = [
    "no_park_rate",
    "rejected_due_to_buffer",
    "buffer_rejection_rate",
    "utilization",
    "avg_extra_walk",
    "revenue",
    "floor_occupancy_variance",
]


def compute_mean_and_ci95(values: Sequence[float]) -> Dict[str, float]:
    arr = np.asarray(values, dtype=float)
    n = len(arr)
    mean = float(np.mean(arr)) if n > 0 else 0.0
    if n <= 1:
        return {"mean": mean, "ci95_half": 0.0, "ci95_low": mean, "ci95_high": mean, "std": 0.0}
    std = float(np.std(arr, ddof=1))
    se = std / math.sqrt(n)
    t_crit = float(stats.t.ppf(0.975, df=n - 1))
    half = t_crit * se
    return {
        "mean": round(mean, 6),
        "ci95_half": round(half, 6),
        "ci95_low": round(mean - half, 6),
        "ci95_high": round(mean + half, 6),
        "std": round(std, 6),
    }


def run_experiments_suite(
    days: int = 30,
    reps: int = 30,
    base_seed: int = 2026,
    policy_codes: Sequence[str] = ("A", "B", "C", "D"),
    facility_type: str = "mall",
    demand_scale: float = 1.15,
    out_dir: Optional[Path] = None,
    use_bandit_pricing: bool = False,
) -> Dict[str, Any]:
    results_dir = out_dir or Path("results")
    results_dir.mkdir(parents=True, exist_ok=True)

    floors = build_sample_facility_layout_cached = build_sample_facility_floors()
    artifact = load_or_train_artifact()

    all_rows: List[Dict[str, Any]] = []
    summary_rows: List[Dict[str, Any]] = []

    for pcode in policy_codes:
        code_u = pcode.upper()
        policy_rows: List[Dict[str, Any]] = []
        for rep in range(reps):
            rep_seed = base_seed + rep
            pricer = BanditPricingPolicy() if use_bandit_pricing else FixedPricingPolicy()
            row = run_single_simulation(
                policy_code=code_u,
                seed=rep_seed,
                days=days,
                facility_type=facility_type,
                demand_scale=demand_scale,
                floors=build_sample_facility_layout_cached,
                pricing_policy=pricer,
                artifact=artifact,
            )
            row["rep"] = rep
            all_rows.append(row)
            policy_rows.append(row)

        summary: Dict[str, Any] = {
            "policy": code_u,
            "policy_name": POLICIES[code_u].name,
            "reps": reps,
            "days": days,
        }
        for m in METRIC_KEYS:
            ci = compute_mean_and_ci95([r[m] for r in policy_rows])
            summary[f"{m}_mean"] = ci["mean"]
            summary[f"{m}_ci95_half"] = ci["ci95_half"]
            summary[f"{m}_ci95_low"] = ci["ci95_low"]
            summary[f"{m}_ci95_high"] = ci["ci95_high"]
        summary_rows.append(summary)

    # Write CSV files
    rep_csv = results_dir / "simulation_replications.csv"
    if all_rows:
        with open(rep_csv, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(all_rows[0].keys()))
            writer.writeheader()
            writer.writerows(all_rows)

    sum_csv = results_dir / "policy_summary.csv"
    if summary_rows:
        with open(sum_csv, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(summary_rows[0].keys()))
            writer.writeheader()
            writer.writerows(summary_rows)

    # Render PNG comparison charts
    comp_png = results_dir / "policy_comparison.png"
    tradeoff_png = results_dir / "utilization_vs_nopark.png"
    _generate_charts(summary_rows, comp_png, tradeoff_png)

    return {
        "replications": all_rows,
        "summary": summary_rows,
        "replications_csv": str(rep_csv),
        "summary_csv": str(sum_csv),
        "comparison_png": str(comp_png),
        "tradeoff_png": str(tradeoff_png),
    }


def _generate_charts(summary_rows: List[Dict[str, Any]], comp_png: Path, tradeoff_png: Path) -> None:
    labels = [r["policy"] for r in summary_rows]
    colors = ["#ef4444", "#f59e0b", "#3b82f6", "#10b981"][: len(labels)]

    fig, axes = plt.subplots(2, 3, figsize=(14, 8))
    fig.suptitle("ParkEase AI — Policy Comparison (Mean ± 95% CI)", fontsize=14, fontweight="bold")

    panels = [
        ("no_park_rate", "No-Park Rate (Fraction)", 100.0, "No-Park Rate (%)"),
        ("rejected_due_to_buffer", "Buffer Rejections (Count)", 1.0, "Rejected Bookings"),
        ("utilization", "Slot Utilization (%)", 100.0, "Utilization (%)"),
        ("avg_extra_walk", "Avg Extra Walk (m)", 1.0, "Extra Walk (m)"),
        ("revenue", "Revenue (INR)", 1.0, "Revenue (INR)"),
        ("floor_occupancy_variance", "Floor-Occupancy Variance", 1.0, "Variance"),
    ]

    for ax, (key, title, scale, ylabel) in zip(axes.flat, panels):
        means = [r[f"{key}_mean"] * scale for r in summary_rows]
        errs = [r[f"{key}_ci95_half"] * scale for r in summary_rows]
        ax.bar(labels, means, yerr=errs, capsize=5, color=colors, alpha=0.88, edgecolor="#1e293b")
        ax.set_title(title, fontsize=11, fontweight="bold")
        ax.set_ylabel(ylabel, fontsize=9)
        ax.grid(axis="y", linestyle="--", alpha=0.35)

    plt.tight_layout(rect=[0, 0.02, 1, 0.95])
    fig.savefig(comp_png, dpi=150)
    plt.close(fig)

    # Trade-off plot: Utilization vs No-Park Rate
    fig2, ax2 = plt.subplots(figsize=(7.5, 5))
    for idx, r in enumerate(summary_rows):
        x = r["utilization_mean"] * 100.0
        xerr = r["utilization_ci95_half"] * 100.0
        y = r["no_park_rate_mean"] * 100.0
        yerr = r["no_park_rate_ci95_half"] * 100.0
        ax2.errorbar(
            x,
            y,
            xerr=xerr,
            yerr=yerr,
            fmt="o",
            markersize=9,
            capsize=5,
            color=colors[idx],
            label=r["policy_name"],
        )
        ax2.annotate(f"Policy {r['policy']}", (x, y), textcoords="offset points", xytext=(6, 6), fontsize=9)

    ax2.set_title("Safety vs Utilization Trade-Off (Mean ± 95% CI)", fontsize=12, fontweight="bold")
    ax2.set_xlabel("Utilization (%)")
    ax2.set_ylabel("No-Park Conflict Rate (%)")
    ax2.grid(True, linestyle="--", alpha=0.35)
    ax2.legend(fontsize=8)
    plt.tight_layout()
    fig2.savefig(tradeoff_png, dpi=150)
    plt.close(fig2)


def print_summary_table(summary_rows: List[Dict[str, Any]]) -> None:
    print("\n=== ParkEase AI Phase 3 Evaluation Summary (Mean ± 95% CI) ===")
    header = (
        f"{'Policy':<8} | {'No-Park %':<16} | {'Buf Rej':<14} | "
        f"{'Util %':<16} | {'Extra Walk (m)':<15} | {'Revenue':<18} | {'Floor Var':<14}"
    )
    print(header)
    print("-" * len(header))
    for r in summary_rows:
        print(
            f"{r['policy']:<8} | "
            f"{r['no_park_rate_mean']*100:5.2f} ± {r['no_park_rate_ci95_half']*100:4.2f}   | "
            f"{r['rejected_due_to_buffer_mean']:6.1f} ± {r['rejected_due_to_buffer_ci95_half']:4.1f}  | "
            f"{r['utilization_mean']*100:5.2f} ± {r['utilization_ci95_half']*100:4.2f}   | "
            f"{r['avg_extra_walk_mean']:5.2f} ± {r['avg_extra_walk_ci95_half']:4.2f}    | "
            f"{r['revenue_mean']:8.1f} ± {r['revenue_ci95_half']:6.1f} | "
            f"{r['floor_occupancy_variance_mean']:.5f} ± {r['floor_occupancy_variance_ci95_half']:.5f}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run ParkEase AI Phase 3 SimPy evaluation experiments.")
    parser.add_argument("--days", type=int, default=30, help="Simulated days per replication")
    parser.add_argument("--reps", type=int, default=30, help="Seeded replications per policy")
    parser.add_argument("--seed", type=int, default=2026, help="Base random seed")
    parser.add_argument("--policies", nargs="+", default=["A", "B", "C", "D"], help="Policies to evaluate")
    parser.add_argument("--facility-type", type=str, default="mall", help="Facility profile (mall, hospital, office, airport, metro)")
    parser.add_argument("--demand-scale", type=float, default=1.15, help="Hourly Poisson arrival multiplier")
    parser.add_argument("--out-dir", type=str, default="results", help="Output directory for CSV and PNG artifacts")
    parser.add_argument("--bandit-pricing", action="store_true", help="Evaluate pluggable BanditPricingPolicy instead of FixedPricingPolicy")
    args = parser.parse_args()

    out = run_experiments_suite(
        days=args.days,
        reps=args.reps,
        base_seed=args.seed,
        policy_codes=args.policies,
        facility_type=args.facility_type,
        demand_scale=args.demand_scale,
        out_dir=Path(args.out_dir),
        use_bandit_pricing=args.bandit_pricing,
    )
    print_summary_table(out["summary"])
    print(f"\nSaved: {out['summary_csv']}, {out['replications_csv']}, {out['comparison_png']}, {out['tradeoff_png']}")


if __name__ == "__main__":
    main()
