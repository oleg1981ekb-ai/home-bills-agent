"""TO knowledge base: mileage interval -> service number -> works + fluids.

Reference data ONLY. Values must be confirmed against the official service
booklet for the specific car model before being shown to the user as final.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TOEntry:
    """Service entry for a given mileage target."""

    service_number: int  # e.g., 1 for ТО-1
    mileage_target: int  # km at which service is due
    works: tuple[str, ...]  # human-readable work items
    fluids: tuple[str, ...] = ()  # reference fluid volumes


# Representative placeholder entries — replace with model-specific data.
DEFAULT_ENTRIES: list[TOEntry] = [
    TOEntry(
        service_number=1,
        mileage_target=10000,
        works=(
            "Замена моторного масла",
            "Замена масляного фильтра",
            "Диагностика ходовой части",
        ),
        fluids=("Масло двигателя 5W-30: 3.5 л", "Масляный фильтр: 1 шт."),
    ),
    TOEntry(
        service_number=2,
        mileage_target=25000,
        works=(
            "Замена воздушного фильтра",
            "Замена салонного фильтра",
            "Проверка тормозной системы",
        ),
        fluids=("Воздушный фильтр: 1 шт.", "Салонный фильтр: 1 шт."),
    ),
    TOEntry(
        service_number=3,
        mileage_target=40000,
        works=(
            "Замена моторного масла",
            "Замена свечей зажигания",
            "Замена тормозных колодок (при износе)",
        ),
        fluids=("Масло двигателя 5W-30: 3.5 л", "Свечи зажигания: 4 шт."),
    ),
]


class TOKnowledgeBase:
    """Lookup service entry by mileage.

    Separate from transport layer (BookingProvider) per ADR-0007.
    """

    def __init__(self, entries: list[TOEntry] | None = None) -> None:
        self._entries = sorted(
            entries if entries is not None else DEFAULT_ENTRIES,
            key=lambda e: e.mileage_target,
        )

    def upcoming_service(self, mileage: int, service_interval_km: int) -> TOEntry | None:
        """Return the next TO entry for the given mileage.

        service_interval_km — vehicle's interval (e.g., 10000).
        Returns None if no entry matches.
        """
        if service_interval_km <= 0:
            return None
        next_target = ((mileage // service_interval_km) + 1) * service_interval_km
        for entry in self._entries:
            if entry.mileage_target >= next_target:
                return entry
        return None

    def describe(self, entry: TOEntry) -> str:
        """Human-readable multi-line description of a TO entry."""
        header = f"ТО-{entry.service_number} (до {entry.mileage_target} км):"
        work_lines = [f"  • {w}" for w in entry.works]
        fluid_lines = [f"    {f}" for f in entry.fluids]
        return "\n".join([header, *work_lines, *fluid_lines])