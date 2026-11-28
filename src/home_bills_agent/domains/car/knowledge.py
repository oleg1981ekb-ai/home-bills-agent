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


# Skywell ET5 (electric) service schedule — from official Skywell sources
# (skywell.com.tr maintenance, 2025-05-30; Skywell maintenance booklet, 2026-09).
# Intervals: 15,000 km / 6 months (general), 40,000 km / 24 months (fluids/HV),
# 10,000 km / 12 months (oil filter), 20,000 km (tire rotation), 30,000 km
# (brakes/regenerative/V6), 60,000 km (air filters/HV).
SKYWELL_ET5_ENTRIES: list[TOEntry] = [
    TOEntry(
        service_number=1,
        mileage_target=10000,
        works=(
            "General inspection: brakes (pads/discs), 12V battery, tires",
            "HV-system (motor/battery) inspection",
            "Coolant level check (HV/battery)",
            "Brake fluid (DOT 4) level check",
            "Software update check",
        ),
        fluids=(
            "Масло двигателя 5W-30: 3.5 л (for ICE)",
            "Тормозная жидкость DOT 4: level check",
            "Охлаждающая жидкость HV-системы: level check",
        ),
    ),
    TOEntry(
        service_number=2,
        mileage_target=15000,
        works=(
            "All of TO-1",
            "Tire pressure & uneven wear check; camera/visibility checks",
            "Software check/update",
        ),
        fluids=(
            "Салонный фильтр (replace if needed)",
            "Тормозная жидкость DOT 4: level check",
        ),
    ),
    TOEntry(
        service_number=3,
        mileage_target=20000,
        works=(
            "All of TO-2",
            "Tire rotation",
            "Charging port, battery connections, electrical contact points",
        ),
        fluids=(
            "Тормозная жидкость DOT 4: replace",
            "Oil filter: check/replace",
        ),
    ),
    TOEntry(
        service_number=4,
        mileage_target=30000,
        works=(
            "All of TO-3",
            "Brake pads/discs check; regenerative braking test",
            "Cabin filter check",
            "EV motor & powertrain components check",
        ),
        fluids=(
            "Тормозная жидкость DOT 4: replace",
            "Transmission/gear oil 75W/90: check/replace",
        ),
    ),
    TOEntry(
        service_number=5,
        mileage_target=40000,
        works=(
            "All of TO-4",
            "Brake fluid DOT 4 replacement",
            "Transmission/gear oil 75W/90 check/replace",
        ),
        fluids=(
            "Френ Hidroliği Kontrolü: DOT4",
            "Tahrik Mili (Şanzıman) Yağı: 75W/90",
        ),
    ),
    TOEntry(
        service_number=6,
        mileage_target=60000,
        works=(
            "All of TO-5",
            "Air filter replacement",
            "EV motor, inverter, battery sensors detailed check",
        ),
        fluids=(
            "Antifreeze: check",
            "Brake fluid: check",
        ),
    ),
]


# Fallback generic entries for unknown models.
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


def get_entries_for_model(model: str) -> list[TOEntry]:
    """Return TO entries for a specific car model.

    Extend this mapping as new models are added.
    """
    model_lower = model.lower().strip()
    if "skywell" in model_lower and "et5" in model_lower:
        return SKYWELL_ET5_ENTRIES
    # Add more model-specific entries here
    return DEFAULT_ENTRIES


class TOKnowledgeBase:
    """Lookup service entry by mileage.

    Separate from transport layer (BookingProvider) per ADR-0007.
    """

    def __init__(self, entries: list[TOEntry] | None = None, model: str | None = None) -> None:
        if entries is not None:
            self._entries = sorted(entries, key=lambda e: e.mileage_target)
        elif model is not None:
            self._entries = get_entries_for_model(model)
        else:
            self._entries = DEFAULT_ENTRIES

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