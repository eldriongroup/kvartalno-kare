# Codex — Implementation after explicit plan approval

Proceed only with an explicitly approved plan and resolved product decisions. Read the approved plan, specification.md, acceptance-tests.md, repository instructions and normative architecture/product docs. If the plan is missing or conflicts with current source, stop and report. Check branch/status and preserve unrelated changes. Do not commit or push.

Implement in checkpoints: (1) immutable model/errors and compatible start-hand behavior; (2) legal-action query, betting transitions and street progression; (3) pot settlement and completed result; (4) consecutive hands, deterministic/generated tests and exports. Adapt ordering only with documented reason. Add focused tests alongside each checkpoint and run them before moving on. Use existing evaluator; no duplicate engine or infrastructure imports. Keep all chip math integer and state immutable. No hidden defaults, private-state logging, silent dependency additions or unrelated refactors.

For every transition verify actor eligibility, response obligations, card uniqueness, chip conservation and deterministic output. Treat legal-action query and apply-action as one contract. Ensure short all-ins cannot bypass reopening rules. Separate refunds from contested awards and protect against duplicate settlement. Do not weaken existing tests or substitute implementation-derived expectations for independent fixtures.

If a material ambiguity, failing baseline, conflicting requirement or new dependency arises, stop at the relevant checkpoint and ask for approval. Do not claim completion with unresolved P0 defects. Run all configured pytest (including exhaustive evaluator), Ruff and mypy gates. Report exact commands, exit codes, counts and blockers; no invented results.

Deliver: changed files and rationale; FR/AC/T-to-test mapping; checkpoint results; API changes; numerical examples for reopening and side pots; known limitations and remaining risks; confirmation of scope and no unrelated edits. Mark READY FOR INDEPENDENT REVIEW only when required checks pass. No merge or deployment.
