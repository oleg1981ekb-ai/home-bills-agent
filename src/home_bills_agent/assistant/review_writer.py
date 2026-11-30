"""Review draft writer for the Ozon domain (ADR-0008).

Generates a review *draft* from user-provided facts using an LLM
(anthropic | openrouter | groq | ollama | template fallback).

Rules:
- Only user-supplied facts (and facts visible on the photo) may be used.
- LLM response is a strict JSON contract with an ``flags`` field listing any
  facts the LLM added beyond the user's facts; invalid responses are rejected.
- Nothing is ever published: the result is a draft.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

from home_bills_agent.config import settings

logger = logging.getLogger(__name__)

REVIEW_TONES = ("short", "neutral", "короткий", "нейтральный")
DEFAULT_TONE = "neutral"


@dataclass
class ReviewFacts:
    """User-provided facts for draft generation."""

    product_name: str
    rating: int
    likes: str = ""
    dislikes: str = ""
    tone: str = DEFAULT_TONE
    photo_summary: str = ""


@dataclass
class ReviewDraft:
    """Generated review draft."""

    text: str
    tone: str
    rating: int
    flags: list[str] = field(default_factory=list)
    ok: bool = True
    error: str | None = None
    provider: str = "template"


def allowed_tones() -> tuple[str, ...]:
    """Return configured allowed tones (MVP: short, neutral)."""
    raw = getattr(settings, "OZON_REVIEW_TONES", "short,neutral") or "short,neutral"
    tones = tuple(t.strip() for t in raw.split(",") if t.strip())
    return tones or REVIEW_TONES


def is_within_daily_limit(drafts_today: int, limit: int) -> bool:
    """Check whether a user may still compose a draft today."""
    try:
        lim = int(limit)
    except (ValueError, TypeError):
        lim = 3
    return drafts_today < lim


def _template_compose(facts: ReviewFacts) -> ReviewDraft:
    """Offline template-based draft. No network, no invented facts."""
    rating = max(1, min(5, int(facts.rating) or 5))
    text_parts: list[str] = []
    if facts.likes.strip():
        text_parts.append(f"Плюсы: {facts.likes.strip()}")
    if facts.dislikes.strip():
        text_parts.append(f"Минусы: {facts.dislikes.strip()}")
    text_parts.append(f"Оценка пользователя: {rating} из 5")
    text = f"«{facts.product_name}»\n\n" + "\n".join(text_parts)
    return ReviewDraft(
        text=text,
        tone=facts.tone if facts.tone in allowed_tones() else DEFAULT_TONE,
        rating=rating,
        flags=[],
        ok=True,
        provider="template",
    )


def _validate_draft_payload(text: str, facts: ReviewFacts) -> ReviewDraft:
    """Validate LLM JSON response against user facts and tone constraints."""
    try:
        data = json.loads(text.strip())
    except (json.JSONDecodeError, ValueError) as e:
        return ReviewDraft(
            text="", tone=facts.tone, rating=int(facts.rating), ok=False, error=f"json_error:{e}"
        )

    rating = int(data.get("rating") or 0)
    tone = str(data.get("tone") or facts.tone)
    flags = [str(f) for f in (data.get("flags") or [])]
    draft_text = str(data.get("text") or "").strip()

    if rating < 1 or rating > 5 or rating != int(facts.rating):
        return ReviewDraft(
            text=draft_text,
            tone=tone,
            rating=rating,
            flags=flags,
            ok=False,
            error="invalid_rating",
        )
    if tone not in allowed_tones():
        return ReviewDraft(
            text=draft_text,
            tone=tone,
            rating=rating,
            flags=flags,
            ok=False,
            error=f"tone_not_allowed:{tone}",
        )
    if flags:
        return ReviewDraft(
            text=draft_text,
            tone=tone,
            rating=rating,
            flags=flags,
            ok=False,
            error="added_facts:" + ",".join(flags),
        )
    if not draft_text:
        return ReviewDraft(text="", tone=tone, rating=rating, flags=flags, ok=False, error="empty_text")
    return ReviewDraft(
        text=draft_text,
        tone=tone,
        rating=rating,
        flags=flags,
        ok=True,
        error=None,
    )


async def compose_review(
    facts: ReviewFacts,
    *,
    provider_name: str | None = None,
    fallback_to_template: bool = True,
) -> ReviewDraft:
    """Compose a review draft. DRY_RUN-first: no publication, draft only.

    Uses ``LLMClient`` (unified AsyncOpenAI-based client) with provider selection
    from ``settings.LLM_PROVIDER`` or an explicit ``provider_name`` override.

    When ``fallback_to_template`` is False (per-request selection, ADR-0010), a
    provider failure returns the failed draft so the caller can surface a named
    error instead of silently substituting the offline template.
    """
    # Lazy import to avoid circular dependency (llm_client imports ReviewFacts).
    from home_bills_agent.assistant.llm_client import LLMClient

    provider_name = (provider_name or getattr(settings, "LLM_PROVIDER", "groq") or "groq").lower()

    client = LLMClient(provider_name=provider_name)
    result = await client.complete(facts)

    if result.ok and result.draft.ok:
        return result.draft

    if not fallback_to_template:
        # Surface the failure (ADR-0010 Stage 5): never silently mask it.
        logger.warning(
            "LLM compose failed (provider=%s, error=%s), returning failed draft",
            provider_name,
            result.error,
        )
        return result.draft

    # Fallback to template if the provider failed
    logger.warning(
        "LLM compose failed (provider=%s, error=%s), falling back to template",
        provider_name,
        result.error,
    )
    return _template_compose(facts)
