# Feature 009 — Deployment Configuration

## Goal
Prepare the existing private virtual-chip poker MVP for Vercel (Angular), Render (FastAPI) and Supabase PostgreSQL. Configuration only; no live deployment until final MVP validation.

## Essential scope
- Inspect existing Nx build targets and API entry point; reuse them. Provide Vercel build/output configuration and SPA deep-link fallback, preserving static assets. Configure public API and WSS endpoints without embedding secrets.
- Provide Render service configuration with correct dependency installation, production ASGI entry point, host 0.0.0.0, platform PORT, one worker and one instance (single-owner actor). No reload, deterministic fixtures or local multiplayer shortcuts. Reuse health endpoint; readiness must not imply database recovery succeeded if it has not.
- Document required environment variables using actual existing settings names, including database URL, exact frontend origins, production authentication settings and API/WS URLs. Provide safe examples only; keep secrets out of Git and frontend bundles. Use HTTPS/WSS, exact origin validation and existing auth/ticket controls. Production must fail closed if required configuration or durable storage is missing.
- Document Supabase connection using existing SQLAlchemy/psycopg configuration and TLS; use a compatible session connection for migrations and runtime. Document a single controlled Alembic upgrade before application startup, backup and migration verification. Do not run migrations against the application database in this feature. Preserve private-table access restrictions.
- Document operator bootstrap, deployment order, minimal smoke checks and rollback/recovery limitations. Do not expose admin credentials or create public signup. No actual deployment or paid resources.
- Preserve actor transaction atomicity, chip conservation, private-card projection, durable deadlines and recovery. No new gameplay functionality or infrastructure.

## Known deferred blockers (from Features 007–008 reports)
Supabase connectivity; unapplied 0004_lobby_administration and 0005_reconnect_recovery; PostgreSQL lifecycle/concurrency/deadline/restart checks; Angular production build filesystem errors; browser reconnect E2E and full regression. Record these for final validation. Do not claim runtime or release readiness until resolved. Never truncate/drop existing application data; use isolated schemas for integration tests.

## Minimal acceptance
Configuration matches actual repository entry points and build output; no secrets tracked; production uses one authoritative actor process and PostgreSQL; deployment instructions identify prerequisites and deferred blockers. Run only cheap targeted configuration/syntax checks where feasible. No full build or regression suite, broad review, deployment, or migration execution in this phase. Report files changed, checks actually run, blockers and deferred checks concisely.
