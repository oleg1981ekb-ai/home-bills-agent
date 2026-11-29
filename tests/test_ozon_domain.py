"""Tests for Ozon domain — review draft generation (ADR-0008)."""

from __future__ import annotations

import pytest

from home_bills_agent.assistant.review_writer import (
    ReviewDraft,
    ReviewFacts,
    _template_compose,
    _validate_draft_payload,
    allowed_tones,
    compose_review,
    is_within_daily_limit,
)


def test_allowed_tones_default():
    assert allowed_tones() == ("short", "neutral", "короткий", "нейтральный")


def test_is_within_daily_limit():
    assert is_within_daily_limit(2, 3) is True
    assert is_within_daily_limit(3, 3) is False
    assert is_within_daily_limit(5, 3) is False
    assert is_within_daily_limit(0, 3) is True


def test_template_compose():
    facts = ReviewFacts(product_name="Тест", rating=5, likes="доставка", dislikes="—", tone="short")
    draft = _template_compose(facts)
    assert draft.ok is True
    assert draft.text != ""
    assert draft.provider == "template"
    assert draft.flags == []


def test_validate_draft_invalid_rating():
    facts = ReviewFacts(product_name="Т", rating=5, likes="", dislikes="", tone="neutral")
    bad = '{"text": "t", "tone": "neutral", "rating": 0, "flags": []}'
    result = _validate_draft_payload(bad, facts)
    assert result.ok is False
    assert "invalid_rating" in result.error


def test_validate_draft_tone_not_allowed():
    facts = ReviewFacts(product_name="Т", rating=5, likes="", dislikes="", tone="neutral")
    bad = '{"text": "t", "tone": "enthusiastic", "rating": 5, "flags": []}'
    result = _validate_draft_payload(bad, facts)
    assert result.ok is False
    assert "tone_not_allowed" in result.error


def test_validate_draft_added_facts():
    facts = ReviewFacts(product_name="Т", rating=5, likes="", dislikes="", tone="neutral")
    bad = '{"text": "t", "tone": "neutral", "rating": 5, "flags": ["добавленный факт"]}'
    result = _validate_draft_payload(bad, facts)
    assert result.ok is False
    assert "added_facts" in result.error


def test_validate_draft_ok():
    facts = ReviewFacts(product_name="Т", rating=5, likes="", dislikes="", tone="neutral")
    good = '{"text": "t", "tone": "neutral", "rating": 5, "flags": []}'
    result = _validate_draft_payload(good, facts)
    assert result.ok is True
    assert result.text == "t"
    assert result.rating == 5


@pytest.mark.asyncio
async def test_compose_review_template_provider():
    """When LLM_PROVIDER == template, composer uses the offline template."""
    from home_bills_agent.assistant import llm_client as lc
    from home_bills_agent.assistant import review_writer as rw

    orig = rw.settings.LLM_PROVIDER
    rw.settings.LLM_PROVIDER = "template"
    try:
        client = lc.LLMClient(provider_name="template")
        result = await client.complete(ReviewFacts(product_name="X", rating=3, likes="a", dislikes="b", tone="short"))
        assert result.ok is True
        assert result.draft.provider == "template"
    finally:
        rw.settings.LLM_PROVIDER = orig


@pytest.mark.asyncio
async def test_llm_client_ollama_defaults():
    """LLMClient for Ollama resolves default base_url and model."""
    from home_bills_agent.assistant.llm_client import DEFAULT_BASE_URLS, DEFAULT_MODELS, LLMClient

    client = LLMClient(provider_name="ollama")
    assert client.base_url == "http://localhost:11434/v1"
    assert client.model == "qwen2.5-coder:7b"
    assert DEFAULT_BASE_URLS["ollama"] == "http://localhost:11434/v1"
    assert DEFAULT_MODELS["ollama"] == "qwen2.5-coder:7b"


@pytest.mark.asyncio
async def test_llm_client_ollama_complete_no_response_format():
    """Ollama provider should not pass response_format (not supported / use JSON via prompt)."""
    from unittest.mock import AsyncMock, MagicMock

    from home_bills_agent.assistant.llm_client import LLMClient
    from home_bills_agent.assistant.review_writer import ReviewFacts

    client = LLMClient(provider_name="ollama")
    mock_resp = MagicMock()
    mock_resp.choices = [MagicMock()]
    mock_resp.choices[0].message.content = '{"text": "t", "tone": "short", "rating": 5, "flags": []}'
    client._client = MagicMock()
    client.client.chat.completions.create = AsyncMock(return_value=mock_resp)

    facts = ReviewFacts(product_name="X", rating=5, likes="", dislikes="", tone="short")
    result = await client.complete(facts)
    assert result.ok is True
    assert result.draft.ok is True
    kwargs = client.client.chat.completions.create.call_args.kwargs
    assert "response_format" not in kwargs


@pytest.mark.asyncio
async def test_compose_review_llm_without_keys_falls_back_to_template():
    """Without an API key, composer falls back to the offline template."""
    from home_bills_agent.assistant import llm_client as lc

    client = lc.LLMClient(provider_name="groq")
    # No LLM_API_KEY set -> base_url present but key missing -> should fail and fall back
    await client.complete(ReviewFacts(product_name="X", rating=3, likes="a", dislikes="b"))
    # Since base_url is set for groq, the client will attempt; on error fallback happens in compose_review
    # For the fallback path test we directly check the template compose through compose_review.
    draft = await compose_review(ReviewFacts(product_name="X", rating=3, likes="a", dislikes="b"))
    assert draft.ok is True
    assert draft.provider == "template"


def test_review_draft_fields():
    d = ReviewDraft(text="test", tone="short", rating=5, flags=["ф1"], ok=True, error=None, provider="anthropic")
    assert d.text == "test"
    assert d.tone == "short"
    assert d.rating == 5
    assert d.flags == ["ф1"]
    assert d.ok is True
    assert d.error is None
    assert d.provider == "anthropic"
