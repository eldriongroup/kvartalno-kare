# Implement Feature 003 — WebSocket Multiplayer

Act as a pragmatic senior engineer. Goal: fastest safe path to a playable private virtual-chip MVP, not perfect architecture.

Read specification.md in this directory, accepted ADRs/product/stack docs, Features 001–002 and any AGENTS.md. Inspect current branch/status and actual merged source/tests. Work on feature/003-websocket-multiplayer, never main; preserve unrelated changes. If Feature 002 is missing, stop and report. No separate planning or approval phase for routine decisions.

Implement the specification directly using existing FastAPI, Table Actor, registry, store and projection APIs. Keep changes small and typed. Reuse existing dependencies and test tooling. Prefer full viewer-specific snapshots over event-diff infrastructure. Do not add Redis, database, production auth, UI, timer/recovery framework or unrelated refactors. Local gameplay must be explicitly enabled, fail closed by default, and use server-issued fixture/demo tickets rather than client-asserted identity. Preserve commit-before-ack and private-card boundaries.

Add focused integration tests covering the acceptance checks. Use deterministic hands and bounded waits. Document exact wire message schemas/examples and runnable local two-client smoke steps in specification.md or a short section appended to it; record any necessary naming decisions. Do not weaken existing tests or accepted ADR constraints.

Run full pytest, Ruff, mypy and git diff --check from the correct environment; run frontend checks if touched. Perform one focused self-review for privacy, identity, duplicate mutations, revision ordering, lifecycle and backpressure. Fix blocking defects; record non-blocking improvements for later. Do not start repeated review cycles. Stop only for material architecture conflicts or missing prerequisites, not routine choices.

Report implemented behavior, changed files, acceptance coverage, actual commands/exit codes/test counts, local smoke instructions, remaining production gates and Git status. Verdict READY FOR MERGE or BLOCKED. Do not commit, push or merge until owner approves.
