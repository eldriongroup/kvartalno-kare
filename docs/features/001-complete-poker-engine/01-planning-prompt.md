# Codex — Discovery and planning (no implementation)

Act as a senior Python/domain engineer. Read specification.md and acceptance-tests.md in docs/features/001-complete-poker-engine/, plus the four normative documents referenced by the specification. Read repository instructions (AGENTS.md and applicable nested instructions). Inspect git branch/status, current source, exports, tests and pyproject. Do not modify files, install dependencies, commit, push or implement. Run baseline checks if the environment supports them; report blockers rather than changing the environment silently.

Return a concrete plan with:
1. Baseline: commit, branch, dirty files, existing capabilities and gaps, with file/symbol references. Compare archive assumptions to current main; preserve unrelated user changes.
2. Requirements traceability: every FR, AC and T mapped to existing coverage or planned changes. Identify conflicts with accepted documents and missing decisions; explicitly confirm burn/odd-chip defaults and incomplete opening/short-blind semantics.
3. Domain design: proposed immutable fields, transition signatures, typed errors, hand result and lifecycle; compatibility with existing evaluator/start_hand. Explain how private material remains protected.
4. Betting design: actor selection, BB option, heads-up, short blinds, per-player reopening thresholds, incomplete opening, no-contest runout, minimum raise and exact action amount semantics. Walk through T05–T07 and T18 numerically.
5. Settlement design: contribution tiers, folded money, eligibility, refunds, ties, odd chips, exactly-once completion; independently calculate T08–T10. Explain conservation and termination invariants.
6. Ordered implementation checkpoints with files/symbols, tests and expected gate after each. Prefer existing abstractions, no unrelated refactors or new dependencies. Explain any unavoidable API change.
7. Baseline test/lint/typecheck commands, exit codes, counts and failures. Risk register with severity, mitigation and remaining questions. Distinguish facts, assumptions and proposals.
8. Final readiness verdict: READY FOR OWNER REVIEW or BLOCKED, with exact decisions needed.

Scope is Feature 001 only. No actor, WebSocket, DB, auth, UI, deployment or real-money functionality. Stop after the plan and wait for explicit approval. Do not treat this prompt as implementation authorization.
