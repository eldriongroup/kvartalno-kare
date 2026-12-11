# Feature 003 — WebSocket Multiplayer

## Goal
Connect 2–8 local clients to the same Table Actor and play a complete hand through native FastAPI WebSockets. Deliver a stable versioned transport contract for Feature 004 (Angular live table). Private virtual-chip MVP only.

## Baseline and scope
Read the current repository ADR-001, ADR-002, product decisions, technology stack and Features 001–002. Use the actual merged actor, registry, store, command and projection APIs. Preserve existing health and connection.ready contracts where compatible. Do not duplicate poker rules or actor mutation logic.

This slice is explicitly local/test-only: durable PostgreSQL and real invitation/session authentication are later features. The gameplay endpoint and demo bootstrap must be disabled by default, enabled explicitly for local development/tests, and not enabled in production. Bind local demo server to loopback; reject unapproved browser Origins. Do not accept client-asserted identities, roles, seats or deck data. Use a small injectable server-side identity resolver and local fixture-issued short-lived single-use opaque tickets mapped to trusted CallerContext; consume atomically before accepting. No public ticket minting endpoint, no hardcoded production credentials, no logging tickets. Tests can issue tickets directly through fixtures. Keep the resolver replaceable by Feature 005 authentication. No live spectators.

## Requirements
1. Wire actor registry and shared local store into application lifespan; create one demo table with server-configured seated identities, virtual stacks and blinds. Start/stop actors cleanly. All clients for that table share the same owner. No database or wallet integration. Do not silently create a table on arbitrary client request.
2. Add a versioned gameplay WebSocket route (e.g. /ws/tables/{table_id}); preserve existing /ws handshake if used by Angular. Authenticate and authorize table membership before upgrade; deny unknown, expired or reused tickets, wrong table, non-seated callers and unapproved origins. Admin start/advance requires trusted role; player action identity comes from connection context. Explicit local-only setup and instructions for obtaining demo tickets without a public issuer.
3. Document exact JSON schemas, examples and stable error codes. Use version 1, typed validated envelopes and bounded input size. Client messages: table.start_hand, table.action, table.advance_hand, table.snapshot.request (names may be adapted consistently to existing conventions). State-changing commands include UUID command_id, expected_revision, and normalized payload; action includes hand_id, hand_sequence, action kind and amount when required by engine. Reject unknown versions/types, malformed JSON, invalid fields and impersonation attempts without mutation. Never trust client role, player identity, timestamps or deck. Keep validation errors safe; do not echo raw payload or exception internals.
4. Submit all mutations to existing actor. Acknowledge only its committed result, with command_id, accepted/rejected status, revision and safe code/resync hint. Preserve original outcome on duplicate retry; do not rebroadcast an old mutation or substitute current revision for original outcome. Distinguish temporary unavailable/unknown commit from deterministic rejection. Client retry uses same UUID and payload. No transport-level reimplementation of idempotency.
5. On connect and explicit snapshot request, send a revision-consistent viewer-specific snapshot via existing projection API. After accepted changes, notify all seated connections with viewer-specific snapshots (full snapshots are acceptable and preferred for MVP). Never serialize trusted table state, deck, opponent hole cards or private recovery records. A snapshot revision must describe exactly its own state; if coalescing, label latest revision, not triggering event revision. Ack and snapshot may arrive in either order; document client monotonic revision handling, duplicate/stale snapshot ignore and gap repair by snapshot request. Initial snapshot registration must not lose concurrent committed updates: subscribe before snapshot and suppress stale revisions or use equivalent safe ordering. No historical event replay required.
6. Use one serialized writer per connection with bounded outbound buffering, safe send timeout and cleanup. Slow/broken clients cannot block actor or other clients. On overflow disconnect affected client or coalesce snapshots safely without dropping command acknowledgements silently. Actor callback only schedules/enqueues notification; do not await network writes inside actor. Disconnect removes connection, not seat or stack; reconnect with a fresh ticket obtains current snapshot. Full reconnect grace, timeout/auto-fold and restart recovery deferred. No client mutation outside actor. Bound inbound processing and apply simple configurable per-connection command rate/size limits; no generic middleware framework.
7. First hand admin starts; subsequent hands can be advanced/started manually in this local slice. Automatic next hand, server deadlines, lobby, production authentication, durable storage and recovery remain required before private deployment. Do not implement them here. Keep Angular changes out of scope except essential compatibility fixes to existing handshake; publish protocol examples for Feature 004.

## Acceptance checks
- Existing /health and /ws handshake tests remain green; gameplay disabled by default; local mode explicitly enabled in test fixture.
- Two distinct seated connections receive initial snapshots; admin starts a deterministic hand; both receive correct viewer-specific updates; complete legal hand with expected final stacks/revisions, advance and start second hand.
- Concurrent commands at same revision: only one accepted mutation; identical retry stable, changed-payload retry rejected, no duplicate broadcast/mutation. Invalid action, stale hand/revision, wrong table and impersonation leave state unchanged.
- Missing/invalid/expired/reused ticket, wrong membership/origin and unauthorized admin rejected. No raw identity bypass. Malformed JSON, invalid version/type/fields and oversized messages handled safely.
- Inspect actual serialized frames for privacy: each player sees own allowed cards only; no deck, opponent private cards or trusted recovery state in snapshots, acks, errors or notifications.
- Reconnect with fresh ticket gets latest snapshot; initial subscription race and explicit resync do not leave client stale. Rejected command does not broadcast mutation. Slow/disconnected client does not stall healthy client; shutdown resolves tasks without leaks/hangs.
- Simulated commit failure produces no false accepted ack or mutation broadcast; existing actor semantics preserved. Use deterministic fixtures and bounded test timeouts, not arbitrary sleeps.
- Run full backend pytest, Ruff, mypy and git diff --check; if frontend changed run relevant frontend tests. Provide local two-client smoke instructions and exact protocol examples (including ticket setup) in feature docs. No production deployment yet.

## Implemented version 1 protocol

The local gameplay URL is
`ws://127.0.0.1:8000/ws/tables/demo?ticket=<opaque-ticket>`. The endpoint is
disabled unless `POKER_LOCAL_MULTIPLAYER_ENABLED=1`; startup rejects enabling it
when `APP_ENV=production`. Browser origins must be listed in
`POKER_LOCAL_ALLOWED_ORIGINS` (comma-separated). Tickets are short-lived,
single-use, bound to `demo`, and issued only by the server-side local fixture.
There is deliberately no HTTP ticket issuer.

Every client frame is a JSON object. Unknown fields are rejected. Numeric fields
are JSON integers (booleans are not accepted). State-changing examples are:

```json
{"version":1,"type":"table.start_hand","command_id":"b16a4d16-9094-4f4b-8b12-9ecb7e595c6a","expected_revision":0,"payload":{"dealer_seat":1,"small_blind":5,"big_blind":10}}
{"version":1,"type":"table.action","command_id":"fb64e58e-d890-4503-b8f8-f64b29ee24e1","expected_revision":1,"payload":{"hand_id":"hand-1","hand_sequence":1,"kind":"call","amount":null}}
{"version":1,"type":"table.advance_hand","command_id":"656d6104-d254-4f40-8aed-f73b4999854c","expected_revision":4,"payload":{}}
```

Action `kind` is one of `fold`, `check`, `call`, `bet`, or `raise`; `amount` is
the engine's exact raise-to/bet amount and is otherwise `null`. The server derives
the acting player from the ticket. Client-supplied identity, role, seat, deck, or
timestamp fields are invalid. An explicit resync has no command metadata:

```json
{"version":1,"type":"table.snapshot.request","payload":{}}
```

Server frames use `command.ack`, `table.snapshot`, or `protocol.error`:

```json
{"version":1,"type":"command.ack","command_id":"fb64e58e-d890-4503-b8f8-f64b29ee24e1","payload":{"accepted":true,"code":"accepted","revision":2,"resync_required":false,"message":null}}
{"version":1,"type":"protocol.error","payload":{"code":"invalid_message"}}
```

Stable transport error codes are `malformed_json`, `unsupported_version`,
`unknown_message_type`, `invalid_message`, `unauthorized`, `message_too_large`,
and `rate_limited`. Actor rejection codes are returned unchanged in
`command.ack`. An ack and its resulting snapshot may arrive in either order.
Clients keep the greatest snapshot revision seen, ignore equal/older snapshots,
and request a snapshot when an ack indicates resynchronization or a revision gap.
Retry a command with the same UUID and identical payload; changing a payload while
reusing a UUID is rejected.

Snapshots are full viewer projections: a seated player receives only their own
hole cards. They never contain the deck, another player's cards, or actor recovery
records.

## Local two-client smoke test

This is a developer-only path, not a production deployment configuration.

1. From `apps/api`, run `.venv\\Scripts\\python.exe -m pytest
   tests/realtime/test_multiplayer_websocket.py::test_two_clients_complete_hand_advance_and_start_second_hand
   -v`. This is the runnable two-client smoke test: its in-process fixture enables
   local mode, obtains an admin ticket for player A and a player ticket for player
   B from `app.state.multiplayer`, and connects both clients with an allowed
   `Origin`.
2. Observe both initial snapshots, the admin start, alternating legal player
   commands, viewer-specific card assertions, completed-hand stacks, hand advance,
   and the second hand in the passing test.
3. For manual server work, start Uvicorn on loopback with
   `POKER_LOCAL_MULTIPLAYER_ENABLED=1` and `APP_ENV=development`. The embedding
   developer harness must call `issue_admin_ticket()` and
   `issue_demo_ticket(PlayerId("player-b"))` in the server process, then give each
   ticket only to its matching local client. Do not print or log tickets in shared
   environments.

The in-process ticket step is intentional for Feature 003. A usable browser-facing
ticket/session exchange is owned by Feature 005; exposing the fixture issuer over
HTTP would create an identity bypass.
