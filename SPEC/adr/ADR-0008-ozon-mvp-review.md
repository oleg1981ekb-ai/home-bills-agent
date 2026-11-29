# ADR-0008: Ozon Domain MVP — Review Draft Generation Only

## Context
The UX specification for the Ozon domain describes five blocks: price search, price/discount tracking, purchase strategy, review analysis, and review draft generation.

Four of five blocks require Ozon data on prices, sellers, and reviews. Known constraints:
- No public buyer API exists; Statistics API is granted by application (partner access), and approval for a personal bot is not guaranteed.
- Scraping site pages is unstable, depends on anti-bot protection, and may violate Terms of Service.
- ToS and permissible access mode have not been verified.

The "compose review" block does **not** depend on Ozon data: it needs only user-provided inputs. The recognition infrastructure (`assistant/vision.py`) and LLM providers already exist in the project.

**Epistemic constraint:** influence of review tone on platform moderation is not established. This ADR does not rely on any hypothesis about moderation risk.

## Decision
1. **MVP includes only "✍️ Compose review".**
2. **Out of MVP:** price search, tracking, purchase strategy, review analysis, `OzonApiProvider`, and any requests to Ozon. No stubs or buttons for them are created.
3. **Inputs only from user:** product name, rating 1–5, facts (likes/dislikes), tone, optional photo.
4. **Allowed tones configured via env** (pattern: `assistant/vision.py`). MVP includes `short` and `neutral`. Adding a new tone is allowed after review of an exemplary set (manual verification of "user facts → generated text" pairs, ≥10) and recorded in the configuration changelog; a new ADR is not required for tone additions.
5. **LLM uses only user-supplied facts or facts visible on the photo.** Inventing new facts is forbidden; JSON contract contains a `flags` field, code validates the response before showing it to the user.
6. **No publication:** bot returns a draft with "Copy" and "Open Ozon" buttons. `OZON_REAL_POST` flag for reviews is **not** introduced in MVP.
7. **Before generation** the user confirms "received the item and used it".
8. **Daily draft limit:** `OZON_REVIEW_DAILY_LIMIT` (default 3).
9. **FSM minimal:** `COMPOSING_REVIEW` → `REVIEW_READY`.
10. **Storage:** two tables — `ozon_review_drafts` (drafts) and `ozon_events` (journal), following the `ServiceBooking` / `ServiceEvent` pattern.
    LLM provider configured via env (pattern: `assistant/vision.py`), default `anthropic`; fallback provider `template` works offline.

## Alternatives Considered
- **Full domain as specified.** Rejected: four blocks hit unknown data access, large effort with zero verified value.
- **Start with price parser.** Rejected: riskiest and most fragile component, no guaranteed result.
- **Apply for Statistics API.** Deferred: submit application in parallel; decision by separate ADR.
- **Auto-publish review.** Rejected: violates platform rules, account ban risk.
- **Templates only, no LLM.** Kept as fallback provider (`template`).

## Consequences
**Positive:**
- Fast MVP, no dependency on Ozon data, zero ban risk, reuses existing code.
- DRY_RUN-first and fail-closed aligned with ADR-0007.
- Anti-spam measures (receipt confirmation, daily limit, draft status, no auto-publish) provide ethical/legal baseline.

**Negative:**
- Value limited to one function; domain menu stays small.
- Tone expansion requires manual exemplary-set review (not a binary flag flip).

**Risk Mitigation:**
- LLM hallucinating facts → `flags` validation, tests, template fallback.
- User submits review for non-owned order → receipt confirmation, draft status.
- Statistics API access never granted → review trigger remains explicit (see Re-evaluation).
- Tone validation gaps → exemplary-set review gate for new tones.

## Re-evaluation
New ADR (0009) is written upon occurrence of **any** of:
- (a) Statistics API access granted;
- (b) Confirmed stability of price fetching: test series of requests to 5 products over 7 days yields ≥95% successful responses without CAPTCHA or blocking, respecting request limits that will be fixed in ADR-0009.

Until then, price search, tracking, and strategy blocks are **not** implemented.

## Status: Accepted

---
*Aligns with ADR-0007 (DRY_RUN-first) and existing `assistant/vision.py` infrastructure pattern.*