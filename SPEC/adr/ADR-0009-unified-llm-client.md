# ADR-0009: Unified LLM Client for Review Draft Generation

## Context
`assistant/review_writer.py` implements `compose_review(facts)` with branches:
- `anthropic` — via `AsyncAnthropic` SDK,
- `openrouter` — via `AsyncOpenAI` with `base_url=openrouter.ai`,
- `template` — offline template without calling a model.

Problems:
1. Adding a new provider (Groq, Ollama, Gemini via OpenAI-compatible endpoint) requires new `elif` branches and duplicates client initialization logic.
2. No single configuration point: model, API key, `base_url` are scattered across branches.
3. Ollama (local model) is not supported, though it is strategically important for bot autonomy and zero limits.

## Decision
1. **Create `assistant/llm_client.py`** with a single `LLMClient` class based on `AsyncOpenAI` (OpenAI-compatible protocol).
2. **All providers** supporting the OpenAI-compatible API (OpenRouter, Groq, Google Gemini via `/openai/`, local Ollama) connect through one client, differing only in `base_url`, `api_key`, and `model`.
3. The client encapsulates:
   - `AsyncOpenAI` initialization with `base_url` and `api_key`;
   - `chat.completions.create` call with `response_format={"type": "json_object"}`;
   - network and response-format error handling;
   - fallback to the template compose when the API is unavailable.
4. `review_writer.py` remains the entry point for the Ozon domain: `compose_review(facts)` calls `llm_client.complete(prompt, schema)` and validates the result via `_validate_draft_payload`.
5. **Anthropic is removed** — not OpenAI-compatible; the project keeps only OpenAI-compatible providers.
6. **Configuration:** `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`. Default provider `groq`, default model `qwen/qwen3-8b-27b`.

## Alternatives Considered
- **A (Minimal):** keep the current implementation, add `groq` as another `elif` branch.
  - Pros: fast, minimal risk.
  - Cons: code duplication, no Ollama support, `elif` chain grows with each provider.
- **B (Unified client — selected):** extract `llm_client.py`, all providers via OpenAI protocol.
  - Pros: clean architecture, Ollama via one line in `.env` (`LLM_BASE_URL=http://localhost:11434/v1`), easy to add models, single SDK (`AsyncOpenAI`).
  - Cons: more code, requires refactoring `review_writer.py` and updating tests.

## Consequences
**Positive:**
- Single configuration point: `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`.
- Ollama support without code changes: `LLM_BASE_URL=http://localhost:11434/v1`.
- Speed: Groq via the same client, response ~0.5 s.
- Easy testing: one mocked client covers all providers.
- One SDK (`AsyncOpenAI`) — fewer dependencies.

**Negative:**
- Requires refactoring `review_writer.py` and updating tests.
- Models must be available in OpenAI-compatible format.

## Acceptance Plan
- [ ] Create `assistant/llm_client.py` with class `LLMClient`.
- [ ] Refactor `assistant/review_writer.py` to call `LLMClient`.
- [ ] Add providers: `groq`, `ollama` (via `base_url`).
- [ ] Update `.env.example` and `config.py`.
- [ ] Tests: `test_review_writer.py` — mock all providers.
- [ ] `ruff check . && pytest -q && make ai-smoke` — green.
