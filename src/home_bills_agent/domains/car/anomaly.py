"""Mileage anomaly detection helpers for car domain.

Adapted from billing anomaly helpers; compares new mileage against last
recorded value and detects jumps > threshold (e.g., 10 000 km).
"""

from __future__ import annotations

from decimal import Decimal


def median_of_list(values: list[Decimal]) -> Decimal | None:
    """Median of numeric values; None if empty."""
    if not values:
        return None
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return s[mid]
    return (s[mid - 1] + s[mid]) / 2


def can_detect_anomaly(values: list[Decimal]) -> bool:
    """Return True if anomaly detection is possible with available history."""
    if len(values) < 3:
        return False
    med = median_of_list(values)
    return med is not None and med > 0


def is_mileage_anomaly(mileage: int, last_mileage: int | None, recent: list[int], threshold_km: int = 10000) -> bool:
    """Return True if mileage is an anomaly.

    Anomaly conditions:
    - no previous mileage and no history (first registration -> confirm) ;
    - mileage < last mileage (going backwards);
    - jump from last mileage > threshold_km.
    """
    if last_mileage is None:
        # First registration or no history -> require user confirmation.
        return True
    if mileage < last_mileage:
        return True
    return bool(last_mileage > 0 and mileage - last_mileage > threshold_km)
