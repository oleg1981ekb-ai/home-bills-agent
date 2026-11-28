"""Car Service Agent FSM (aiogram StatesGroup).

States for mileage tracking and service booking flow:
- WAITING_MILEAGE — ожидаем ввод пробега
- ANOMALY_CHECK — пробег аномален, ждём подтверждения
- MILEAGE_CONFIRMED — пробег принят
- CHOOSING_SERVICE — выбор типа ТО
- CHOOSING_SLOT — выбор слота времени
- CONFIRM_BOOKING — подтверждение записи
- BOOKING_CONFIRMED — запись подтверждена
- CANCELLED — отменено пользователем
"""

from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class CarState(StatesGroup):
    """FSM states for Car Service Agent."""

    # Mileage input flow
    WAITING_MILEAGE = State()
    ANOMALY_CHECK = State()
    MILEAGE_CONFIRMED = State()

    # Service booking flow
    CHOOSING_SERVICE = State()
    CHOOSING_SLOT = State()
    CONFIRM_BOOKING = State()
    BOOKING_CONFIRMED = State()

    # Terminal / utility
    CANCELLED = State()