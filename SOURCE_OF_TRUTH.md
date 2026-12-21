# Квартално каре — Project Source of Truth

Baseline inspected: main at `813839f24da5304b3019d31bd5e8d82ce4f6f618` (2026-12-21).
Owner: project maintainer. Repository: `eldriongroup/kvartalno-kare`.

## Product and boundaries

Private browser-based No-Limit Texas Hold'em for approximately 10–20 known users, one administrator-managed table, 2–8 seats, invitation-only accounts and virtual chips without monetary value. Desktop/mobile browser support. No payments, wagers of real money, public signup, tournaments, multi-table or native app in MVP. Independent from Eldrion.

## Authoritative documents

- [MVP product decisions](docs/product/mvp-product-decisions.md): accepted product behavior.
- [Technology stack](docs/architecture/tech-and-deployment-stack.md), [ADR-001](docs/architecture/adr-001-polyglot-nx-monorepo.md), [ADR-002](docs/architecture/adr-002-authoritative-poker-table-state.md): architectural decisions.
- [Feature specifications](docs/features): exact feature acceptance criteria; later accepted feature decisions refine earlier high-level plans.
- [Deployment runbook](docs/features/009-deployment-configuration/deployment-runbook.md) and [Release gates](docs/RELEASE.md): operational procedure and release status.
- [AGENTS.md](AGENTS.md): agent workflow. Source code is evidence of behavior, not permission to change product decisions. Resolve conflicting docs explicitly.

## Architecture and invariants

Angular standalone/Signals, RxJS streams, Nx, SCSS/Tailwind; FastAPI/WebSockets, pure Python poker engine, SQLAlchemy/psycopg, PostgreSQL, Alembic. Vercel static frontend, Render native Python backend, dedicated Supabase database. No distributed actor infrastructure yet.

- One FastAPI process, one Uvicorn worker, one active actor for the table, including during releases.
- Actor serializes commands/timeouts; command identity, expected revision, durable commit before adoption/ack, authenticated fresh snapshots and safe restart recovery.
- Wallet and table stack separate; atomic linked ledger entries, conservation, idempotency, no silent balance edits.
- Only server decides cards, rules, deadlines and settlements. Per-player private projection; no hole cards/deck in normal admin, lobby or logs.
- Production uses real durable storage, exact HTTPS/WSS origins, invite-only authorization and single-use tickets. Tests use disposable databases and deterministic fixtures only in tests.

## Feature ledger

Status means evidence exists on inspected main (code/spec), not that every acceptance case has passed. No historical test counts are asserted as current.

| Feature | Repository evidence | Status |
|---|---|---|
| [001 Engine](docs/features/001-complete-poker-engine/specification.md) | app/poker, evaluation/settlement/transition tests | Implemented; final regression pending |
| [002 Table actor](docs/features/002-table-actor/specification.md) | app/table_actor, actor/store tests | Implemented; final regression pending |
| [003 WebSocket multiplayer](docs/features/003-websocket-multiplayer/specification.md) | app/realtime, WebSocket tests | Implemented; final regression pending |
| [004 Live UI](docs/features/004-live-poker-ui/specification.md) | Angular table/live facade, Playwright | Implemented; final regression pending |
| [005 Auth/invitations](docs/features/005-authentication-invitations/specification.md) | app/auth, admin/auth UI | Implemented; final regression pending |
| [006 DB/virtual wallet](docs/features/006-database-virtual-wallet/specification.md) | migrations 0001–0003, PostgreSQL store, ledger tests | Implemented; isolated DB regression pending |
| [007 Lobby/admin](docs/features/007-lobby-administration/specification.md) | app/lobby, lobby/admin UI, migration 0004 | Implemented; DB lifecycle validation pending |
| [008 Reconnect/recovery](docs/features/008-reconnect-recovery/specification.md) | runtime, deadline tests, migration 0005, reconnect facade | Implemented; DB/reconnect validation pending |
| [009 Deployment config](docs/features/009-deployment-configuration/specification.md) | render.yaml, vercel.json, runtime config, runbook | Configured in Git; live deployment unverified/not authorized |

## Current milestone

Final MVP validation and release preparation (not a new gameplay feature). Close the documented blockers before first live release. Keep automatic provider deployments disabled until the release gates are satisfied; do not assume one configured instance prevents overlap during redeployment.

Next: validate CI on GitHub, isolated PostgreSQL migrations/lifecycle/concurrency/recovery, production Angular build, two-player browser E2E and mobile smoke; confirm actual hosting projects, safe single-owner rollout and exact environment settings. Record results in docs/RELEASE.md before enabling rollout.

## Working method

Implementation First, Validation Last. Small scoped changes, targeted checks while developing, one final integration/regression pass. Use PRs from main; explicit release approval. Never report tests as passed unless run.
