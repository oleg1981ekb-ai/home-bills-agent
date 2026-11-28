# ADR-0006: Domain Isolation for Car Service Agent

## Context
The home-bills-agent currently supports one domain (Anapa Water). Adding a second independent domain — Car Service Agent for mileage tracking and service booking — requires architectural decisions to prevent logic conflicts between domains (e.g., number input: counter readings vs. mileage). The codebase is tightly coupled to a single domain: global `settings.ACCOUNT_ID`, single `CycleFSM` with billing statuses, and a router that catches any integer via `F.text.regexp(r"^\d+$")`. Introducing car-domain features without isolation would corrupt the water-flow and create technical debt.

## Decision
1. **Create a new isolated `car` domain** at `src/home_bills_agent/domains/car/` with its own models, FSM (`StatesGroup`), router, and scheduler jobs. Do not refactor the existing water domain in this step.
2. **Run the car router in parallel** via `dp.include_router(car_router)` in `main.py`. Order `car_router` **before** the water router to ensure car number inputs are caught first; supplement with `StateFilter` to keep contexts strictly separated.
3. **Do not add Alembic migrations yet.** New tables (`CarProfile`, `MileageLog`, `ServiceBooking`) are added via `Base.metadata.create_all` safely alongside existing `billing_cycles`. No changes to the existing schema.
4. **Expose car-specific config flags** `CAR_DRY_RUN` and `CAR_AUTO_SEND` in `config.py` (defaulting to global `DRY_RUN`/`AUTO_SEND` values for backward compatibility, but decoupled at runtime).
5. **Mark the water domain with a `TODO(migrate-to-domains)` comment** in `main.py` to surface the eventual goal of extracting water into its own package; this prevents the two-codebase pattern from becoming permanent technical debt.
6. **Persist car-events in a dedicated table** separate from `events` (which is `account_id`-scoped for billing). Use `ServiceEvent` or extend `MileageLog` with an `event_type` field; avoid polluting the billing `events` table.

## Consequences
- **Positive:** Car and water flows never clash on integer input; each domain has its own FSM lifecycle; new tables do not affect existing `billing_cycles`; developers can iterate on car features without breaking water; the `TODO` flag makes the migration path explicit.
- **Negative:** Two codebases coexist temporarily; onboarding requires learning both `water/` and `domains/car/` structures; global `SESSION_FACTORY`/`FSM` in scheduler jobs still needs parameterization for car tasks (tracked as a follow-up sub-ADR).
- **Risk Mitigation:** Run `pytest` and `ruff` after each step; the `TODO` comment and router-ordering guard prevent silent regressions.

## Status: Accepted

---
*This ADR replaces the informal “let’s just add car alongside water” approach with explicit isolation guarantees and a migration path.*