"""Ozon domain providers (ADR-0008).

MVP scope: review *draft* generation only. Price search, price tracking,
purchase strategy and review analysis are OUT of MVP. No Ozon API requests
are made. ``OzonApiProvider`` is fail-closed and refuses all operations.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from home_bills_agent.assistant.review_writer import (
    ReviewDraft,
    ReviewFacts,
    compose_review,
)


class OzonProvider(ABC):
    """Base interface for Ozon domain providers (MVP: draft only)."""

    @classmethod
    @abstractmethod
    def provider_name(cls) -> str:
        """Return provider identifier."""

    @abstractmethod
    async def compose_review_draft(
        self, facts: ReviewFacts, *, llm_provider: str | None = None
    ) -> ReviewDraft:
        """Compose a review draft from user facts (never publishes)."""


class OzonDryRunProvider(OzonProvider):
    """DRY_RUN-first provider: generates a draft, makes no Ozon network calls."""

    @classmethod
    def provider_name(cls) -> str:
        return "ozon-dry-run"

    async def compose_review_draft(
        self, facts: ReviewFacts, *, llm_provider: str | None = None
    ) -> ReviewDraft:
        draft = await compose_review(facts, provider_name=llm_provider, fallback_to_template=False)
        draft.provider = f"ozon-dry-run:{draft.provider}"
        return draft


class OzonApiProvider(OzonProvider):
    """Real Ozon API provider — fail-closed (not implemented in MVP)."""

    @classmethod
    def provider_name(cls) -> str:
        return "ozon-api"

    async def compose_review_draft(
        self, facts: ReviewFacts, *, llm_provider: str | None = None
    ) -> ReviewDraft:
        return ReviewDraft(
            text="",
            tone=facts.tone,
            rating=int(facts.rating),
            ok=False,
            provider="ozon-api",
            error=(
                "Ozon API недоступен в MVP (ADR-0008): реализована только генерация "
                "черновика. Используйте DRY_RUN-провайдер."
            ),
        )
