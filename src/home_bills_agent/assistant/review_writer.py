"""Review draft writer for the Ozon domain (ADR-0008).

Generates a review *draft* from user-provided facts using an LLM
(anthropic | openrouter) or an offline template fallback.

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

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

REVIEW_TONES = ("short", "neutral")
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
        provider="llm",
    )


async def compose_review(facts: ReviewFacts) -> ReviewDraft:
    """Compose a review draft. DRY_RUN-first: no publication, draft only."""
    provider = (getattr(settings, "OZON_REVIEW_PROVIDER", "anthropic") or "anthropic").lower()

    if provider == "template":
        return _template_compose(facts)

    if provider == "openrouter":
        if not getattr(settings, "OPENROUTER_API_KEY", ""):
            logger.warning("OPENROUTER_API_KEY not set, falling back to template")
            return _template_compose(facts)
        from openai import AsyncOpenAI

        client = AsyncOpenAI(
            api_key=settings.OPENROUTER_API_KEY,
            base_url=OPENROUTER_BASE_URL,
            default_headers={
                "HTTP-Referer": "https://github.com/home-bills-agent",
                "X-Title": "Home Bills Agent",
            },
        )
        resp = await client.chat.completions.create(
            model=settings.OZON_REVIEW_MODEL,
            temperature=0.1,
            max_tokens=600,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Ты — помощник, составляющий черновик отзыва о товаре. "
                        "Используй только факты из входных данных. "
                        "Верни строго JSON: {\"text\": str, \"tone\": str, \"rating\": int, \"flags\": list[str]}. "
                        "Если факты, которые ты хочешь включить, не были в входных данных — "
                        "не включай и укажи их в flags. "
                        "rating должен совпадать с оценкой пользователя. "
                        "tone должен быть из разрешённых."
                    ),
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                f"Название товара: {facts.product_name}\n"
                                f"Оценка: {facts.rating}/5\n"
                                f"Плюсы: {facts.likes or '—'}\n"
                                f"Минусы: {facts.dislikes or '—'}\n"
                                f"Фото: {facts.photo_summary or 'нет'}"
                            ),
                        }
                    ],
                },
            ],
        )
        content = resp.choices[0].message.content or ""
        draft = _validate_draft_payload(content, facts)
        draft.provider = "openrouter"
        return draft

    # default: anthropic
    if not getattr(settings, "ANTHROPIC_API_KEY", ""):
        logger.warning("ANTHROPIC_API_KEY not set, falling back to template")
        return _template_compose(facts)
    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
    resp = await client.messages.create(
        model=settings.OZON_REVIEW_MODEL,
        max_tokens=600,
        temperature=0.1,
        system=(
            "Ты — помощник, составляющий черновик отзыва о товаре. "
            "Используй только факты из входных данных. "
            "Верни строго JSON: {\"text\": str, \"tone\": str, \"rating\": int, \"flags\": list[str]}. "
            "Если факты, которые ты хочешь включить, не были в входных данных — "
            "не включай и укажи их в flags. "
            "rating должен совпадать с оценкой пользователя. "
            "tone должен быть из разрешённых."
        ),
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": (
                            f"Название товара: {facts.product_name}\n"
                            f"Оценка: {facts.rating}/5\n"
                            f"Плюсы: {facts.likes or '—'}\n"
                            f"Минусы: {facts.dislikes or '—'}\n"
                            f"Фото: {facts.photo_summary or 'нет'}"
                        ),
                    }
                ],
            }
        ],
    )
    text = ""
    for block in resp.content:
        if block.type == "text":
            text += block.text
    draft = _validate_draft_payload(text, facts)
    draft.provider = "anthropic"
    return draft
