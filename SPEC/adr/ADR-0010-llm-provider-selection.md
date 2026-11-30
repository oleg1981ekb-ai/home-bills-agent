# ADR-0010: Per-Request LLM Provider Selection for Review Drafts

- **Status:** Proposed (for review)
- **Date:** 2026-11-30
- **Supersedes:** —
- **Related:** ADR-0008 (Ozon MVP), ADR-0009 (Unified LLM Client)

## Context
ADR-0009 introduced a single `LLMClient` where the provider is chosen only by the
static `settings.LLM_PROVIDER` value. To switch provider the operator edits `.env`
and restarts the bot. We now want to add **Google Gemini** and **Anthropic Claude**
alongside `groq`, `openrouter`, and local `ollama`.

Product constraints observed during MVP testing:
1. Local `ollama` is free but slow (a 7B model on CPU takes 30s–5min per draft).
2. `groq` is fast (~0.5s) but rate-limited / paid.
3. Gemini / Claude offer higher quality for creative review text.
4. The same user may want different trade-offs at different times (fast vs. high-quality).

A single global `LLM_PROVIDER` cannot express this: it forces one choice for all users
and all drafts, and requires a restart to change. Users need a lightweight way to pick
the provider/model **at the moment of generating a review**, directly in Telegram.

## Decision
Add an **explicit provider-selection step** to the Ozon review flow:

1. **Provider registry** — extend `LLMClient` with a registry of selectable providers:
   ```python
PROVIDERS = {
    "groq":      {"label": "⚡ Groq (быстро)",        "model": "qwen/qwen3-8b-27b",
                  "requires_key": "GROQ_API_KEY"},
    "ollama":    {"label": "💻 Ollama (локально)",    "model": "qwen2.5-coder:7b",
                  "requires_key": None, "health": "http://localhost:11434/api/tags"},
    "gemini":    {"label": "🔷 Gemini (Google)",      "model": "gemini-1.5-flash",
                  "requires_key": "GOOGLE_API_KEY"},
    "openrouter":{"label": "🌐 OpenRouter",           "model": "claude-sonnet-4-5",
                  "requires_key": "OPENROUTER_API_KEY"},
    "template":  {"label": "📄 Без модели (шаблон)",  "model": None, "requires_key": None},
}
   ```
   **Claude** доступен **только через OpenRouter** (`claude-sonnet-4-5`) — прямой
   Anthropic SDK в MVP **не добавляем** (сохраняем single `AsyncOpenAI` клиент по ADR-0009).

2. **UX step in the Ozon FSM** — после подтверждения чека и перед вводом фактов,
   показываем inline keyboard **только доступных** провайдеров:
   ```
   🤖 Выберите модель для отзыва:
   [⚡ Groq] [💻 Ollama]
   [🔷 Gemini] [📄 Без модели]
   [◀ Назад]
   ```
   Выбор провайдера сохраняется в FSM data и переводит к вводу фактов.

3. **Per-user preference — РЕШЕНО: новая таблица `OzonUserPref`**
   ```
   OzonUserPref(user_id PK, preferred_provider, updated_at)
   ```
   **Почему таблица, а не колонка:**
   - `OzonReviewDraft` — это запись **на каждый черновик** (per-draft), не на пользователя.
     Колонка `preferred_provider` там не сохранит выбор между сессиями.
   - Колонка на `User` (если бы была таблица `users`) — работает, но в проекте нет
     единой таблицы пользователей Telegram; identity — это `user_id` (str).
   - Отдельная таблица `OzonUserPref` — чистое разделение ответственности (preference
     domain отдельно от draft domain), легко расширять (позже добавим `preferred_tone`,
     `preferred_rating_style` и т.п. без миграции основной таблицы).
   - JOIN не проблема: 1 lookup по `user_id` при открытии меню, дальше FSM data.

   **Поведение:** при отсутствии записи fallback на `settings.LLM_PROVIDER`.

4. **Failure handling** — при ошибке выбранного провайдера бот:
   - показывает **именованную ошибку** (например `Groq: invalid API key`),
   - предлагает `[Повторить] [Другой провайдер] [Шаблон]`,
   - **никогда** не публикует (draft-only, DRY_RUN-first).

5. **Provider availability — РЕШЕНО: probe on menu open + TTL cache**
   **Что это значит простыми словами:**
   - «probe» (проба) — это быстрая проверка «жив ли провайдер» (есть ли ключ, отвечает ли
     Ollama `/api/tags`, скачана ли модель).
   - «menu open» — проверяем **один раз, когда пользователь открывает меню `/ozon`**.
     Не при каждом нажатии, чтобы не тормозить UX.
   - «TTL cache» — результат проверки кэшируем на N секунд (например **60 с**), чтобы
     повторное открытие меню в течение минуты не делало лишних сетевых запросов.
   - **Почему не «on demand»:** если проверять только в момент выбора провайдера, то
     ошибка (модель не скачана, Ollama упал) вылезет **после** выбора — пользователь
     уже ввёл факты, а потом узнаёт, что провайдер мёртв. Плохой UX.
   - **Почему не «на каждое действие»:** Ollama `/api/tags` может быть медленным
     (1–3 с), делать это на каждый чекбокс — плохо.
   - **Итог:** кэш на 60 с, инвалидация по явному `[Повторить]`.

   **Псевдокод:**
   ```python
   _cache = {}  # provider -> (available: bool, ts: float)

   def available_providers() -> list[str]:
       now = time.time()
       result = []
       for p, meta in PROVIDERS.items():
           cached = _cache.get(p)
           if cached and now - cached[1] < 60:  # TTL 60s
               if cached[0]:
                   result.append(p)
               continue
           ok = _probe(p, meta)  # key present + (ollama /api/tags + model present)
           _cache[p] = (ok, now)
           if ok:
               result.append(p)
       return result
   ```

6. **Config remains the source of defaults** — `LLM_PROVIDER` / `LLM_MODEL` задают
   дефолт и pre-selected пункт; выбор в боте переопределяет **на один запрос**.

## Alternatives Considered
- **A (.env switch + `/setprovider`):** смена провайдера командой, без рестарта,
  но глобально и не per-request.
  - Pros: минимальный код, низкий риск.
  - Cons: глобальное состояние, нет выбора на каждый черновик, нет multi-user.
- **B (per-request selection in Telegram — selected):** inline keyboard перед генерацией.
  - Pros: контроль пользователя на каждый черновик, discoverability, graceful
    availability/failure UX, без рестарта, multi-user.
  - Cons: лишний FSM-шаг, состояние UI, нужны проверки доступности и персистентность.
- **C (task specialization):** жёсткий провайдер на команду (`/ozon`→ollama и т.д.).
  - Pros: ноль решений от пользователя.
  - Cons: негибко, путает при падении провайдера, не решает «дай выбрать».

## Consequences
**Positive:**
- Пользователь выбирает trade-off (скорость vs качество) на каждый черновик, в чате.
- Multi-user: выбор каждого пользователя независим и запоминается.
- Понятные ошибки вместо тихого template fallback.
- Новый провайдер = запись в registry + ключ, без ветвления в handlers.

**Negative:**
- Ещё один FSM-шаг и новая UI-поверхность.
- Нужны проверки доступности (latency Ollama → кэш).
- Персистентность per-user — новая таблица + миграция.
- Claude — только через OpenRouter (прямой SDK отложен).

**Risks / mitigations:**
- *UI clutter* → показывать только доступные, cap 2 ряда + «Без модели».
- *Медленный Ollama* → метка «медленно», async timeout с дружелюбным сообщением.
- *Устаревший кэш доступности* → TTL 60 с + инвалидация по `[Повторить]`.

## Acceptance Plan
- [ ] Добавить `PROVIDERS` registry + `available_providers()` в `assistant/llm_client.py`.
- [ ] Добавить Gemini base URL/model в `DEFAULT_BASE_URLS` / `DEFAULT_MODELS`.
- [ ] Добавить provider-selection inline keyboard в `domains/ozon/handlers.py` FSM.
- [ ] Персистить per-user выбор (`OzonUserPref`), pre-select при следующем запуске.
- [ ] Обновить `.env.example`: `GOOGLE_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`,
      `ANTHROPIC_API_KEY` (опционально), заметки по провайдерам.
- [ ] Failure UX: именованная ошибка + `[Повторить] [Другой провайдер] [Шаблон]`.
- [ ] Тесты: registry availability (TTL), FSM provider step, fallback on provider error,
      per-user persistence.
- [ ] `ruff check . && pytest -q && make ai-smoke` — зелёные.

## Resolved Decisions (by review)
1. **Claude:** OpenRouter-only в MVP (`claude-sonnet-4-5`). Прямой Anthropic SDK — вне scope.
2. **«Без модели (шаблон)»:** пункт меню (не только fallback).
3. **Per-user preference:** новая таблица `OzonUserPref` (per-user, не per-draft).
4. **Availability:** probe on menu open + TTL cache 60 с, инвалидация по `[Повторить]`.