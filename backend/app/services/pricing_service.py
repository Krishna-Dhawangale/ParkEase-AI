"""
ParkEase AI — Pricing Service
Decoupled pricing calculation. MVP: price_per_hour × ceil(hours).
Phase 0 adds overstay grace window + multiplier billing.
"""
import math
from datetime import datetime, timezone
from typing import Optional


class PricingService:
    """
    Calculate booking cost from slot rate and time window.
    Future: inject pricing rules from DB, apply surge multipliers, membership discounts.
    """

    @staticmethod
    def calculate_amount(
        price_per_hour: Optional[float],
        start_time: datetime,
        end_time: datetime,
        base_facility_rate: float = 30.0,
    ) -> float:
        """
        Calculate total booking amount.
        """
        rate = price_per_hour if price_per_hour is not None else base_facility_rate

        duration_seconds = (end_time - start_time).total_seconds()
        duration_hours = duration_seconds / 3600.0

        # Minimum 30 minutes = 0.5 hours
        billable_hours = max(math.ceil(duration_hours * 2) / 2, 0.5)

        total = round(rate * billable_hours, 2)
        return total

    @staticmethod
    def calculate_overstay(
        end_time: datetime,
        checkout_time: datetime,
        slot_rate: float,
        grace_minutes: int = 10,
        multiplier: float = 1.5,
    ) -> tuple[int, float]:
        """
        Calculate overstay minutes beyond the grace window and resulting fee.

        Formula:
            overstay_minutes = max(0, ceil((checkout_time - end_time - grace) / 60s))
            overstay_fee = ceil(overstay_minutes / 30) * slot_rate * 1.5
        """
        end_utc = end_time if end_time.tzinfo else end_time.replace(tzinfo=timezone.utc)
        out_utc = checkout_time if checkout_time.tzinfo else checkout_time.replace(tzinfo=timezone.utc)

        raw_over_seconds = (out_utc - end_utc).total_seconds() - (grace_minutes * 60)
        if raw_over_seconds <= 0:
            return 0, 0.0

        overstay_minutes = max(0, math.ceil(raw_over_seconds / 60.0))
        billable_blocks = math.ceil(overstay_minutes / 30.0)
        overstay_fee = round(billable_blocks * slot_rate * multiplier, 2)
        return overstay_minutes, overstay_fee

    COUPON_CATALOG = {
        "PARK10": {"type": "percent", "value": 10.0, "label": "10% off"},
        "FIRST20": {"type": "percent", "value": 20.0, "label": "20% off"},
        "SAVE20": {"type": "percent", "value": 20.0, "label": "20% off"},
        "WELCOME10": {"type": "flat", "value": 10.0, "label": "₹10 off"},
        "SAVE50": {"type": "flat", "value": 50.0, "label": "₹50 off"},
    }

    @classmethod
    def apply_coupon(cls, amount: float, coupon_code: Optional[str]) -> tuple[float, float, Optional[str]]:
        """
        Validate & apply a promo coupon to a booking total.
        Ensures minimum ₹1.00 payable when base amount > 1 so Razorpay order succeeds.
        Returns (discount_amount, final_amount, normalized_code).
        """
        if not coupon_code or not coupon_code.strip():
            return 0.0, round(float(amount), 2), None

        code = coupon_code.strip().upper()
        rule = cls.COUPON_CATALOG.get(code)
        if not rule:
            raise ValueError(f"Invalid coupon code '{code}'. Try PARK10, FIRST20, WELCOME10, or SAVE50.")

        base = max(0.0, float(amount))
        if rule["type"] == "percent":
            raw_discount = round(base * (rule["value"] / 100.0), 2)
        else:
            raw_discount = round(float(rule["value"]), 2)

        max_discount = max(0.0, round(base - 1.0, 2)) if base > 1.0 else base
        discount = min(raw_discount, max_discount)
        final_amount = round(max(1.0 if base > 1.0 else base, base - discount), 2)
        return round(discount, 2), final_amount, code
