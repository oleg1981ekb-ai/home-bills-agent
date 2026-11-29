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
    assert allowed_tones() == ("short", "neutral")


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
    """When OZON_REVIEW_PROVIDER == template, composer uses the offline template."""
    from home_bills_agent.assistant import review_writer as rw

    orig = rw.settings.OZON_REVIEW_PROVIDER
    orig_key = rw.settings.ANTHROPIC_API_KEY
    rw.settings.OZON_REVIEW_PROVIDER = "template"
    rw.settings.ANTHROPIC_API_KEY = None
    rw.settings.OPENROUTER_API_KEY = None
    try:
        facts = ReviewFacts(product_name="X", rating=3, likes="a", dislikes="b", tone="short")
        draft = await compose_review(facts)
        assert draft.ok is True
        assert draft.provider == "template"
    finally:
        rw.settings.OZON_REVIEW_PROVIDER = orig
        rw.settings.ANTHROPIC_API_KEY = orig_key
        rw.settings.OPENROUTER_API_KEY = None


@pytest.mark.asyncio
async def test_compose_review_llm_without_keys_falls_back_to_template():
    """Without LLM keys, composer falls back to the offline template."""
    from home_bills_agent.assistant import review_writer as rw

    orig_provider = rw.settings.OZON_REVIEW_PROVIDER
    orig_anthropic = rw.settings.ANTHROPIC_API_KEY
    rw.settings.OZON_REVIEW_PROVIDER = "anthropic"
    rw.settings.ANTHROPIC_API_KEY = None
    rw.settings.OPENROUTER_API_KEY = None
    try:
        facts = ReviewFacts(product_name="X", rating=3, likes="a", dislikes="b")
        draft = await compose_review(facts)
        assert draft.ok is True
        assert draft.provider == "template"
    finally:
        rw.settings.OZON_REVIEW_PROVIDER = orig_provider
        rw.settings.ANTHROPIC_API_KEY = orig_anthropic
        rw.settings.OPENROUTER_API_KEY = None


def test_review_draft_fields():
    d = ReviewDraft(text="test", tone="short", rating=5, flags=["ф1"], ok=True, error=None, provider="anthropic")
    assert d.text == "test"
    assert d.tone == "short"
    assert d.rating == 5
    assert d.flags == ["ф1"]
    assert d.ok is True
    assert d.error is None
    assert d.provider == "anthropic"
