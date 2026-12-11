# Feature 001 — Acceptance fixtures and verification

Use virtual integer chips only. Seat order clockwise 1–8, wrap after 8. Unless stated otherwise blinds 5/10. Use explicit deterministic decks and independent expected results; do not derive expected values using the implementation under test. Pot fixtures may use a pure settlement helper but also exercise equivalent full-hand paths. Each scenario must assert conservation, immutability and correct actor or terminal state.

| Test | FR / AC | Fixture and expected outcome |
|---|---|---|
| T01 | FR01,04,05 / AC01 | Heads-up seats 1 and 5, dealer 1, stacks 100 each. Dealer posts 5, seat 5 posts 10; dealer calls 5, BB checks. Flop actor 5; both check through river. Pot 20, winner stack 110, loser 90 (or 100 each on tie). |
| T02 | FR04 / AC02 | Seats 2,4,8 dealer 8: SB 2, BB 4, actor 8. Postflop first actor 2. Repeat for 2–8 players and sparse seats. |
| T03 | FR04,06 / AC03 | Three players dealer 1, SB 2, BB 3. Dealer folds, SB folds. BB receives 15 including own blind; net +5. No board dealt or private cards revealed by result projection. |
| T04 | FR03,04 / AC04 | Three players dealer calls 10, SB calls 5, BB still has check/raise option. Street cannot advance before BB acts. |
| T05 | FR02,03 / AC05 | Postflop A bets 100, B raises to 250, C calls 250, D all-in 300. Last full increment 150; B/C face 50 and cannot raise, A faces 200 and can raise (minimum target 450). Test each legal query at its actual turn. |
| T06 | FR03 / AC05 | A bets 100, B calls, C all-in 140, D all-in 200. A and B face cumulative 100; rights reopen, minimum raise-to 300. Variant D all-in 199: rights remain closed. |
| T07 | FR03 / AC06 | Three players, BB stack 3, SB posts 5, dealer has 100. Nominal bring-in remains 10 with two funded opponents; BB never acts. Dealer calls 10, SB calls 5. Total pot 23. |
| T08 | FR06 / AC07,08 | Contributions A100 B200 C300, all eligible. Main 300, side 200, C refund 100. A strongest, B next: payouts A300 B200 C0, refund C100. |
| T09 | FR06 / AC09 | A5 B5 C5, C folded, A/B tie; dealer seat 1, A seat 2 B seat 4. Pot 15; A8 B7 C0. |
| T10 | FR06 / AC07 | A50 B100 C150 D150, D folded. Main 200 (A/B/C), side 150 (B/C), side 100 (C only). If A>B>C, payouts A200 B150 C100. D receives zero; no refund because top contributions matched. |
| T11 | FR05 / AC10 | Heads-up A all-in, B still owes chips: no runout until B calls or folds. On call with no further betting, run out exactly five board cards total with three burns; on fold settle without runout. |
| T12 | FR02 / AC11 | Reject wrong actor, unknown player, check facing bet, raise below minimum with chips remaining, over-stack raise, negative/fraction/bool amount, closed-rights all-in raise. Assert original state unchanged. |
| T13 | FR07 / AC12 | Completed hand rejects further action and settlement; stacks unchanged. Between-hands transition retains settled stacks and cannot repay pot. |
| T14 | FR07 / AC13 | Play consecutive hands with unique IDs and exactly consecutive table-scoped hand sequences beginning at 1; rotate dealer to next eligible occupied seat, skip zero stacks, clear board/contributions/flags, and preserve the latest sequence through completion/between-hands transitions. Reject start during an active hand and reject duplicate, decreasing, skipped, nonpositive, boolean, and non-integer sequences without mutation. Validate both ID and sequence on queries/actions. Cover stale commands from the previous and multiple-earlier hands plus A → B → A opaque-ID reuse with distinct sequences. The future persistence layer, not this bounded engine state, enforces global opaque-ID uniqueness. |
| T15 | FR08 / AC14 | Same initial state, deck and recorded commands produce identical states/results across consecutive hands. Seeded generated legal sequences across 2–8 seats; assert conservation, termination, uniqueness and no negative values at each step. Serialize only explicit visibility-aware projections: spectators receive no hole cards, a player receives only their own active hole cards, and no projection contains the remaining deck. |
| T16 | FR05,08 / AC14 | Known ordered deck: verify exact hole-card order per existing start_hand tests, burn/deal offsets, no reuse of any consumed card; no private deck or hole cards in repr/errors. |
| T17 | FR06 / AC09 | Existing evaluator regression: wheel, board plays, kicker, full house, tied best five; use independent explicit expected ranking and payout. |
| T18 | FR03 / AC05 | Under WSOP Live Action No-Limit rules 171–174, an incomplete postflop all-in opening to 4 with nominal BB10 leaves the full-raise increment at 10. Calling 4 is legal; non-all-in raises to 10 or 13 are illegal; an exact short all-in below 14 is legal for a player with raise rights; the minimum full raise-to is 14 and the next minimum is 24. Test player-specific reopening after cumulative short all-ins for players who previously checked or called. Keep this distinct from short preflop blind postings. |
| T19 | FR03,05 / AC10 | Only one funded player remains versus all-in opponent, with no outstanding contested call: no meaningless check or raise; automatic runout. |
| T20 | FR01,02 / AC11,14 | Legal-action query agrees with transitions at boundary values; all advertised actions valid, rejected actions leave input unchanged. |

## Additional checks
- Cover all folded contributors at multiple pot levels, ties in different pots, odd chips with seat wrap, and uncalled excess after a fold. A pot with no eligible winner is invalid state, not permission to award chips arbitrarily; document reachable-state reasoning.
- Verify exact minimum raise boundaries, all-in call smaller than amount owed, all-in exactly equal to call, full all-in raise, and cumulative reopening relative to each player's last action.
- Run existing evaluator exhaustive test without weakening it; report elapsed time or blocker.
- From apps/api in configured Python 3.11 environment: `python -m pytest`, `python -m ruff check .`, `python -m mypy`. Confirm commands against current pyproject. Record exit codes and test counts.
- T05/T06 use a street with enough funded players and stacks to permit the stated actions; construct valid preceding actions or explicit validated fixtures. Do not simulate impossible turn order.
- Report traceability FR/AC/T → test file and test name, including any unresolved fixture or product ambiguity. No release claim from domain tests alone.
