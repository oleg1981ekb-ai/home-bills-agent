# ADR-0007: Real Service Booking for Car Domain (DRY_RUN-First)

## Context
The Car Service Agent domain (`domains/car/`) tracks mileage and runs a demo booking flow with `TelegramBookingProvider` and `YclientsBookingProvider`. Users requested real booking at Changan dealer (changan-krd.ru) which has no public API — only an HTML feedback form.

Key risks of direct form POST:
- **Fragile scraping:** site changes (field names, tokens, captcha, layout) silently break submission.
- **ToS violation:** automated form posts often prohibited; IP blocking / legal risk.
- **No delivery confirmation:** HTTP 200 ≠ application received; manager may not be notified; user arrives for service but dealer has no record.

Existing `CAR_DRY_RUN` / `CAR_AUTO_SEND` flags provide a safe default.

## Decision
1. **Split into two independent layers:**
   - `TOKnowledgeBase` — config-driven table: mileage interval → service number → list of works + fluid volumes. Sourced from official manual/service booklet. Versioned, tested, separate from transport.
   - `BookingProvider` abstraction — transport layer. Add `ChanganExpocarProvider` alongside existing providers; same interface (`book(BookingRequest) -> BookingResult`).

2. **DRY_RUN-first (default `CAR_DRY_RUN=true`):**
   - Provider does **no network calls**.
   - Returns `BookingResult(ok=True, provider="changan-dry-run", dry_run=True, message=...)` with a ready-to-send application text + deep-link to dealer form.
   - User copies/clicks → 100% delivery, 0% risk.

3. **Real POST — opt-in only (`CAR_AUTO_SEND=true` + explicit user consent):**
   - Enabled **after** form validation (fields, tokens, anti-bot) and explicit user confirmation.
   - On failure: fallback to DRY_RUN message + link (never silent fail).

4. **No silent spam.** Every submission triggered by explicit "Confirm" button press; logged in `ServiceEvent`.

5. **Decouple from model/mileage answers.** Knowledge base schema is generic; specific Changan model/intervals filled later without blocking config/provider work.

## Consequences
**Positive:**
- Safe first step without external effects.
- Knowledge base independently testable and updatable.
- Transport swappable without UX changes.
- Fallback keeps UX working if dealer form breaks.

**Negative:**
- Real automation deferred.
- Maintenance burden: manual updates to TO table when service schedules change.
- Deep-link doesn't guarantee manager reaction time.

**Risk Mitigation:**
- Fragile form → keep DRY_RUN fallback always available.
- ToS → real POST only after validation and consent.
- Wrong fluid volumes → mandatory source citation; values marked "reference only".

## Alternatives Considered
- **A. Direct POST immediately** — rejected: fragile, ToS risk, no confirmation.
- **B. Message-only without provider abstraction** — rejected: breaks `BookingProvider` pattern, no path to automation.
- **C. Selected: DRY_RUN-first + split knowledge/transport + provider with fallback.**

## Status: Proposed

---
*Aligns with ADR-0006 domain isolation and existing `CAR_DRY_RUN`/`CAR_AUTO_SEND` flags.*