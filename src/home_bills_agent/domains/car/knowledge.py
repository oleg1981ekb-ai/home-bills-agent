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


# Skywell ET5 (electric) service schedule — based on typical Chinese EV maintenance.
# Interval: 10,000 km or 12 months.
SKYWELL_ET5_ENTRIES: list[TOEntry] = [
    TOEntry(
        service_number=1,
        mileage_target=10000,
        works=(
            "Диагностика высоковольтной системы (батарея, двигатель, инвертор)",
            "Проверка состояния тормозных колодок и дисков (рекуперация снижает износ)",
            "Проверка уровня и состояния охлаждающей жидкости системы термоманеджмента",
            "Проверка 12-В аккумулятора",
            "Проверка давления и состояния шин, ротация при необходимости",
            "Проверка подвески, рулевого управления, шаровиков",
            "Проверка работы освещения, стеклоочистителей, климат-контроля",
            "Замена салонного фильтра (рекомендуется ежегодно)",
        ),
        fluids=(
            "Охлаждающая жидкость HV-системы: проверка уровня",
            "Тормозная жидкость DOT 4: проверка уровня",
        ),
    ),
    TOEntry(
        service_number=2,
        mileage_target=20000,
        works=(
            "Всё из ТО-1",
            "Замена тормозной жидкости (каждые 2 года / 40 000 км)",
            "Детальная диагностика батареи высокого напряжения (SOH, баланс ячеек)",
            "Проверка герметичности системы охлаждения батареи",
            "Проверка затяжки болтов крепления подрессоринных элементов",
        ),
        fluids=(
            "Тормозная жидкость DOT 4: замена ~0.7 л",
            "Охлаждающая жидкость HV-системы: проверка уровня",
        ),
    ),
    TOEntry(
        service_number=3,
        mileage_target=40000,
        works=(
            "Всё из ТО-2",
            "Замена охлаждающей жидкости системы термоманеджмента (каждые 4 года / 80 000 км)",
            "Проверка и чистка контактов высоковольтных разъёмов",
            "Оценка остаточного ресурса тормозных колодок/дисков",
            "Проверка состояния приводов полуосей, ШРУС",
        ),
        fluids=(
            "Охлаждающая жидкость HV-системы: замена ~5–6 л (зависит от конфигурации)",
            "Тормозная жидкость DOT 4: замена ~0.7 л",
        ),
    ),
    TOEntry(
        service_number=4,
        mileage_target=60000,
        works=(
            "Всё из ТО-1 (повтор базового цикла)",
            "Глубокая диагностика HV-системы с чтением всех кодов ошибок",
            "Проверка изоляции высоковольтной цепи",
        ),
        fluids=(
            "Тормозная жидкость DOT 4: проверка уровня",
            "Охлаждающая жидкость HV-системы: проверка уровня",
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