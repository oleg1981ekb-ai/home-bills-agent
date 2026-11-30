"""Per-user preferences for Ozon domain (ADR-0010).

Provides get/set for user's preferred LLM provider and inline keyboard
builder showing only available providers.
"""

from __future__ import annotations

import logging

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from home_bills_agent.assistant.llm_client import PROVIDERS, available_providers
from home_bills_agent.config import settings
from home_bills_agent.domains.ozon.models import Base as OzonBase
from home_bills_agent.domains.ozon.models import OzonUserPref
from home_bills_agent.storage.db import DEFAULT_DB_PATH

logger = logging.getLogger(__name__)

_session_factory: sessionmaker | None = None


def _get_session_factory() -> sessionmaker:
    """Lazily create the Ozon DB session factory (same SQLite file)."""
    global _session_factory
    if _session_factory is None:
        path = str(DEFAULT_DB_PATH)
        engine = create_engine(f"sqlite:///{path}", echo=False, future=True)
        OzonBase.metadata.create_all(engine)
        _session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    return _session_factory


def get_user_pref(user_id: str) -> str:
    """Get user's preferred provider, falling back to global default."""
    try:
        sf = _get_session_factory()
        with sf() as session:
            pref = session.get(OzonUserPref, user_id)
            if pref:
                return pref.preferred_provider
    except Exception:
        logger.warning("Failed to read user preference for %s", user_id, exc_info=True)
    return getattr(settings, "LLM_PROVIDER", "groq").lower()


def set_user_pref(user_id: str, provider: str) -> None:
    """Persist user's preferred provider."""
    try:
        sf = _get_session_factory()
        with sf() as session:
            pref = session.get(OzonUserPref, user_id)
            if pref:
                pref.preferred_provider = provider
            else:
                pref = OzonUserPref(user_id=user_id, preferred_provider=provider)
                session.add(pref)
            session.commit()
    except Exception:
        logger.warning("Failed to persist user preference for %s", user_id, exc_info=True)


def provider_keyboard(user_id: str) -> InlineKeyboardMarkup:
    """Build inline keyboard with available providers for the user.

    Shows only providers that are currently available (per 60s TTL cache).
    Pre-selects the user's saved preference with a checkmark.
    """
    avail = available_providers()
    user_pref = get_user_pref(user_id)

    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []

    for provider in avail:
        meta = PROVIDERS[provider]
        label = str(meta.get("label", provider))
        if provider == user_pref:
            label = f"✅ {label}"
        row.append(
            InlineKeyboardButton(text=label, callback_data=f"ozon:provider:{provider}")
        )
        if len(row) == 2:
            rows.append(row)
            row = []

    if row:
        rows.append(row)

    # Back button
    rows.append([InlineKeyboardButton(text="◀ Назад", callback_data="ozon:provider:back")])

    return InlineKeyboardMarkup(inline_keyboard=rows)