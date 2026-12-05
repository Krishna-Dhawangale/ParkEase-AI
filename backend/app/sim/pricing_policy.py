"""
ParkEase AI — Phase 3 Pluggable Pricing Policy Interface
Supports comparing Fixed Pricing (Policies A–D) with future Dynamic / Contextual Bandit
pricing policies (Policy E) inside the SimPy offline evaluation harness.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict


class PricingPolicy(ABC):
    """Abstract pricing interface consumed by ParkingSimulation."""

    name: str = "base"

    @abstractmethod
    def quote_hourly_rate(
        self,
        slot: Dict[str, Any],
        start_minute: float,
        duration_minutes: float,
        context: Dict[str, Any],
    ) -> float:
        """Return quoted hourly rate for a candidate booking."""

    def observe_outcome(
        self,
        slot_id: str,
        occupancy_ratio: float,
        reward_revenue: float,
    ) -> None:
        """Optional feedback hook for online learning / contextual bandit policies."""
        return None


class FixedPricingPolicy(PricingPolicy):
    """Static facility/slot tariff pricing."""

    name = "fixed"

    def quote_hourly_rate(
        self,
        slot: Dict[str, Any],
        start_minute: float,
        duration_minutes: float,
        context: Dict[str, Any],
    ) -> float:
        return float(slot.get("price_per_hour") or context.get("base_price_per_hour") or 40.0)


class BanditPricingPolicy(PricingPolicy):
    """
    Lightweight pluggable contextual-bandit / dynamic surge stub for Policy E experiments.
    Adjusts rate smoothly based on current facility occupancy while logging rewards.
    """

    name = "bandit"

    def __init__(self, min_mult: float = 0.85, max_mult: float = 1.45):
        self.min_mult = min_mult
        self.max_mult = max_mult
        self.observations: int = 0
        self.cumulative_revenue: float = 0.0

    def quote_hourly_rate(
        self,
        slot: Dict[str, Any],
        start_minute: float,
        duration_minutes: float,
        context: Dict[str, Any],
    ) -> float:
        base = float(slot.get("price_per_hour") or context.get("base_price_per_hour") or 40.0)
        occ = max(0.0, min(1.0, float(context.get("occupancy_ratio", 0.5))))
        mult = self.min_mult + (self.max_mult - self.min_mult) * (occ ** 1.2)
        return round(base * mult, 2)

    def observe_outcome(
        self,
        slot_id: str,
        occupancy_ratio: float,
        reward_revenue: float,
    ) -> None:
        self.observations += 1
        self.cumulative_revenue += float(reward_revenue)
