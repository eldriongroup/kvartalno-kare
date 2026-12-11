# Feature 001 — Complete Poker Engine

Status: Approved for planning; implementation gated by plan approval | Release: V0.1 | Priority: P0
Branch: `feature/001-complete-poker-engine`

## Objective and baseline
Complete a deterministic, infrastructure-independent No-Limit Texas Hold'em hand for 2–8 players using virtual chips with no monetary value. Baseline: Lesson 7 archive commit `68ec950e330cf239052bda1a9712c24033f33e58`. Verify current main before editing.

Normative references (retain unchanged):
- `docs/product/mvp-product-decisions.md`
- `docs/architecture/adr-001-polyglot-nx-monorepo.md`
- `docs/architecture/adr-002-authoritative-poker-table-state.md`
- `docs/architecture/tech-and-deployment-stack.md`

Existing implementation: `apps/api/app/poker/model.py`, `transition.py`, `evaluator.py`, `errors.py`, `__init__.py`. `start_hand()` validates seats, blinds and ordered deck, posts capped blinds, deals two cards, returns immutable TableState. HandPhase currently contains only PREFLOP; HandPlayer tracks total contribution; ActiveHand has pot and first-to-act but no full betting-round state. Existing evaluator and start-hand tests must remain regression gates. Do not rewrite working evaluator or introduce a second engine.

## Functional requirements
- FR-01: Extend the immutable domain model with street, board, current actor, current street contribution, total contribution, folded/all-in status, current bet, last full raise increment and action/reopening information. Keep private cards and remaining deck out of debug representations. Distinguish hand completion result from active hand.
- FR-02: Provide a pure legal-action query and pure action transition. Suggested names `legal_actions` and `apply_action`; exact signatures are implementation decisions. Support fold, check, call, bet/raise and all-in. Raise amount means total committed on the current street, not increment. Use integer chips only; reject bools, negative amounts, unknown players, wrong turns, illegal checks and invalid raises without changing input state.
- FR-03: Implement standard no-limit minimum bet/raise and reopening rules. A short all-in may increase the amount to call without constituting a full raise; previously acting players regain raise rights only when the cumulative increase they face reaches a full raise. Players who have not acted retain their rights. Track rights per player, not merely a global flag. Calls are capped by stack. A short posted big blind must not silently reduce the nominal preflop bring-in. Document the heads-up and short-blind cases explicitly.
- FR-04: Advance clockwise over occupied eligible seats, skipping folded and all-in players. Preserve the big blind option preflop. Heads-up dealer acts first preflop and last postflop. Close a betting round only after all required responses; equal contributions alone do not prove completion. If only one player remains eligible to win, settle immediately without exposing their cards.
- FR-05: Progress preflop → flop (3 cards) → turn (1) → river (1) → showdown. Reset street contributions and raise state between streets, preserve total contributions. Burn one card before each board street (V0.1 convention). When no further contested betting is possible, run out the board automatically; do not require meaningless checks. If a lone actionable player still owes a call, allow the decision first.
- FR-06: Use the existing evaluator to rank the best five of seven cards. Determine eligibility independently for each pot. Folded contributions remain in pots but folded players cannot win. Return uncalled excess rather than awarding it as a contested pot. Split tied pots using integer arithmetic; V0.1 odd-chip rule: award remainder one chip at a time to tied eligible winners clockwise starting left of dealer. Record per-pot winners, payouts and refunds. No rake or ante.
- FR-07: Apply settlement exactly once within domain state; reject further actions on a completed hand. Return updated stacks and a structured immutable hand result suitable for later persistence and visibility projections. Allow explicit transition back to a between-hands state and starting another hand with a new ID and next eligible dealer. Maintain a monotonically increasing table-scoped `hand_sequence`, beginning at 0 between hands and using 1 for the first hand; each successful start advances exactly once. Active-hand identity is `(hand_id, hand_sequence)`, and action queries/transitions validate both. The future actor coordinates starts and persistence durably stores the sequence and globally enforces opaque-ID uniqueness. The sequence is distinct from command IDs and table revisions and prevents stale actions even if an older opaque ID is reused. Automatic scheduling belongs to later features.
- FR-08: Keep ordered-deck injection for deterministic tests. Production secure shuffle belongs at the trusted server boundary; never accept a deck from a browser. Treat authoritative `TableState` as trusted-server-only recovery state. Public serialization must use an explicit visibility-aware projection that never includes the remaining deck and includes active hole cards only for their owning viewer. Do not expose private state through generic public serialization.

## Invariants
At every accepted transition: all stacks and contributions are nonnegative integers; no duplicated cards; no duplicate seats or player IDs; folded/all-in players cannot act; at most one current actor; sum of table stacks plus unsettled pot equals initial table chips. Pot equals total committed chips before settlement; after settlement no residual pot or double payout. Input state remains unchanged on success and rejection. Same input state and action produce the same result. No wallet mutation inside the engine.

## Acceptance and test matrix
| ID | Scenario | Expected result |
|---|---|---|
| AC01 | Heads-up complete hand | Correct blind and action order, board and settlement |
| AC02 | 3–8 players, sparse seats | Clockwise order and no duplicate cards |
| AC03 | Everyone folds to one player | Immediate settlement; no showdown exposure |
| AC04 | Limped preflop | Big blind retains option |
| AC05 | Full raise, short all-in, cumulative short raises | Correct call amounts, minimum raise and per-player reopening rights |
| AC06 | Short blind and zero-stack participants | Correct nominal bring-in, skip all-in actors, no negative stacks |
| AC07 | All-in with unequal stacks | Main/side pots, eligibility and uncalled excess correct |
| AC08 | Contributions 100/200/300, all eligible | Pots 300 and 200; refund 100 to largest contributor |
| AC09 | Folded contributor and tied winners | Folded chips included; deterministic odd-chip allocation |
| AC10 | All-in runout | Complete board without unnecessary actions; pending call still required |
| AC11 | Illegal or out-of-turn action | Typed domain error; original state unchanged |
| AC12 | Repeated settlement / action after completion | No duplicated payout |
| AC13 | Multiple consecutive hands | Correct dealer progression, clean state and preserved stacks |
| AC14 | Deterministic replay and generated legal sequences | Same outcome, conservation and card uniqueness |

Add focused pytest modules under `apps/api/tests/poker/`. Test full hand sequences, not only isolated helpers. Include independent expected payout calculations, ties, wheel/board-playing cases and regression tests for existing evaluator/start-hand behavior. Use seeded generated sequences or property-based tests; do not silently add dependencies. Run existing exhaustive evaluator suite as well. Report any intentionally changed existing test expectation and why.

## Implementation sequence
1. Inspect baseline and run existing tests. Report failures before changing code.
2. Extend domain model and typed errors; preserve existing public behavior where compatible.
3. Implement legal actions, betting transitions and street progression with tests.
4. Implement settlement and hand result with side-pot and conservation tests.
5. Add multi-hand and deterministic replay tests; update package exports and minimal developer documentation.

## Out of scope
FastAPI routes, WebSockets, actor/queue, authentication, PostgreSQL, wallet ledger, timers, reconnect, frontend, animations, deployment, real-money functionality, tournaments and custom poker variants. No infrastructure redesign. Later actor owns sequencing and persistence; engine must not acknowledge durable commands or manage revisions itself.

## Definition of done
- All acceptance scenarios pass and existing regressions pass.
- `python -m pytest`, `python -m ruff check .`, `python -m mypy` from `apps/api` succeed in configured dev environment (verify actual repo commands).
- No unrelated changes, secrets, network dependencies or infrastructure imports in poker domain.
- Provide changed files, test commands/results, known limitations and any proposed product decision changes.
- Review before merge; this feature alone is not a deployable multiplayer release.

## Product decisions and precedence
The owner approved the expanded package following the recommendation to use burn cards and clockwise odd-chip allocation. Treat these as proposed V0.1 defaults to explicitly confirm in the planning response before implementation; do not silently edit the product document. Existing accepted ADRs and product decisions prevail on conflicts. Timer durations, buy-in limits and sit-out/session scheduling remain later-feature configuration. Current main must be inspected; archive baseline is not proof of current branch state.

## State transition matrix
| State | Input / condition | Result |
|---|---|---|
| Between hands | Valid start with exactly the next hand sequence | Preflop, blinds posted, cards dealt; latest sequence advances once |
| Any betting street | Legal action, responses pending | Same street, next eligible actor |
| Any betting street | One nonfolded player | Completed by fold, no board runout |
| Preflop / flop / turn | Responses complete, contested betting possible | Next street, reset street state |
| Any street | Responses complete, no contested betting possible | Automatic remaining board and showdown |
| River | Responses complete | Showdown and completed result |
| Completed | Explicit between-hands transition | No active hand, settled stacks retained |
| Any state | Invalid command | Typed error, no mutation |

Showdown may be an internal atomic transition; no externally actionable showdown state is required. Automatic transitions terminate in a state with a valid actor or a completed result. No action may target a previous hand. The engine validates both opaque hand ID and monotonic hand sequence. It retains only bounded identity state; the future actor and persistence layer own durable coordination and global opaque-ID uniqueness.

## Action validation matrix
All actions require an active betting street, current actor, nonfolded player with positive stack. Let C be actor street contribution, B current amount to match, S remaining stack, R last full raise increment. Amounts are integer chips; amount-bearing actions use raise-to totals.
| Action | Legal when | Effect |
|---|---|---|
| Fold | Actor faces a bet or can check (allow voluntary fold) | Mark folded; keep committed chips |
| Check | B <= C | No chip movement |
| Call | B > C | Commit min(S, B-C) |
| Bet / raise | Raise rights open; target > B; target <= C+S; meets minimum or is exact short all-in | Commit target-C; update bet and reopening state |
| All-in | S > 0 and equivalent call or legal bet/raise | Commit S; cannot bypass closed raise rights |

No raise when no other nonfolded player can respond with chips. Opening minimum is nominal big blind; a full raise normally increases B by at least R. An incomplete postflop opening all-in below the minimum does not reduce the minimum full-raise increment. Under the selected WSOP Live Action No-Limit semantics (rules 171–174), with a nominal big blind of 10 and an all-in opening to 4, the minimum legal full raise-to is 14; raising to 10 is not a completion and is legal only when it is itself an exact short all-in. A full raise to 14 makes the next minimum raise-to 24. Do not treat every increase as a full raise. Track each player's last faced amount and whether they acted; cumulative increases are evaluated relative to that player. A short posted blind is distinct from an incomplete voluntary opening and is not a voluntary raise. Do not require a player to call an unmatched nominal amount when no opponent can contest it; return unmatched excess at settlement.

## Error contract and model boundaries
Use existing typed domain error hierarchy; extend only as needed. Distinguish invalid state/deck, invalid actor or turn, invalid amount, illegal action, and already-completed/no-active-hand. No raw KeyError/IndexError for expected invalid commands. Do not encode private cards/deck in messages. Keep existing immutable values and evaluator API unless a justified compatibility change is approved. Domain queries must not mutate or perform I/O. Transport serialization, command deduplication and durable revisions belong to later features.

## Verification and traceability
`acceptance-tests.md` is normative alongside this specification. Map FR-01..08 and AC01..14 to named automated tests in the implementation report. For each checkpoint run focused tests, then run all configured gates before review. No skipped, weakened or deleted existing tests without explicit approval. If tooling is unavailable, report the exact command and failure; never report an unexecuted check as passing. Baseline failures must be distinguished from regressions.
