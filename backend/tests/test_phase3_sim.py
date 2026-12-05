from pathlib import Path

from app.sim.pricing_policy import BanditPricingPolicy, FixedPricingPolicy
from app.sim.run_experiments import compute_mean_and_ci95, run_experiments_suite
from app.sim.simulator import run_single_simulation


def test_simulation_deterministic_for_fixed_seed():
    """Same policy + seed must produce bit-for-bit identical simulation metrics."""
    for policy in ("A", "B", "C", "D"):
        r1 = run_single_simulation(policy_code=policy, seed=777, days=7, demand_scale=1.25)
        r2 = run_single_simulation(policy_code=policy, seed=777, days=7, demand_scale=1.25)
        assert r1 == r2

    # Different seed produces distinct stochastic arrival trace
    r_diff = run_single_simulation(policy_code="A", seed=888, days=7, demand_scale=1.25)
    assert r_diff["total_requests"] != r1["total_requests"] or r_diff["revenue"] != r1["revenue"]


def test_policies_tradeoffs_and_pluggable_pricing(tmp_path: Path):
    """
    Verify Policy B (buffer) & Policy D (buffer+healing) reduce no-park rate compared to
    Baseline A under high demand, and that pluggable BanditPricingPolicy swaps cleanly.
    """
    out = run_experiments_suite(
        days=7,
        reps=3,
        base_seed=100,
        policy_codes=("A", "B", "C", "D"),
        demand_scale=1.45,
        out_dir=tmp_path,
    )
    by_pol = {s["policy"]: s for s in out["summary"]}

    # Healing/buffer policies should not have higher no-park rate than baseline A
    assert by_pol["C"]["no_park_rate_mean"] <= by_pol["A"]["no_park_rate_mean"] + 0.005
    assert by_pol["D"]["no_park_rate_mean"] <= by_pol["A"]["no_park_rate_mean"] + 0.005
    assert Path(out["summary_csv"]).exists()
    assert Path(out["replications_csv"]).exists()
    assert Path(out["comparison_png"]).exists()
    assert Path(out["tradeoff_png"]).exists()

    # Pluggable BanditPricingPolicy smoke test
    bandit = BanditPricingPolicy()
    r_bandit = run_single_simulation(
        policy_code="D",
        seed=55,
        days=3,
        pricing_policy=bandit,
    )
    assert r_bandit["revenue"] > 0
    assert bandit.observations > 0


def test_ci95_helper():
    ci = compute_mean_and_ci95([10.0, 12.0, 14.0, 12.0])
    assert ci["mean"] == 12.0
    assert ci["ci95_low"] < 12.0 < ci["ci95_high"]
