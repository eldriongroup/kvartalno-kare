# Feature 004 — Live Poker UI

## Goal
Play a complete virtual-chip Texas Hold'em hand from two independent browser contexts, then start another hand, using the existing Angular table UI and Feature 003 WebSocket transport. Optimize for first playable local MVP, not visual perfection. No real money.

## Baseline
Read the current repository ADRs, product decisions, Feature 003 specification and actual protocol/runtime/tests. Use actual wire schemas and local ticket instructions, not guessed message names. Reuse existing standalone Angular table, player-seat, playing-card, action-panel, table-view model and hero-relative seat layout. Keep the existing lobby and health/legacy handshake working. TABLE_PREVIEW may remain an explicit preview/test fixture, never a fallback for a live game. Use Signals and existing Nx conventions; no new state-management framework.

## Requirements
1. Provide an explicitly local development entry to the configured demo table. Use the existing server-issued short-lived single-use tickets; allow manual paste of a fresh ticket if needed. Do not invent a public ticket issuer or accept a client-selected identity/role as authorization. Keep demo disabled by default on backend and production guard intact. Do not put tickets in frontend source, persistent browser storage, logs or page URLs. Pass ticket only through the existing transport handshake. Use the actual dev proxy/origin configuration; keep local backend loopback-only. Document exact setup for two independent browser contexts and fresh tickets.
2. Implement a small typed gameplay WebSocket service (separate from legacy handshake if simpler) and a route-scoped Signals facade. Handle connecting, awaiting snapshot, ready, disconnected/error and resync. Parse/validate incoming envelopes and required snapshot fields at runtime; malformed/unsupported messages must not enable actions or crash UI. Close old sockets, ignore callbacks from obsolete connections, clean up on route exit. Use same-origin dev proxy or explicitly configured allowed endpoint; ws/wss as appropriate.
3. Authoritative snapshots are the only source of game state. Map actual wire card ranks/suits, seats, stacks, contributions, pot, board, hand identity/sequence, phase, current turn, dealer/blinds and result to existing view model. Normalize sparse seats into eight positions and rotate hero to bottom. Show only cards provided by the viewer-specific projection; never infer or retain opponent private cards or previous-hand cards. If optional presence/display names are absent, use neutral labels, not fabricated presence. Clear stale state when switching identity/table. Handle loading, empty and completed states without preview data. Support 2–8 seats in mapping; two-player live demo sufficient here.
4. Wire fold/check/call/raise-to/all-in and any legal opening bet representation to server commands. Render server-provided legal actions and amounts, including capped calls and short all-ins; do not calculate poker legality in Angular. If Feature 003 lacks viewer legal-action metadata, add the smallest server-side projection/protocol extension using existing engine legal_actions, with tests. Use integer chip amounts and explicit raise-to semantics; validate input against supplied bounds, distinguish call amount from raise-to total, and allow all-in only when legal. Disable actions until ready, on opponent turn, pending command, disconnected or resync. No optimistic chip/card/turn mutations. Admin start/advance controls use server-authorized capabilities; if absent add minimal safe metadata or rely on server authorization with clear rejection, never client role claims. Manual advance/start is sufficient; automatic next hand later.
5. Each mutation has a fresh UUID, expected revision from current snapshot, and current hand ID/sequence where required. Keep one in-flight mutation per UI; ack and snapshot can arrive in either order. Do not roll back a newer snapshot on older ack or release controls before authoritative state reaches accepted revision. Ignore stale/duplicate snapshots; full newer snapshots can replace older ones even across revision gaps. On stale rejection request snapshot and show a useful message. On unknown outcome/disconnect retain pending envelope in memory for same-identity reconnect, resync and retry only with identical UUID/payload; never auto-submit a new UUID for uncertain action. Bound waiting time and offer explicit recovery/resync. Never replay pending actions across identities/tables. Clear pending on definitive result; handle rejection without local game mutation.
6. Show pot, stacks, community cards, own cards, current turn, phase, action controls and completion/result (winner/payout/refund as exposed by backend). If completed result lacks needed display data, add only minimal safe server projection fields. Keep layout usable on desktop and phone; no elaborate animations, avatars, chat, wallet, production auth, timers or lobby redesign. Basic connection status and errors are sufficient. Reconnect uses a fresh ticket and current snapshot; full recovery deferred.

## Acceptance checks
- Two independent browser contexts connect to same local table with separate tickets. Admin starts hand; both see consistent board/pot/stacks/turn and only their own private cards. No fixture data in live mode.
- Play legal actions through UI to completion; show correct result and final stacks; manually advance/start next hand; previous cards/actions disappear. Test raise-to and all-in controls and capped call representation.
- Out-of-turn, pending, disconnected and resync controls disabled. Duplicate clicks do not create multiple commands. Stale revision and rejected commands recover without optimistic mutation. Ack-before-snapshot and snapshot-before-ack both work; stale frames cannot roll state back.
- Disconnect/reconnect with fresh ticket restores latest state. Old socket callbacks ignored, pending uncertain action can be retried identically, route cleanup closes socket. Malformed frames handled safely. No tickets in persistent storage or logs.
- Unit tests for mapping (2–8 sparse seats, hero rotation, card privacy), facade/transport lifecycle, revisions, command envelope and action controls. Add one Playwright two-context end-to-end happy path against real local backend using existing fixture/ticket setup; deterministic deck only in test. Use bounded waits, not arbitrary sleeps. If environment cannot run E2E, report blocker and provide exact manual smoke steps; do not claim E2E passed.
- Run existing web unit tests, lint, production build and relevant Playwright checks using repository Nx commands. Run backend pytest/Ruff/mypy if backend changed; git diff --check. Preserve existing tests and contracts. Report actual results and any limitations.

## Out of scope
Production deployment, real authentication/invitations, PostgreSQL/wallet, full lobby, automatic hand progression, action timers, restart recovery, advanced animations and cosmetic polish. Local demo only until later MVP integration gates are complete.

## Implemented local workflow

The live route is `http://localhost:4200/table`; the old fixture-only rendering is
available explicitly at `/table/preview`. The live route stores the pasted ticket
only in component memory, clears the input after connecting, and never uses local
or session storage.

For a deterministic two-browser local session on Windows:

1. In terminal one, run `cd apps/api` followed by
   `.venv\\Scripts\\python.exe -m app.e2e_server`. This loopback-only test server
   enables the demo table and uses the existing ticket resolver to create two
   five-minute, single-use tickets in the ignored transient file
   `apps/web-e2e/.local-tickets.json`. It has no ticket HTTP endpoint and deletes
   the file during graceful shutdown.
2. In terminal two at the repository root, run
   `npm.cmd run nx -- serve web --host localhost`. The existing Angular proxy
   forwards `/ws` to `ws://127.0.0.1:8000`.
3. Open `http://localhost:4200/table` in two independent browser contexts. Read
   the transient JSON file locally, paste the `player-a` ticket into the first
   context and `player-b` into the second, then delete the file. Do not copy the
   tickets into source, logs, persistent browser storage, or a page URL.
4. Player A starts the hand. Use only the enabled server-provided actions in each
   browser. After the result appears, Player A advances and starts hand two.

The automated primary acceptance check performs those steps with isolated browser
contexts and removes the ticket file itself:

```powershell
$env:NX_DAEMON='false'
npm.cmd run nx -- e2e web-e2e --output-style=static --grep "two browser contexts"
```

Other verification commands are:

```powershell
npm.cmd run nx -- test web --output-style=static
npm.cmd run nx -- lint web --output-style=static
npm.cmd run nx -- lint web-e2e --output-style=static
npm.cmd run nx -- build web --configuration=production --output-style=static
cd apps/api
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\ruff.exe check app tests
.venv\Scripts\mypy.exe
```

The deterministic server and transient ticket handoff are test/development tools,
not production authentication. The normal application remains disabled by default
and still rejects local multiplayer when configured as production.
