# Feature 008 — Reconnect & Recovery

## Goal
Complete the minimal private virtual-chip poker MVP recovery flow. Build on Features 001–007; reuse existing actor, durable PostgreSQL state, authentication, ticket issuance, lobby lifecycle and Angular facade. No new infrastructure.

## Essential acceptance criteria
- On transient socket loss, Angular reconnects with bounded backoff and a fresh authenticated single-use ticket. Stop retries on logout, revoked access or route destruction. Prevent duplicate sockets and obsolete callbacks. Show connection status and disable actions until authoritative resync.
- Reconnect restores the same authenticated player's seat and permitted snapshot, including revision, cards, stack, legal actions and deadline. Never expose private cards or deck. Preserve existing pending-command idempotency; do not blindly replay stale actions.
- Disconnect does not immediately cash out or release a funded seat. Use a configurable grace period (proposed MVP default 120 seconds); after expiry mark disconnected players sit-out at a safe hand boundary using existing actor lifecycle rules. Preserve chips and allow authenticated return. Do not remove active participants mid-hand.
- Server owns action deadlines (proposed configurable default 30 seconds). Publish deadline with authoritative snapshot; client countdown is display-only. At expiry enqueue an internal actor command scoped to the current hand, turn and deadline identity; stale callbacks are no-ops. Auto-check if legal, otherwise fold. Serialize with gameplay and funding commands. Persist deadline and timeout outcome consistently with actor state and revision; no duplicate transitions on retries or races.
- On process restart recover durable active hand, deck continuation, revision, seat/accounting state and deadlines. Re-arm timers and existing next-hand lifecycle scheduling; expired deadlines are processed through the actor. Fail closed on inconsistent state or ambiguous persistence. Do not reset games or reconcile away accounting mismatches.
- Minimal UI for reconnecting/disconnected status and countdown. No redesign.

## Constraints
Preserve Feature 006 atomic funding, chip conservation, authorization, privacy, poker rules and Feature 007 lifecycle. Reuse existing interfaces; adapt to actual repository. Add forward-only migration only if required. Never modify production data destructively. PostgreSQL tests only in isolated schemas. Feature 007 migration 0004 and production build are known deferred checks; do not spend this feature debugging unrelated environment issues. If DB unavailable, record unapplied migrations and unverified behavior; do not claim runtime validation.

## Validation policy
Implementation First, Validation Last. Only targeted checks of changed code: compilation/type checking and focused tests for timeout vs player action, stale timer, reconnect privacy/identity and recovery of persisted deadline where environment permits. No full regression suite, exhaustive engine tests, broad E2E suite or comprehensive review. Record deferred checks for final MVP validation. Fix known critical correctness/security defects; defer polish. No deployment until final validation.
