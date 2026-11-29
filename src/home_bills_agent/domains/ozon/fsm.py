"""Ozon domain FSM (aiogram StatesGroup).

States for review draft composition flow (ADR-0008):
- COMPOSING_REVIEW — собираем ввод (товар, оценка, факты, тон)
- REVIEW_READY — черновик готов, показываем + кнопки
"""

from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class OzonState(StatesGroup):
    """FSM states for Ozon domain."""

    COMPOSING_REVIEW = State()
    REVIEW_READY = State()