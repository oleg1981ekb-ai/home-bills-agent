"""Ozon domain models (SQLAlchemy).

Isolated domain (ADR-0006/0008). Tables:
- ozon_review_drafts — generated review drafts (never published in MVP)
- ozon_events — event journal for the Ozon domain
- ozon_user_prefs — per-user LLM provider preference (ADR-0010)
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base class for all Ozon domain models."""


class OzonReviewDraft(Base):
    """Review draft generated from user facts (ADR-0008)."""

    __tablename__ = "ozon_review_drafts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, index=True, nullable=False)

    product_name = Column(String, nullable=False)
    rating = Column(Integer, nullable=False)
    tone = Column(String, nullable=False, default="neutral")
    draft_text = Column(Text, nullable=False)

    status = Column(String, index=True, nullable=False, default="DRAFT")  # DRAFT | PUBLISHED
    provider = Column(String, nullable=False, default="template")  # llm | template

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    def __repr__(self) -> str:
        return (
            f"<OzonReviewDraft(user_id={self.user_id!r}, "
            f"product={self.product_name!r}, status={self.status!r})>"
        )


class OzonUserPref(Base):
    """Per-user LLM provider preference (ADR-0010).

    Stores the user's preferred provider for review generation.
    Falls back to global ``settings.LLM_PROVIDER`` when no record exists.
    """

    __tablename__ = "ozon_user_prefs"

    user_id = Column(String, primary_key=True)
    preferred_provider = Column(String, nullable=False, default="groq")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def __repr__(self) -> str:
        return (
            f"<OzonUserPref(user_id={self.user_id!r}, "
            f"preferred_provider={self.preferred_provider!r})>"
        )


class OzonEvent(Base):
    """Event journal for the Ozon domain."""

    __tablename__ = "ozon_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, index=True, nullable=False)

    event_type = Column(String, index=True, nullable=False)
    description = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    def __repr__(self) -> str:
        return (
            f"<OzonEvent(user_id={self.user_id!r}, "
            f"type={self.event_type!r}, at={self.created_at})>"
        )