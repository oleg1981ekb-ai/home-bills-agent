"""Unified LLM client for review draft generation (ADR-0009).

All providers that support an OpenAI-compatible API are handled through a single
``AsyncOpenAI`` instance; the only differences are ``base_url``, ``api_key`` and
``model``.  Ollama (local) is also supported via a ``base_url`` such as
``http://localhost:11434/v1``.

The client provides a template fallback when the API is unavailable or the
response cannot be parsed.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass

from openai import AsyncOpenAI

from home_bills_agent.assistant.review_writer import (
    ReviewDraft,
    ReviewFacts,
    _template_compose,
    allowed_tones,
)
from home_bills_agent.config import settings

logger = logging.getLogger(__name__)

REVIEW_SYSTEM_PROMPT = (
    "Ты — помощник, составляющий черновик отзыва о товаре. "
    "Основывайся на фактах из входных данных; "
    "общие нейтральные формулировки («хороший товар», «рекомендую», «подходит для дома», «качественный», «удобный», «стоит своих денег») "
    "и связки для плавности текста — разрешены и в flags НЕ пиши. "
    "В flags пиши ТОЛЬКО новые конкретные факты, которых НЕ было во входных данных "
    "(характеристики, бренды, события, конкретные свойства, технические детали). "
    "Мета-заметки («нет фото», «не указано», «фото нет») — в flags НЕ пиши. "
    "Верни строго JSON: {\"text\": str, \"tone\": str, \"rating\": int, \"flags\": list[str]}. "
    "rating должен совпадать с оценкой пользователя. "
    "tone должен быть из разрешённых (short / neutral / короткий / нейтральный)."
)

DEFAULT_BASE_URLS = {
    "openrouter": "https://openrouter.ai/api/v1",
    "groq": "https://api.groq.com/openai/v1",
    "ollama": "http://localhost:11434/v1",
}

DEFAULT_MODELS = {
    "openrouter": "claude-sonnet-4-5",
    "groq": "qwen/qwen3-8b-27b",
    "ollama": "qwen2.5-coder:7b",
}


@dataclass
class CompletionResult:
    """Result of a provider call."""

    ok: bool
    draft: ReviewDraft
    error: str | None = None


def _validate_draft(payload: dict, facts: ReviewFacts) -> ReviewDraft:
    """Validate a parsed LLM payload against user facts and tone constraints."""
    rating = int(payload.get("rating") or 0)
    tone = str(payload.get("tone") or facts.tone)
    flags = [str(f) for f in (payload.get("flags") or [])]
    draft_text = str(payload.get("text") or "").strip()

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
        return ReviewDraft(
            text="", tone=tone, rating=rating, flags=flags, ok=False, error="empty_text"
        )
    return ReviewDraft(
        text=draft_text, tone=tone, rating=rating, flags=flags, ok=True, error=None, provider="llm"
    )


class LLMClient:
    """Unified LLM client based on AsyncOpenAI (OpenAI-compatible protocol).

    All supported providers differ only in ``base_url``, ``api_key`` and ``model``.
    """

    def __init__(self, provider_name: str | None = None) -> None:
        self.provider_name = (provider_name or getattr(settings, "LLM_PROVIDER", "groq") or "groq").lower()
        self.base_url = (
            getattr(settings, "LLM_BASE_URL", "")
            or DEFAULT_BASE_URLS.get(self.provider_name, "")
        )
        self.model = (
            getattr(settings, "LLM_MODEL", "")
            or DEFAULT_MODELS.get(self.provider_name, "qwen/qwen3-8b-27b")
        )
        self._client: AsyncOpenAI | None = None

    def _api_key(self) -> str:
        return getattr(settings, "LLM_API_KEY", "") or os.environ.get("LLM_API_KEY", "")

    @property
    def client(self) -> AsyncOpenAI:
        """Lazily create the AsyncOpenAI client with the current API key."""
        if self._client is None:
            key = self._api_key()
            self._client = AsyncOpenAI(api_key=key or "EMPTY", base_url=self.base_url)
        return self._client

    async def complete(self, facts: ReviewFacts) -> CompletionResult:
        """Compose a review draft using the configured provider."""
        if self.provider_name == "template" or not self.base_url:
            draft = _template_compose(facts)
            return CompletionResult(ok=draft.ok, draft=draft)

        try:
            # Ollama may not support response_format in OpenAI-compatible mode.
            # Use it only for providers that do; Ollama receives JSON instruction via system prompt.
            kwargs: dict[str, object] = {
                "model": self.model,
                "temperature": 0.1,
                "max_tokens": 600,
                "messages": [
                    {"role": "system", "content": REVIEW_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": (
                            f"Название товара: {facts.product_name}\n"
                            f"Оценка: {facts.rating}/5\n"
                            f"Плюсы: {facts.likes or '—'}\n"
                            f"Минусы: {facts.dislikes or '—'}\n"
                            f"Фото: {facts.photo_summary or 'нет'}"
                        ),
                    },
                ],
            }
            if self.provider_name != "ollama":
                kwargs["response_format"] = {"type": "json_object"}
            resp = await self.client.chat.completions.create(**kwargs)
            text = (resp.choices[0].message.content or "").strip()
            draft = ReviewDraft(text="", tone=facts.tone, rating=int(facts.rating), ok=False, error="empty_response_from_provider")
            if not text:
                return CompletionResult(ok=False, draft=draft, error="empty_response_from_provider")
            try:
                cleaned = re.sub(r"^\s*```[a-zA-Z0-9]*\s*", "", text.strip())
                cleaned = re.sub(r"\s*```\s*$", "", cleaned.strip())
                payload = json.loads(cleaned)
            except json.JSONDecodeError:
                return CompletionResult(ok=False, draft=draft, error="invalid_json_from_provider")
            draft = _validate_draft(payload, facts)
            draft.provider = self.provider_name
            if not draft.ok:
                return CompletionResult(ok=False, draft=draft, error=draft.error)
            return CompletionResult(ok=True, draft=draft)

        except Exception as exc:
            logger.exception("LLM call failed for provider %s", self.provider_name)
            draft = ReviewDraft(text="", tone=facts.tone, rating=int(facts.rating), ok=False, error=f"provider_error: {exc}")
            return CompletionResult(ok=False, draft=draft, error=f"provider_error: {exc}")
