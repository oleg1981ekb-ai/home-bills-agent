"""Unified LLM client for review draft generation (ADR-0009/ADR-0010).

All providers that support an OpenAI-compatible API are handled through a single
``AsyncOpenAI`` instance; the only differences are ``base_url``, ``api_key`` and
``model``.  Ollama (local) is also supported via a ``base_url`` such as
``http://localhost:11434/v1``.

The client provides a template fallback when the API is unavailable or the
response cannot be parsed.

ADR-0010: provider registry + availability probe with TTL cache.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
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

# ADR-0010: Provider registry for per-request selection
# Order matters for UI display (fast first, then quality, then local, then template)
PROVIDERS: dict[str, dict[str, object]] = {
    "groq": {
        "label": "⚡ Groq (быстро)",
        "model": "qwen/qwen3-8b-27b",
        "requires_key": "GROQ_API_KEY",
    },
    "gemini": {
        "label": "🔷 Gemini (Google)",
        "model": "gemini-1.5-flash",
        "requires_key": "GOOGLE_API_KEY",
    },
    "openrouter": {
        "label": "🌐 OpenRouter (Claude)",
        "model": "claude-sonnet-4-5",
        "requires_key": "OPENROUTER_API_KEY",
    },
    "ollama": {
        "label": "💻 Ollama (локально)",
        "model": "qwen2.5-coder:7b",
        "requires_key": None,
        "health": "http://localhost:11434/api/tags",
    },
    "template": {
        "label": "📄 Без модели (шаблон)",
        "model": None,
        "requires_key": None,
    },
}

# Base URLs for OpenAI-compatible providers (ADR-0009)
DEFAULT_BASE_URLS = {
    "openrouter": "https://openrouter.ai/api/v1",
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "ollama": "http://localhost:11434/v1",
}

DEFAULT_MODELS = {
    "openrouter": "claude-sonnet-4-5",
    "groq": "qwen/qwen3-8b-27b",
    "gemini": "gemini-1.5-flash",
    "ollama": "qwen2.5-coder:7b",
}

# ADR-0010: availability cache (provider -> (available: bool, ts: float))
_avail_cache: dict[str, tuple[bool, float]] = {}
_AVAIL_TTL = 60  # seconds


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
    ADR-0010: optional ``base_url``, ``api_key``, ``model`` overrides for
    per-request provider selection.
    """

    def __init__(
        self,
        provider_name: str | None = None,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
    ) -> None:
        self.provider_name = (provider_name or getattr(settings, "LLM_PROVIDER", "groq") or "groq").lower()
        # Only apply global LLM_BASE_URL/LLM_MODEL overrides when the provider
        # matches the configured default (ADR-0010: per-request selection).
        is_default_provider = self.provider_name == (
            getattr(settings, "LLM_PROVIDER", "groq") or "groq"
        ).lower()
        self.base_url = (
            base_url
            or (getattr(settings, "LLM_BASE_URL", "") if is_default_provider else "")
            or DEFAULT_BASE_URLS.get(self.provider_name, "")
        )
        self.model = (
            model
            or (getattr(settings, "LLM_MODEL", "") if is_default_provider else "")
            or DEFAULT_MODELS.get(self.provider_name, "qwen/qwen3-8b-27b")
        )
        self._api_key_override = api_key
        self._client: AsyncOpenAI | None = None

    def _api_key(self) -> str:
        if self._api_key_override is not None:
            return self._api_key_override
        # Map provider to the appropriate env var name
        provider_key_env: dict[str, str] = {
            "groq": "GROQ_API_KEY",
            "gemini": "GOOGLE_API_KEY",
            "openrouter": "OPENROUTER_API_KEY",
        }
        if self.provider_name in provider_key_env:
            env_key = provider_key_env[self.provider_name]
            key = os.environ.get(env_key, "") or getattr(settings, env_key, "")
            if key:
                return key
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


def available_providers() -> list[str]:
    """Return list of provider names that are currently available.

    Probe logic (ADR-0010):
    - Check per-provider TTL cache (60s).
    - For Ollama: check `/api/tags` endpoint reachability + model presence.
    - For key-requiring providers: check the key is set in env/settings.
    - On cache miss, probe once and cache the result for 60s.
    """
    now = time.time()
    result: list[str] = []
    for p, meta in PROVIDERS.items():
        cached = _avail_cache.get(p)
        if cached and now - cached[1] < _AVAIL_TTL:  # TTL 60s still valid
            if cached[0]:
                result.append(p)
            continue
        ok = _probe_provider(p, meta)
        _avail_cache[p] = (ok, now)
        if ok:
            result.append(p)
    return result


def _probe_provider(provider: str, meta: dict[str, object]) -> bool:
    """Probe a single provider for availability.

    - template: always available (no network).
    - groq: check GROQ_API_KEY is set.
    - gemini: check GOOGLE_API_KEY is set.
    - openrouter: check OPENROUTER_API_KEY is set.
    - ollama: check /api/tags endpoint + model list contains the model.
    """
    if provider == "template":
        return True

    # Key-requiring providers: just check if the key environment variable is set
    requires_key = meta.get("requires_key")
    if requires_key:
        key = os.environ.get(requires_key, "")
        if not key:
            # Also check settings
            from home_bills_agent.config import settings as st
            key = getattr(st, requires_key, "") or ""
        return bool(key.strip())

    if provider == "ollama":
        # Check Ollama /api/tags endpoint and model presence
        base_url = meta.get("health", "http://localhost:11434/api/tags")
        try:
            import httpx
            resp = httpx.get(base_url, timeout=3)
            models = resp.json().get("models", [])
            model_names = [m.get("name") for m in models]
            model_meta = meta.get("model", "")
            # Check if the model (prefixed with 'ollama:') is available
            # Ollama API returns model names without the 'ollama:' prefix typically
            return model_meta in model_names or any(model_meta in m for m in model_names)
        except Exception:  # noqa: BLE001
            return False

    return True
