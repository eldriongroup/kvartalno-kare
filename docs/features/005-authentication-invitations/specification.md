# Feature 005 — Authentication & Invitations

## Goal
Private invitation-only accounts and normal login, replacing manual gameplay ticket entry for authenticated seated players. Preserve the existing game engine, actor, transport and UI. Virtual chips only. Deliver locally testable integration; production gameplay remains blocked until durable game storage and deployment safeguards are implemented.

## Requirements
1. Read current product decisions, ADRs, stack and Features 001–004. Use actual repository APIs. Implement durable account, invitation and session storage using SQLAlchemy/Alembic and PostgreSQL (isolated test database); do not introduce a second auth provider or generic identity framework. Feature 006 will implement game/wallet persistence, not recreate auth. No production DB credentials in tests. Use stable immutable account identity, unique normalized username, password hash, role (admin/player), and optional avatar from a small safe preset list. Username uniqueness enforced by database. Minimum password length 10, allow passphrases, reasonable upper bound, modern salted Argon2id hash (maintained library); never store/log plaintext. No public registration or social login.
2. Bootstrap first administrator through an explicit local operator CLI/configured one-time command, never public signup or default credentials. Admin-only invitation creation returns a high-entropy opaque one-time link/token, with configurable expiry (default 24h); store token digest, not raw token. Redeem atomically with account creation; concurrent redemption must not create two accounts. Invites cannot grant admin role through client payload. Use URL fragment or equivalent approach avoiding token in server access logs/referrers; clear token after use. Admin recovery invitation for existing account, one-time and expiring; revoke existing sessions on recovery issuance and again on redemption, preserve account identity. No email delivery required; admin shares link manually. Do not expose password hashes or token digests.
3. Login with username/password; issue short-lived opaque bearer access credential (default 60 minutes), stored as digest server-side, in Angular memory only. Logout revokes session. Expiry/revocation enforced server-side. Explicit re-login on reload/expiry is acceptable for earliest MVP, as allowed by product decisions; no refresh cookies or persistent browser token storage in this slice. Rate-limit login, redemption and ticket issuance (bounded state, configurable); generic invalid credential responses. Exact allowed CORS and WS origins; HTTPS/WSS required outside loopback. No secrets in logs, URL query strings, analytics or error payloads.
4. Authenticated ticket issuance endpoint: validate current session and server-owned seat/table authorization, then issue existing short-lived single-use table-bound ticket. Map trusted identity and role to existing CallerContext; never accept client-supplied role/player ID/seat. Ticket consumption must recheck session validity and membership; logout/recovery/expiry invalidate outstanding tickets and active gameplay connections, including command authorization (do not rely solely on initial handshake). Preserve origin validation, rate limits and actor idempotency. Non-seated users cannot receive live game snapshots. No new lobby/seat management or wallet rules; use explicit server-side test/demo seat mapping to real test accounts for integration. Do not enable production gameplay with in-memory game store. Preserve deterministic test server and random deck behavior outside deterministic tests.
5. Angular: login, invite redemption, recovery redemption, minimal admin invitation/recovery screen, logout, route protection and auth-aware gameplay ticket acquisition. No manual ticket entry in normal authenticated flow; existing local E2E demo may retain explicitly isolated manual mode. On reconnect obtain fresh ticket with valid session, otherwise prompt login; never replay credentials into logs. Handle expired/invalid invite, duplicate username, bad credentials, unauthorized role and expired session with clear messages. No redesign of poker UI.
6. Document migrations, bootstrap, environment variables, isolated test DB setup and exact local smoke steps. Keep auth configuration separate from game demo configuration. Do not claim production readiness; game persistence, lobby/seat assignment, timers, recovery and deployment are later work.

## Acceptance criteria
- Admin bootstrap is explicit and repeat-safe; no public registration or client privilege escalation.
- Admin creates invitation, user redeems and logs in; duplicate username and expired/reused invite rejected; concurrent redemption only one success. Passwords and tokens not persisted in plaintext. Accounts survive app restart with PostgreSQL.
- Recovery preserves identity, invalidates old password/session/tickets and rejects reuse; non-admin cannot create invitations or recovery tokens.
- Missing/invalid/expired/revoked access credentials rejected; logout revokes gameplay access including existing sockets. Rate limits and exact origins enforced. No persistent browser bearer storage or secret leakage.
- Authenticated seated users obtain separate tickets automatically; invalid membership, wrong table, replayed/expired tickets and impersonation rejected. Non-seated user receives no live state. Two authenticated browser contexts play a complete hand with private cards protected; reconnect obtains fresh ticket and current snapshot.
- Existing deterministic demo and prior game tests remain green; production gameplay cannot accidentally use demo identities or volatile store. Test normal auth with isolated PostgreSQL, not production.
- Run backend pytest, Ruff, mypy, Angular tests/lint/build and relevant Playwright tests, git diff --check. Report exact commands, results, warnings and any unverified checks. Fix blockers only; no repeated review cycle.

## Local setup and operation

Authentication is enabled only when `DATABASE_URL` is set. Normal gameplay also
requires the explicitly local `POKER_LOCAL_MULTIPLAYER_ENABLED=1`; the existing
production guard prevents the volatile game store from being enabled with
`APP_ENV=production`.

Create an isolated PostgreSQL database (Docker example):

```powershell
docker run --name kvartalno-kare-postgres -e POSTGRES_USER=kvartalno_kare `
  -e POSTGRES_PASSWORD=local-only-password -e POSTGRES_DB=kvartalno_kare `
  -p 5432:5432 -d postgres:17
$env:DATABASE_URL='postgresql+psycopg://kvartalno_kare:local-only-password@127.0.0.1:5432/kvartalno_kare'
```

Install and migrate from `apps/api`:

```powershell
.venv\Scripts\python.exe -m pip install -e ".[dev]"
.venv\Scripts\alembic.exe upgrade head
```

Set local configuration without committing credentials:

```powershell
$env:APP_ENV='development'
$env:AUTH_ALLOWED_ORIGINS='http://localhost:4200'
$env:AUTH_SESSION_TTL_SECONDS='3600'
$env:AUTH_INVITATION_TTL_SECONDS='86400'
$env:POKER_LOCAL_MULTIPLAYER_ENABLED='1'
$env:POKER_LOCAL_ALLOWED_ORIGINS='http://localhost:4200'
```

Bootstrap the first administrator. The command prompts without echoing the
password and is repeat-safe for an existing administrator:

```powershell
.venv\Scripts\python.exe -m app.auth.cli bootstrap-admin admin
.venv\Scripts\python.exe -m app.auth.cli seat-account admin player-a 1
```

After the administrator creates and the player redeems an invitation, seat that
account using another server-owned demo identity:

```powershell
.venv\Scripts\python.exe -m app.auth.cli seat-account player_one player-b 5
```

Start the API and UI in separate terminals:

```powershell
# apps/api
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# repository root
npm.cmd run nx -- serve web --host localhost
```

Open `/login`; administrators use `/admin/invitations`. Invitation and recovery
tokens are returned once in URL fragments, are stored only as SHA-256 digests,
and must be shared privately. Authenticated users enter the table through `/play`,
which obtains the existing single-use gameplay ticket automatically. Access
credentials remain only in Angular memory and reload requires login.

For isolated PostgreSQL tests, create a separate database such as
`kvartalno_kare_test`, migrate it with `DATABASE_URL` pointing only to that
database, and set `AUTH_TEST_DATABASE_URL` to the same URL. Never use a production
URL for tests.

Production remains blocked pending Feature 006 durable game state, deployment
secrets, timers, and recovery safeguards.
