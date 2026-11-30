"""Ozon domain FSM (aiogram StatesGroup).

States for review draft composition flow (ADR-0008):
- COMPOSING_REVIEW — собираем ввод (товар, оценка, факты, тон)
- PROVIDER_SELECT — выбор модели для отзыва (ADR-0010)
- REVIEW_READY — черновик готов, показываем + кнопки
"""

from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class OzonState(StatesGroup):
    """FSM states for Ozon domain."""

    COMPOSING_REVIEW = State()
    PROVIDER_SELECT = State()
    REVIEW_READY = State()