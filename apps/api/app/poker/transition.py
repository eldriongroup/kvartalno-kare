"""Pure deterministic transitions for beginning a Texas Hold'em hand."""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from .errors import (
    HandAlreadyActiveError,
    HandAlreadyCompletedError,
    HandMismatchError,
    IllegalActionError,
    InsufficientPlayersError,
    InvalidActionAmountError,
    InvalidActorError,
    InvalidBlindsError,
    InvalidDealerError,
    InvalidDeckError,
    InvalidHandIdError,
    InvalidHandSequenceError,
    InvalidSeatingError,
    NoActiveHandError,
    UnknownPlayerError,
)
from .model import (
    MAX_SEAT,
    MIN_SEAT,
    ActionKind,
    ActiveHand,
    Card,
    CompletionReason,
    HandId,
    HandPhase,
    HandPlayer,
    LegalActions,
    PlayerAction,
    PlayerId,
    Rank,
    SeatedPlayer,
    Suit,
    TableState,
    standard_deck,
)
from .settlement import settle_hand

_AUTO_HAND_SEQUENCE = object()


def _validate_seating(seats: tuple[SeatedPlayer, ...]) -> None:
    if len(seats) > MAX_SEAT:
        raise InvalidSeatingError("a table cannot contain more than eight seated players")

    for player in seats:
        if type(player.player_id) is not str or not player.player_id.strip():
            raise InvalidSeatingError("player identifiers must be non-blank strings")

    seat_numbers: set[int] = set()
    player_ids: set[str] = set()
    for player in seats:
        if type(player.seat) is not int or not MIN_SEAT <= player.seat <= MAX_SEAT:
            raise InvalidSeatingError("seat numbers must be integers from 1 through 8")
        if player.seat in seat_numbers:
            raise InvalidSeatingError(f"seat {player.seat} is occupied more than once")
        if player.player_id in player_ids:
            raise InvalidSeatingError("a player cannot occupy more than one seat")
        if type(player.stack) is not int or player.stack < 0:
            raise InvalidSeatingError("table stacks must be non-negative integers")
        seat_numbers.add(player.seat)
        player_ids.add(player.player_id)


def _validate_blinds(small_blind: int, big_blind: int) -> None:
    if (
        type(small_blind) is not int
        or type(big_blind) is not int
        or small_blind <= 0
        or small_blind >= big_blind
    ):
        raise InvalidBlindsError("blinds must be positive integers with small blind < big blind")


def _validate_deck(ordered_deck: Sequence[Card]) -> tuple[Card, ...]:
    try:
        deck = tuple(ordered_deck)
    except TypeError as error:
        raise InvalidDeckError("the deck must be an ordered iterable of cards") from error
    if any(
        type(card) is not Card or not isinstance(card.rank, Rank) or not isinstance(card.suit, Suit)
        for card in deck
    ):
        raise InvalidDeckError("the deck contains an invalid card")
    if len(deck) != 52 or len(set(deck)) != 52 or set(deck) != set(standard_deck()):
        raise InvalidDeckError("the deck must contain every standard card exactly once")
    return deck


def _clockwise_orbit_after(seat: int, active_seats: tuple[int, ...]) -> tuple[int, ...]:
    """Return one full orbit after ``seat``; the reference seat is last."""

    return tuple(
        sorted(
            active_seats,
            key=lambda candidate: (candidate - seat - 1) % MAX_SEAT,
        )
    )


def start_hand(
    table: TableState,
    *,
    hand_id: HandId,
    hand_sequence: object = _AUTO_HAND_SEQUENCE,
    dealer_seat: int,
    small_blind: int,
    big_blind: int,
    ordered_deck: Sequence[Card],
) -> TableState:
    """Return a new table with one deterministic hand in the preflop phase.

    The first element of ``ordered_deck`` is dealt first. Cards are dealt one at a
    time clockwise, starting after the dealer, for two complete rounds.
    """

    if table.active_hand is not None:
        raise HandAlreadyActiveError("a hand is already active")
    if table.completed_hand is not None:
        raise HandAlreadyCompletedError("move the completed hand to between-hands state first")

    _validate_seating(table.seats)
    _validate_blinds(small_blind, big_blind)
    deck = _validate_deck(ordered_deck)

    if type(hand_id) is not str or not hand_id.strip():
        raise InvalidHandIdError("hand identifiers must be non-blank strings")
    expected_sequence = table.hand_sequence + 1
    sequence = expected_sequence if hand_sequence is _AUTO_HAND_SEQUENCE else hand_sequence
    if type(sequence) is not int or sequence <= 0 or sequence != expected_sequence:
        raise InvalidHandSequenceError("hand sequence must be the next positive table sequence")
    if table.last_completed_hand_id == hand_id:
        raise InvalidHandIdError("hand identifier must differ from the immediately completed hand")
    if type(dealer_seat) is not int or not MIN_SEAT <= dealer_seat <= MAX_SEAT:
        raise InvalidDealerError("the dealer seat must be an integer from 1 through 8")

    active = tuple(player for player in table.seats if player.stack > 0)
    if len(active) < 2:
        raise InsufficientPlayersError("at least two players with chips are required")
    if len(active) > MAX_SEAT:
        raise InvalidSeatingError("a hand cannot contain more than eight active players")

    active_seats = tuple(player.seat for player in active)
    if dealer_seat not in active_seats:
        raise InvalidDealerError("the dealer seat must belong to an active player")
    if table.next_dealer_seat is not None and dealer_seat != table.next_dealer_seat:
        raise InvalidDealerError("dealer must advance to the next eligible occupied seat")

    after_dealer = _clockwise_orbit_after(dealer_seat, active_seats)
    if len(active) == 2:
        small_blind_seat = dealer_seat
        big_blind_seat = after_dealer[0]
        first_to_act_seat = dealer_seat
    else:
        small_blind_seat = after_dealer[0]
        big_blind_seat = after_dealer[1]
        first_to_act_seat = after_dealer[2]

    contributions = {player.seat: 0 for player in active}
    updated_by_seat = {player.seat: player for player in table.seats}
    for blind_seat, required in (
        (small_blind_seat, small_blind),
        (big_blind_seat, big_blind),
    ):
        player = updated_by_seat[blind_seat]
        posted = min(player.stack, required)
        updated_by_seat[blind_seat] = replace(player, stack=player.stack - posted)
        contributions[blind_seat] += posted

    cards_by_seat: dict[int, list[Card]] = {seat: [] for seat in active_seats}
    deal_order = after_dealer
    dealt = 0
    for _round in range(2):
        for seat in deal_order:
            cards_by_seat[seat].append(deck[dealt])
            dealt += 1

    hand_players = tuple(
        HandPlayer(
            player_id=player.player_id,
            seat=player.seat,
            street_contribution=contributions[player.seat],
            total_contribution=contributions[player.seat],
            all_in=updated_by_seat[player.seat].stack == 0,
            hole_cards=(cards_by_seat[player.seat][0], cards_by_seat[player.seat][1]),
        )
        for player in sorted(active, key=lambda item: item.seat)
    )
    pot = sum(player.contribution for player in hand_players)
    hand = ActiveHand(
        hand_id=hand_id,
        hand_sequence=sequence,
        phase=HandPhase.PREFLOP,
        players=hand_players,
        dealer_seat=dealer_seat,
        small_blind_seat=small_blind_seat,
        big_blind_seat=big_blind_seat,
        first_to_act_seat=first_to_act_seat,
        pot=pot,
        remaining_deck=deck[dealt:],
        current_actor_seat=first_to_act_seat,
        current_bet=big_blind,
        last_full_raise_increment=big_blind,
        nominal_big_blind=big_blind,
    )
    updated_seats = tuple(updated_by_seat[player.seat] for player in table.seats)
    started = replace(
        table,
        seats=updated_seats,
        active_hand=hand,
        hand_sequence=sequence,
        next_dealer_seat=None,
    )
    actionable = tuple(
        player
        for player in hand.players
        if not player.all_in and _seat_stack(started, player.player_id) > 0
    )
    if len(actionable) <= 1:
        return _advance_after_action(started, hand.dealer_seat)
    return started


@dataclass(frozen=True, slots=True)
class _ActionContext:
    hand: ActiveHand
    player: HandPlayer
    stack: int
    to_call: int
    raise_rights: bool
    min_raise_to: int
    max_raise_to: int
    opponent_can_respond: bool


def _seat_stack(table: TableState, player_id: PlayerId) -> int:
    return next(seat.stack for seat in table.seats if seat.player_id == player_id)


def _action_context(
    table: TableState, *, hand_id: HandId, hand_sequence: int, player_id: PlayerId
) -> _ActionContext:
    hand = table.active_hand
    if hand is None:
        if table.completed_hand is not None:
            raise HandAlreadyCompletedError("the hand is already completed")
        raise NoActiveHandError("there is no active hand")
    if type(hand_sequence) is not int or hand_sequence <= 0:
        raise InvalidHandSequenceError("hand sequence must be a positive integer")
    if hand.hand_sequence != hand_sequence:
        raise HandMismatchError("the action targets a different hand sequence")
    if hand.hand_id != hand_id:
        raise HandMismatchError("the action targets a different hand")
    player = next((entry for entry in hand.players if entry.player_id == player_id), None)
    if player is None:
        raise UnknownPlayerError("player is not participating in the active hand")
    if hand.current_actor_seat != player.seat:
        raise InvalidActorError("player is not the current actor")
    stack = _seat_stack(table, player_id)
    if player.folded or player.all_in or stack <= 0:
        raise InvalidActorError("player is not eligible to act")

    actionable = tuple(
        entry
        for entry in hand.players
        if not entry.folded and not entry.all_in and _seat_stack(table, entry.player_id) > 0
    )
    call_target = hand.current_bet
    if len(actionable) == 1:
        opposing_commitment = max(
            (
                entry.street_contribution
                for entry in hand.players
                if not entry.folded and entry != player
            ),
            default=0,
        )
        call_target = min(call_target, opposing_commitment)
    to_call = max(0, call_target - player.street_contribution)
    raise_rights = not player.has_acted or (
        hand.current_bet - player.last_faced_bet >= hand.last_full_raise_increment
    )
    min_raise_to = (
        hand.nominal_big_blind
        if hand.current_bet == 0
        else hand.current_bet + hand.last_full_raise_increment
    )
    max_raise_to = player.street_contribution + stack
    opponent_can_respond = any(
        entry.player_id != player_id
        and not entry.folded
        and not entry.all_in
        and _seat_stack(table, entry.player_id) > 0
        for entry in hand.players
    )
    return _ActionContext(
        hand,
        player,
        stack,
        to_call,
        raise_rights,
        min_raise_to,
        max_raise_to,
        opponent_can_respond,
    )


def legal_actions(
    table: TableState, *, hand_id: HandId, hand_sequence: int, player_id: PlayerId
) -> LegalActions:
    """Return the complete legal action boundary for the current actor."""

    context = _action_context(
        table, hand_id=hand_id, hand_sequence=hand_sequence, player_id=player_id
    )
    can_raise = context.raise_rights and context.opponent_can_respond
    full_raise_available = can_raise and context.max_raise_to >= context.min_raise_to
    all_in_target = context.max_raise_to
    all_in_is_call = all_in_target <= context.hand.current_bet
    all_in_is_raise = all_in_target > context.hand.current_bet and can_raise
    return LegalActions(
        can_fold=True,
        can_check=context.to_call == 0,
        call_amount=min(context.stack, context.to_call) if context.to_call > 0 else None,
        min_raise_to=context.min_raise_to if full_raise_available else None,
        max_raise_to=context.max_raise_to if full_raise_available else None,
        can_all_in=context.stack > 0 and (all_in_is_call or all_in_is_raise),
    )


def _replace_player(hand: ActiveHand, updated: HandPlayer) -> ActiveHand:
    return replace(
        hand,
        players=tuple(
            updated if player.player_id == updated.player_id else player for player in hand.players
        ),
    )


def _next_pending_actor(hand: ActiveHand, table: TableState, after_seat: int) -> int | None:
    pending = tuple(
        player.seat
        for player in hand.players
        if not player.folded
        and not player.all_in
        and _seat_stack(table, player.player_id) > 0
        and (not player.has_acted or player.street_contribution < hand.current_bet)
    )
    if not pending:
        return None
    return _clockwise_orbit_after(after_seat, pending)[0]


def _deal_next_street(hand: ActiveHand) -> ActiveHand:
    if hand.phase is HandPhase.PREFLOP:
        next_phase, count = HandPhase.FLOP, 3
    elif hand.phase is HandPhase.FLOP:
        next_phase, count = HandPhase.TURN, 1
    elif hand.phase is HandPhase.TURN:
        next_phase, count = HandPhase.RIVER, 1
    else:
        return hand
    needed = count + 1
    if len(hand.remaining_deck) < needed:
        raise InvalidDeckError("not enough protected deck cards remain to deal the board")
    board_cards = hand.remaining_deck[1:needed]
    reset_players = tuple(
        replace(
            player,
            street_contribution=0,
            has_acted=False,
            last_faced_bet=0,
        )
        for player in hand.players
    )
    live_seats = tuple(player.seat for player in reset_players if not player.folded)
    postflop_first = _clockwise_orbit_after(hand.dealer_seat, live_seats)[0]
    return replace(
        hand,
        phase=next_phase,
        players=reset_players,
        board=(*hand.board, *board_cards),
        remaining_deck=hand.remaining_deck[needed:],
        first_to_act_seat=postflop_first,
        current_actor_seat=postflop_first,
        current_bet=0,
        last_full_raise_increment=hand.nominal_big_blind,
    )


def _runout(table: TableState) -> TableState:
    hand = table.active_hand
    if hand is None:
        return table
    while hand.phase is not HandPhase.RIVER:
        hand = _deal_next_street(hand)
    terminal = replace(table, active_hand=replace(hand, current_actor_seat=None))
    return settle_hand(terminal, CompletionReason.SHOWDOWN)


def _advance_after_action(table: TableState, after_seat: int) -> TableState:
    hand = table.active_hand
    if hand is None:
        return table
    live = tuple(player for player in hand.players if not player.folded)
    if len(live) == 1:
        return settle_hand(table, CompletionReason.FOLD)

    actionable = tuple(
        player for player in live if not player.all_in and _seat_stack(table, player.player_id) > 0
    )
    if len(actionable) <= 1:
        if actionable:
            actor = actionable[0]
            opposing = max(
                (player.street_contribution for player in live if player != actor), default=0
            )
            if actor.street_contribution < min(hand.current_bet, opposing):
                return replace(table, active_hand=replace(hand, current_actor_seat=actor.seat))
        return _runout(table)

    next_actor = _next_pending_actor(hand, table, after_seat)
    if next_actor is not None:
        return replace(table, active_hand=replace(hand, current_actor_seat=next_actor))
    if hand.phase is HandPhase.RIVER:
        terminal = replace(table, active_hand=replace(hand, current_actor_seat=None))
        return settle_hand(terminal, CompletionReason.SHOWDOWN)

    advanced = replace(table, active_hand=_deal_next_street(hand))
    advanced_hand = advanced.active_hand
    assert advanced_hand is not None
    actionable_after = tuple(
        player
        for player in advanced_hand.players
        if not player.folded and not player.all_in and _seat_stack(advanced, player.player_id) > 0
    )
    if len(actionable_after) < 2:
        return _runout(advanced)
    actor_seat = _clockwise_orbit_after(
        advanced_hand.dealer_seat, tuple(player.seat for player in actionable_after)
    )[0]
    return replace(advanced, active_hand=replace(advanced_hand, current_actor_seat=actor_seat))


def apply_action(
    table: TableState,
    *,
    hand_id: HandId,
    hand_sequence: int,
    player_id: PlayerId,
    action: PlayerAction,
) -> TableState:
    """Apply one legal action without mutating input state."""

    context = _action_context(
        table, hand_id=hand_id, hand_sequence=hand_sequence, player_id=player_id
    )
    legal = legal_actions(table, hand_id=hand_id, hand_sequence=hand_sequence, player_id=player_id)
    if type(action) is not PlayerAction or not isinstance(action.kind, ActionKind):
        raise IllegalActionError("action must be a valid PlayerAction")
    if action.kind is ActionKind.RAISE_TO:
        if type(action.amount) is not int or action.amount < 0:
            raise InvalidActionAmountError("raise-to amount must be a non-negative integer")
    elif action.amount is not None:
        raise InvalidActionAmountError("only raise-to actions accept an amount")

    contribution = 0
    new_bet = context.hand.current_bet
    full_raise = False
    folded = context.player.folded
    if action.kind is ActionKind.FOLD:
        if not legal.can_fold:
            raise IllegalActionError("fold is not legal")
        folded = True
    elif action.kind is ActionKind.CHECK:
        if not legal.can_check:
            raise IllegalActionError("cannot check while facing a bet")
    elif action.kind is ActionKind.CALL:
        if legal.call_amount is None:
            raise IllegalActionError("there is no amount to call")
        contribution = legal.call_amount
    elif action.kind is ActionKind.ALL_IN:
        if not legal.can_all_in:
            raise IllegalActionError("all-in is not legal in the current state")
        contribution = context.stack
        target = context.player.street_contribution + contribution
        if target > new_bet:
            increase = target - new_bet
            full_raise = increase >= context.hand.last_full_raise_increment
            new_bet = target
    else:
        assert action.amount is not None
        target = action.amount
        if target <= context.hand.current_bet:
            raise InvalidActionAmountError("raise-to amount must exceed the current bet")
        if target > context.max_raise_to:
            raise InvalidActionAmountError("raise-to amount exceeds the player's stack")
        if not context.raise_rights or not context.opponent_can_respond:
            raise IllegalActionError("raise rights are closed")
        if target < context.min_raise_to:
            raise InvalidActionAmountError("raise-to amount is below the minimum full raise")
        contribution = target - context.player.street_contribution
        full_raise = True
        new_bet = target

    updated_stack = context.stack - contribution
    updated_seats = tuple(
        replace(seat, stack=updated_stack) if seat.player_id == player_id else seat
        for seat in table.seats
    )
    updated_player = replace(
        context.player,
        street_contribution=context.player.street_contribution + contribution,
        total_contribution=context.player.total_contribution + contribution,
        folded=folded,
        all_in=updated_stack == 0,
        has_acted=True,
        last_faced_bet=new_bet,
        last_action=action.kind,
        last_action_amount=(
            contribution
            if action.kind is ActionKind.CALL
            else action.amount
            if action.kind is ActionKind.RAISE_TO
            else None
        ),
        last_action_was_opening_bet=(
            action.kind is ActionKind.RAISE_TO and context.hand.current_bet == 0
        ),
    )
    updated_hand = _replace_player(context.hand, updated_player)
    updated_hand = replace(
        updated_hand,
        pot=updated_hand.pot + contribution,
        current_bet=new_bet,
        last_full_raise_increment=(
            new_bet - context.hand.current_bet
            if full_raise
            else context.hand.last_full_raise_increment
        ),
    )
    updated_table = replace(table, seats=updated_seats, active_hand=updated_hand)
    return _advance_after_action(updated_table, context.player.seat)


def to_between_hands(table: TableState) -> TableState:
    """Clear exactly one completed result while retaining stacks and dealer progression."""

    if table.active_hand is not None:
        raise HandAlreadyActiveError("cannot move between hands while a hand is active")
    if table.completed_hand is None:
        raise NoActiveHandError("there is no completed hand to clear")
    return replace(table, completed_hand=None)
