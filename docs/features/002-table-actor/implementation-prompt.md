# Implement Feature 002 — Table Actor

Read `docs/features/002-table-actor/specification.md` and the referenced accepted repository documents. Verify branch `feature/002-table-actor` is based on main containing Feature 001. Inspect the actual current engine API, tests and conventions. If Feature 001 is missing, stop; otherwise proceed directly without a separate planning approval.

Implement the smallest cohesive solution meeting the specification. Reuse the existing pure engine and visibility-aware projections. Use asyncio and existing dependencies. Keep persistence as a small interface plus local/test-only in-memory adapter, with commit-before-adopt/ack semantics. Do not expose an in-memory production endpoint. Do not implement future features or perform unrelated refactoring. Use sensible module names consistent with the repository.

Add focused acceptance tests for concurrency, retries, stale identities/revisions, authorization, failure handling, privacy and lifecycle. Run full pytest, Ruff, mypy and git diff --check using the existing project environment. Perform one focused self-review against the specification; fix blocking correctness/security defects, defer cosmetic improvements. Do not repeat comprehensive reviews or seek approval for routine implementation details. Stop only for a material conflict with accepted architecture or a genuine blocker.

Report changed files, actual gate results, acceptance coverage, remaining MVP integration tasks and any known defects. Do not commit, push or merge until owner approval. Prioritize a playable MVP over speculative abstractions.
