# MVP deployment runbook

## Required configuration

Vercel builds from the repository root using `vercel.json`. Set public, non-secret
`PUBLIC_API_URL=https://<render-host>` and `PUBLIC_WEBSOCKET_URL=wss://<render-host>`. The generated
`runtime-config.js` contains endpoints only. Never place database URLs, tickets, passwords or tokens
in Vercel variables or frontend files.

Render uses `render.yaml`, exactly one instance and one Uvicorn worker. Set these secret or
deployment-specific values in Render:

- `DATABASE_URL`: Supabase PostgreSQL session connection URI using the existing psycopg driver and
  TLS (`postgresql+psycopg://...?...sslmode=require`). Use a connection compatible with long-lived
  transactions; do not use transaction-mode pooling.
- `AUTH_ALLOWED_ORIGINS`: the exact Vercel HTTPS origin, with no wildcard or trailing path.
- `POKER_LOCAL_ALLOWED_ORIGINS`: the same exact Vercel HTTPS origin. Despite the legacy variable
  name, it is the existing WebSocket origin allowlist.

`APP_ENV=production` and `POKER_MULTIPLAYER_ENABLED=1` are mandatory. Production startup fails if
durable PostgreSQL, multiplayer, or exact HTTPS origins are absent. Do not set
`POKER_LOCAL_MULTIPLAYER_ENABLED` in production.

## Controlled release order

1. Resolve the final-validation blockers below and take a Supabase backup.
2. From a controlled operator environment using the session/TLS database URL, run
   `cd apps/api`, `.venv/Scripts/alembic current`, `.venv/Scripts/alembic upgrade head`, then
   `.venv/Scripts/alembic current`. Run this once, separately from application startup.
3. If no administrator exists, run `python -m app.auth.cli bootstrap-admin <username>` with
   `DATABASE_URL` set. The password is read without echo. There is no public signup.
4. Deploy Render with one instance. Require successful startup and `/health` before continuing.
   Startup failure means actor/database recovery did not complete; do not route gameplay traffic.
5. Deploy Vercel with the public HTTPS/WSS endpoint variables. Verify a deep link such as `/login`
   serves the SPA.
6. Smoke-test administrator login, invitation redemption, two funded seats, one complete hand,
   reconnect/resync, automatic next hand, cash-out and table close. Confirm another player never
   receives private cards or wallet data.

Rollback application code without rolling database migrations back destructively. If a commit is
ambiguous or durable state/accounting is inconsistent, stop the single actor service, preserve the
database and recover forward from durable state. Never truncate or reset production tables.

## Final-validation blockers

- Supabase connectivity and application-schema migration verification.
- Unapplied migrations `0004_lobby_administration` and `0005_reconnect_recovery`.
- Isolated PostgreSQL lifecycle, concurrency, deadline and restart recovery tests.
- Angular production build filesystem failure from the development environment.
- Browser reconnect/two-player E2E and the full regression/security validation.

The configuration is not release-ready until every blocker is cleared.
