# Codex instructions — Kvartalno Kare

Read [SOURCE_OF_TRUTH.md](SOURCE_OF_TRUTH.md) first on every task; then read the linked authoritative product, architecture and relevant feature documents. Use the actual checkout and its commit as implementation evidence; do not infer completion from an old chat or README.

- Work only in this repository. Do not mix in Eldrion product code, infrastructure, branding or data.
- Start from latest main, use a task branch and PR; never merge, deploy, provision paid resources or run production migrations unless explicitly authorized.
- Preserve the accepted private, invitation-only, virtual-chip-only MVP: one table, 2–8 seats, no real-money features.
- Keep the server authoritative, exactly one live actor owner, transactional idempotent wallet/stack movements, private-card projections, server deadlines and durable recovery. Never weaken access controls to make tests pass.
- Do not use production credentials or data in tests, CI, previews or demos. No secrets in code, docs, frontend, logs or PRs. Use disposable databases/schemas.
- Implementation First, Validation Last: while implementing features, run targeted checks on changed code and critical invariants; record skipped checks. Final release is a separate full validation gate.
- Update SOURCE_OF_TRUTH.md and relevant spec/ADR when changing scope, decisions, status or release gates. Distinguish implemented, validated and deployed; report actual checks and failures.
- Do not silently renumber features, redesign the UI, switch providers or add infrastructure. Document conflicting requirements and ask for product-owner decisions where needed.
