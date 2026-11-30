"""Tests for ADR-0010: Per-Request LLM Provider Selection."""

from __future__ import annotations

import os

# Set test env vars before importing modules that read settings
os.environ["LLM_PROVIDER"] = "groq"
os.environ["GROQ_API_KEY"] = ""
os.environ["GOOGLE_API_KEY"] = ""
os.environ["OPENROUTER_API_KEY"] = ""

from home_bills_agent.assistant.llm_client import (
    DEFAULT_BASE_URLS,
    DEFAULT_MODELS,
    PROVIDERS,
    CompletionResult,
    LLMClient,
    _probe_provider,
    available_providers,
)
from home_bills_agent.config import settings
from home_bills_agent.domains.ozon.preferences import (
    get_user_pref,
    provider_keyboard,
    set_user_pref,
)


def test_providers_registry_structure():
    """PROVIDERS registry has all required providers with labels."""
    assert "groq" in PROVIDERS
    assert "gemini" in PROVIDERS
    assert "openrouter" in PROVIDERS
    assert "ollama" in PROVIDERS
    assert "template" in PROVIDERS

    for meta in PROVIDERS.values():
        assert "label" in meta
        assert "model" in meta
        assert "requires_key" in meta


def test_default_base_urls_includes_gemini():
    """Gemini added to DEFAULT_BASE_URLS."""
    assert "gemini" in DEFAULT_BASE_URLS
    assert DEFAULT_BASE_URLS["gemini"] == "https://generativelanguage.googleapis.com/v1beta/openai"


def test_default_models_includes_gemini():
    """Gemini added to DEFAULT_MODELS."""
    assert "gemini" in DEFAULT_MODELS
    assert DEFAULT_MODELS["gemini"] == "gemini-3.8-flash"


def test_llm_client_gemini_defaults():
    """LLMClient for Gemini resolves default base_url and model."""
    client = LLMClient(provider_name="gemini")
    assert client.base_url == "https://generativelanguage.googleapis.com/v1beta/openai"
    assert client.model == "gemini-3.8-flash"


def test_llm_client_openrouter_defaults():
    """LLMClient for OpenRouter resolves default base_url and model."""
    client = LLMClient(provider_name="openrouter")
    assert client.base_url == "https://openrouter.ai/api/v1"
    assert client.model == "claude-sonnet-4-5"


def test_probe_template_always_available():
    """Template provider is always available."""
    assert _probe_provider("template", PROVIDERS["template"]) is True


def test_probe_key_provider_missing_key():
    """Key-requiring providers unavailable when key missing."""
    # Clear cache
    import home_bills_agent.assistant.llm_client as lc
    lc._avail_cache.clear()
    # Temporarily ensure keys are not set (env + settings)
    os.environ.pop("GROQ_API_KEY", None)
    os.environ.pop("GOOGLE_API_KEY", None)
    os.environ.pop("OPENROUTER_API_KEY", None)
    settings.GROQ_API_KEY = ""
    settings.GOOGLE_API_KEY = ""
    settings.OPENROUTER_API_KEY = ""
    settings.LLM_API_KEY = ""

    assert _probe_provider("groq", PROVIDERS["groq"]) is False
    assert _probe_provider("gemini", PROVIDERS["gemini"]) is False
    assert _probe_provider("openrouter", PROVIDERS["openrouter"]) is False


def test_available_providers_returns_only_available():
    """available_providers() returns only available providers."""
    # Clear cache for deterministic tests
    import home_bills_agent.assistant.llm_client as lc
    lc._avail_cache.clear()
    # Clear both env and settings
    os.environ.pop("GROQ_API_KEY", None)
    os.environ.pop("GOOGLE_API_KEY", None)
    os.environ.pop("OPENROUTER_API_KEY", None)
    settings.GROQ_API_KEY = ""
    settings.GOOGLE_API_KEY = ""
    settings.OPENROUTER_API_KEY = ""
    settings.LLM_API_KEY = ""

    # template is always available, ollama may be available if running
    avail = available_providers()
    assert "template" in avail
    # groq, gemini, openrouter should not be available (no keys)
    assert "groq" not in avail
    assert "gemini" not in avail
    assert "openrouter" not in avail


def test_per_user_preference_persistence():
    """get_user_pref/set_user_pref persist and retrieve provider preference."""
    user_id = "test_user_123"
    # Clear any existing pref
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from home_bills_agent.domains.ozon.models import Base as OzonBase
    from home_bills_agent.domains.ozon.models import OzonUserPref
    from home_bills_agent.storage.db import DEFAULT_DB_PATH

    engine = create_engine(f"sqlite:///{DEFAULT_DB_PATH}", echo=False, future=True)
    OzonBase.metadata.create_all(engine)
    sf = sessionmaker(bind=engine, expire_on_commit=False)
    with sf() as session:
        pref = session.get(OzonUserPref, user_id)
        if pref:
            session.delete(pref)
            session.commit()

    # Test default fallback (no record -> settings.LLM_PROVIDER)
    orig_provider = settings.LLM_PROVIDER
    settings.LLM_PROVIDER = "groq"
    try:
        pref = get_user_pref(user_id)
        assert pref == "groq"
    finally:
        settings.LLM_PROVIDER = orig_provider

    # Set and get
    set_user_pref(user_id, "gemini")
    pref = get_user_pref(user_id)
    assert pref == "gemini"

    # Update
    set_user_pref(user_id, "ollama")
    pref = get_user_pref(user_id)
    assert pref == "ollama"


def test_provider_keyboard_includes_only_available():
    """provider_keyboard shows only available providers."""
    # Clear both env and settings so providers are hermetic
    os.environ.pop("GROQ_API_KEY", None)
    os.environ.pop("GOOGLE_API_KEY", None)
    os.environ.pop("OPENROUTER_API_KEY", None)
    settings.GROQ_API_KEY = ""
    settings.GOOGLE_API_KEY = ""
    settings.OPENROUTER_API_KEY = ""
    settings.LLM_API_KEY = ""

    import home_bills_agent.assistant.llm_client as lc
    lc._avail_cache.clear()

    kb = provider_keyboard("test_user_kb")
    # template always available
    buttons = [btn.text for row in kb.inline_keyboard for btn in row]
    assert any("Без модели" in btn for btn in buttons)
    # Groq/Gemini/OpenRouter not available (no keys)
    assert not any("Groq" in btn for btn in buttons)
    assert not any("Gemini" in btn for btn in buttons)
    assert not any("OpenRouter" in btn for btn in buttons)


def test_provider_keyboard_shows_checkmark_for_preference():
    """provider_keyboard shows checkmark for user's saved preference."""
    user_id = "test_user_checkmark"
    # Set preference
    set_user_pref(user_id, "template")
    kb = provider_keyboard(user_id)
    buttons = [btn.text for row in kb.inline_keyboard for btn in row]
    # template should have checkmark
    assert any("✅" in btn and "Без модели" in btn for btn in buttons)


def test_provider_keyboard_has_back_button():
    """provider_keyboard includes back button."""
    kb = provider_keyboard("test_user_back")
    buttons = [btn.callback_data for row in kb.inline_keyboard for btn in row]
    assert any("ozon:provider:back" == btn for btn in buttons)


def test_compose_review_accepts_provider_override():
    """compose_review accepts provider_name override."""
    import asyncio

    from home_bills_agent.assistant.review_writer import ReviewFacts, compose_review

    async def test():
        facts = ReviewFacts(product_name="Test", rating=5, likes="", dislikes="", tone="short")
        # Using template provider explicitly
        draft = await compose_review(facts, provider_name="template")
        assert draft.ok is True
        assert draft.provider == "template"

    asyncio.run(test())


def test_compose_review_no_silent_fallback_on_error():
    """With fallback_to_template=False, a provider failure is surfaced, not masked."""
    import asyncio
    from unittest.mock import AsyncMock, patch

    from home_bills_agent.assistant.review_writer import (
        ReviewDraft,
        ReviewFacts,
        compose_review,
    )

    facts = ReviewFacts(product_name="Test", rating=5, likes="", dislikes="", tone="short")
    failed = CompletionResult(
        ok=False,
        draft=ReviewDraft(
            text="", tone="short", rating=5, ok=False, error="provider_error: Error code: 503"
        ),
        error="provider_error: Error code: 503",
    )

    async def test():
        with patch(
            "home_bills_agent.assistant.llm_client.LLMClient.complete",
            new=AsyncMock(return_value=failed),
        ):
            draft = await compose_review(
                facts, provider_name="gemini", fallback_to_template=False
            )
            # Must NOT silently return the template draft
            assert draft.ok is False
            assert "503" in (draft.error or "")

    asyncio.run(test())