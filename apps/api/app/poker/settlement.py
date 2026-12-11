"""Pure pot construction and settlement for completed Hold'em hands."""

from collections import defaultdict
from dataclasses import replace

from .errors import InvalidHandStateError
from .evaluator import evaluate_best, winning_five
from .model import (
    MAX_SEAT,
    ActiveHand,
    CompletionReason,
    HandResult,
    PlayerAmount,
    PlayerId,
    PotResult,
    RefundTier,
    TableState,
)


def _clockwise_winners(winner_ids: tuple[PlayerId, ...], hand: ActiveHand) -> tuple[PlayerId, ...]:
    seat_by_id = {player.player_id: player.seat for player in hand.players}
    return tuple(
        sorted(
            winner_ids,
            key=lambda player_id: (seat_by_id[player_id] - hand.dealer_seat - 1) % MAX_SEAT,
        )
    )


def _amounts(values: dict[PlayerId, int]) -> tuple[PlayerAmount, ...]:
    return tuple(PlayerAmount(player_id, amount) for player_id, amount in values.items() if amount)


def settle_hand(table: TableState, reason: CompletionReason) -> TableState:
    """Settle the active hand exactly once and return completed immutable state."""

    hand = table.active_hand
    if hand is None:
        raise InvalidHandStateError("settlement requires an active hand")
    if hand.pot != sum(player.total_contribution for player in hand.players):
        raise InvalidHandStateError("pot does not equal total committed chips")

    live = tuple(player for player in hand.players if not player.folded)
    if reason is CompletionReason.FOLD and len(live) != 1:
        raise InvalidHandStateError("fold settlement requires exactly one live player")
    if reason is CompletionReason.SHOWDOWN and (len(hand.board) != 5 or len(live) < 2):
        raise InvalidHandStateError("showdown requires a complete board and two live players")
    ranks = (
        {}
        if reason is CompletionReason.FOLD
        else {player.player_id: evaluate_best((*hand.board, *player.hole_cards)) for player in live}
    )
    payouts_accumulator: defaultdict[PlayerId, int] = defaultdict(int)
    refunds_accumulator: defaultdict[PlayerId, int] = defaultdict(int)
    refund_tiers: list[RefundTier] = []
    pot_results: list[PotResult] = []
    previous = 0
    levels = sorted(
        {player.total_contribution for player in hand.players if player.total_contribution}
    )
    for level in levels:
        contributors = tuple(
            player for player in hand.players if player.total_contribution >= level
        )
        amount = (level - previous) * len(contributors)
        lower_bound = previous
        previous = level
        if len(contributors) == 1:
            contributor = contributors[0]
            if contributor.folded:
                raise InvalidHandStateError("a folded singleton contribution tier is invalid")
            refunds_accumulator[contributor.player_id] += amount
            refund_tiers.append(RefundTier(contributor.player_id, amount, lower_bound, level))
            continue
        eligible = (
            live
            if reason is CompletionReason.FOLD
            else tuple(player for player in contributors if not player.folded)
        )
        if not eligible:
            raise InvalidHandStateError("a contested pot tier has no eligible winner")
        if reason is CompletionReason.FOLD:
            winners: tuple[PlayerId, ...] = (live[0].player_id,)
        else:
            strongest = max(ranks[player.player_id] for player in eligible)
            tied = tuple(
                player.player_id for player in eligible if ranks[player.player_id] == strongest
            )
            winners = _clockwise_winners(tied, hand)
        share, remainder = divmod(amount, len(winners))
        pot_payouts: list[PlayerAmount] = []
        for index, player_id in enumerate(winners):
            award = share + (1 if index < remainder else 0)
            payouts_accumulator[player_id] += award
            pot_payouts.append(PlayerAmount(player_id, award))
        pot_results.append(
            PotResult(
                amount=amount,
                eligible_player_ids=tuple(player.player_id for player in eligible),
                winner_ids=winners,
                payouts=tuple(pot_payouts),
            )
        )
    payouts = dict(payouts_accumulator)
    refunds = dict(refunds_accumulator)
    pots = tuple(pot_results)

    if sum(payouts.values()) + sum(refunds.values()) != hand.pot:
        raise InvalidHandStateError("settlement does not conserve the pot")
    credits = defaultdict(int, payouts)
    for player_id, amount in refunds.items():
        credits[player_id] += amount
    updated_seats = tuple(
        replace(seat, stack=seat.stack + credits[seat.player_id]) for seat in table.seats
    )
    next_dealer = min(
        (seat for seat in updated_seats if seat.stack > 0),
        key=lambda seat: (seat.seat - hand.dealer_seat - 1) % MAX_SEAT,
        default=None,
    )
    result = HandResult(
        hand_id=hand.hand_id,
        hand_sequence=hand.hand_sequence,
        reason=reason,
        board=hand.board,
        pots=pots,
        payouts=_amounts(payouts),
        refunds=_amounts(refunds),
        refund_tiers=tuple(refund_tiers),
        final_stacks=tuple(PlayerAmount(seat.player_id, seat.stack) for seat in updated_seats),
        showdown_ranks=(
            ()
            if reason is CompletionReason.FOLD
            else tuple(
                (
                    player.player_id,
                    int(ranks[player.player_id].category),
                    ranks[player.player_id].tie_break,
                )
                for player in live
            )
        ),
        showdown_hole_cards=(
            ()
            if reason is CompletionReason.FOLD
            else tuple((player.player_id, player.hole_cards) for player in live)
        ),
        winning_cards=(
            ()
            if reason is CompletionReason.FOLD
            else tuple(
                (
                    player.player_id,
                    winning_five((*hand.board, *player.hole_cards)),
                )
                for player in live
                if player.player_id in payouts
            )
        ),
    )
    return replace(
        table,
        seats=updated_seats,
        active_hand=None,
        completed_hand=result,
        next_dealer_seat=None if next_dealer is None else next_dealer.seat,
        last_completed_hand_id=hand.hand_id,
    )
