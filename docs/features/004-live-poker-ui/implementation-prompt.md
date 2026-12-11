# Implement Feature 004 — Live Poker UI

Read specification.md in this directory, current ADRs/product decisions, Feature 003 docs and actual implementation/tests, and existing Angular table components and Nx targets. Verify branch feature/004-live-poker-ui and preserve existing work. Proceed directly; no separate planning approval.

Our goal is fastest playable private MVP. Reuse existing components and backend. Implement a typed gameplay transport, Signals facade, snapshot mapping, action controls, local ticket entry, result and reconnect/resync flow. Use actual protocol schemas. If necessary add only minimal server-authoritative legal-action/capability/result metadata, with backend tests; do not duplicate poker rules or weaken authentication, privacy or local-only guards. Do not introduce a new framework or unrelated refactoring.

Implement acceptance checks, including real two-browser-context Playwright smoke where environment permits. Run web tests/lint/build and relevant E2E; backend pytest/Ruff/mypy if changed; git diff --check. Perform one focused self-review for blocking gameplay, privacy, revision and connection defects; fix them, defer cosmetic/noncritical issues. Do not repeatedly review or ask for approval of routine decisions. Stop only for material conflict or genuine blocker.

Update feature docs with exact local startup, ticket issuance, browser steps and test commands. Report changed files, implemented behavior, actual test results, whether two-browser hand was demonstrated, limitations and READY FOR MERGE or BLOCKED. Do not commit, push or merge without owner approval.
