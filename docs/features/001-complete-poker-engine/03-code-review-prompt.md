# Codex — Independent review (read-only)

Use a fresh session if possible. Review the actual diff against the pre-feature baseline, not just the implementation summary. Read repository instructions, specification.md, acceptance-tests.md, accepted plan and normative docs. Inspect source and tests; do not edit, commit or push. Verify baseline selection and preserve unrelated changes.

Prioritize correctness: adversarial turn order, BB option, heads-up, sparse seats, short blinds, incomplete openings, cumulative short raises per player, exact minimum boundaries, all-in calls, no-contest runout, folded contributions, uncalled excess, multi-tier pots, ties/odd chips, settlement idempotence, consecutive hands. Independently calculate payouts and raise rights; inspect whether tests actually exercise reachable states and fail on incorrect behavior. Check immutable input, deterministic replay, integer conservation, card uniqueness, private repr/errors, domain boundaries and compatibility. Inspect for skipped/weakened tests and scope creep.

Run configured full pytest, Ruff and mypy gates if available; report exact commands, exit codes and counts. Trace FR/AC/T to actual tests and identify gaps. Do not infer correctness from passing tests alone.

Output findings first, sorted P0 (corruption/privacy), P1 (rule or regression), P2 (maintainability), P3 (minor). Each finding: file:line, violated requirement, concrete reproducer, expected vs actual, impact and minimal fix recommendation. Separate verified defects from hypotheses. Then list coverage gaps, gate results, residual risks and verdict: APPROVE / REQUEST CHANGES / BLOCKED. Any unresolved P0/P1 or required gate failure blocks merge. No automatic fixes or merge; owner approves remediation and re-review.
