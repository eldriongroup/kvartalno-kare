import { LegalAction, Rank, Suit, TableSeat, TableViewModel, VisibleCard } from '../table-view.model';
import { SnapshotFrame, WireCard, WirePlayer } from './gameplay.protocol';

const RANKS: Record<string, Rank> = {
  '2': '2', '3': '3', '4': '4', '5': '5', '6': '6', '7': '7', '8': '8', '9': '9', '10': '10',
  jack: 'Jack', queen: 'Queen', king: 'King', ace: 'Ace',
};
const SUITS = new Set<Suit>(['clubs', 'diamonds', 'hearts', 'spades']);

const CATEGORIES: Record<number, string> = {
  1: 'High Card', 2: 'One Pair', 3: 'Two Pair', 4: 'Three of a Kind', 5: 'Straight',
  6: 'Flush', 7: 'Full House', 8: 'Four of a Kind', 9: 'Straight Flush',
};

function card(value: WireCard, winning = false): VisibleCard {
  const rank = RANKS[value.rank];
  if (!rank || !SUITS.has(value.suit as Suit)) throw new Error('Invalid card in snapshot.');
  return { rank, suit: value.suit as Suit, winning };
}

function actionLabel(action: string | null, amount: number | null): string | undefined {
  if (!action) return undefined;
  if (action === 'call') return `CALL ${amount ?? 0}`;
  if (action === 'bet') return `BET ${amount ?? 0}`;
  if (action === 'raise_to') return `RAISE TO ${amount ?? 0}`;
  if (action === 'all_in') return 'ALL-IN';
  return action.toUpperCase();
}

function occupied(player: WirePlayer, frame: SnapshotFrame, hand: NonNullable<SnapshotFrame['payload']['table']['active_hand']>): TableSeat {
  const hero = frame.payload.table.viewer_player_id;
  const ownCards = player.player_id === hero && player.hole_cards?.length === 2
    ? { visibility: 'visible' as const, cards: [card(player.hole_cards[0]), card(player.hole_cards[1])] as const }
    : { visibility: 'hidden' as const, count: player.folded ? 0 as const : 2 as const };
  return {
    status: 'occupied', seatNumber: player.seat as TableSeat['seatNumber'], playerId: player.player_id,
    displayName: player.player_id, initials: player.player_id.slice(0, 2).toUpperCase(), stack: player.stack,
    currentContribution: player.street_contribution, dealer: player.seat === hand.dealer_seat,
    smallBlind: player.seat === hand.small_blind_seat, bigBlind: player.seat === hand.big_blind_seat,
    isCurrentTurn: player.seat === hand.current_actor_seat, connection: player.folded ? 'inactive' : 'connected',
    holeCards: ownCards,
    lastAction: actionLabel(player.last_action, player.last_action_amount),
  };
}

function actions(frame: SnapshotFrame): readonly LegalAction[] {
  const legal = frame.payload.table.viewer_legal_actions;
  if (!legal) return [];
  const result: LegalAction[] = [];
  if (legal.can_fold) result.push({ type: 'fold', label: 'Fold' });
  if (legal.can_check) result.push({ type: 'check', label: 'Check' });
  if (legal.call_amount !== null) result.push({ type: 'call', label: `Call ${legal.call_amount}`, amount: legal.call_amount });
  if (legal.min_raise_to !== null && legal.max_raise_to !== null) result.push({
    type: 'raise', label: `Raise to ${legal.min_raise_to}`, amount: legal.min_raise_to, maximum: legal.max_raise_to,
  });
  if (legal.can_all_in) result.push({ type: 'all-in', label: 'All in' });
  return result;
}

export function mapSnapshot(frame: SnapshotFrame): TableViewModel | null {
  const table = frame.payload.table;
  const hand = table.active_hand;
  const hero = table.viewer_player_id;
  if (!hero) return null;
  if (!hand) {
    const result = table.completed_hand;
    const awards = new Map(result?.payouts.map((entry) => [entry.player_id, entry.amount]) ?? []);
    const ranks = new Map(result?.showdown_ranks.map(([playerId, category]) => [playerId, CATEGORIES[category]]) ?? []);
    const revealed = new Map(result?.showdown_hole_cards ?? []);
    const winningByPlayer = new Map(result?.winning_cards ?? []);
    const winningKeys = new Set((result?.winning_cards ?? []).flatMap(([, cards]) => cards.map((item) => `${item.rank}:${item.suit}`)));
    const bySeat = new Map(table.seats.map((player) => [player.seat, player]));
    const seats: TableSeat[] = [];
    for (let seat = 1; seat <= 8; seat += 1) {
      const player = bySeat.get(seat);
      const showdownCards = player ? revealed.get(player.player_id) : undefined;
      const playerWinning = new Set((player ? winningByPlayer.get(player.player_id) : undefined)?.map((item) => `${item.rank}:${item.suit}`) ?? []);
      seats.push(player ? {
        status: 'occupied', seatNumber: seat as TableSeat['seatNumber'], playerId: player.player_id,
        displayName: player.player_id, initials: player.player_id.slice(0, 2).toUpperCase(), stack: player.stack,
        currentContribution: 0, dealer: false, smallBlind: false, bigBlind: false, isCurrentTurn: false,
        connection: 'connected',
        holeCards: showdownCards?.length === 2
          ? { visibility: 'visible', cards: [card(showdownCards[0], playerWinning.has(`${showdownCards[0].rank}:${showdownCards[0].suit}`)), card(showdownCards[1], playerWinning.has(`${showdownCards[1].rank}:${showdownCards[1].suit}`))] }
          : { visibility: 'hidden', count: 0 },
        winner: awards.has(player.player_id), award: awards.get(player.player_id),
        winningCategory: awards.has(player.player_id) ? ranks.get(player.player_id) : undefined,
      } : { status: 'available', seatNumber: seat as TableSeat['seatNumber'] });
    }
    return {
      tableName: 'Local demo table', handDisplayNumber: String(table.hand_sequence), heroPlayerId: hero,
      seats, communityCards: result?.board.map((item) => card(item, winningKeys.has(`${item.rank}:${item.suit}`))) ?? [], totalPot: 0, phase: result ? 'complete' : 'between hands',
      heroTurn: { isActive: false, notification: 'Waiting', actions: [] },
      result: result
        ? `Hand complete · ${result.payouts.map((entry) => `${entry.player_id} +${entry.amount}`).join(', ') || result.reason}`
        : undefined,
    };
  }
  const bySeat = new Map(hand.players.map((player) => [player.seat, player]));
  const seats: TableSeat[] = [];
  for (let seat = 1; seat <= 8; seat += 1) {
    const player = bySeat.get(seat);
    seats.push(player ? occupied(player, frame, hand) : { status: 'available', seatNumber: seat as TableSeat['seatNumber'] });
  }
  return {
    tableName: 'Local demo table', handDisplayNumber: String(hand.hand_sequence), heroPlayerId: hero,
    seats, communityCards: hand.board.map((item) => card(item)), totalPot: hand.pot, phase: hand.phase,
    heroTurn: { isActive: table.viewer_legal_actions !== null, notification: 'Your turn', actions: actions(frame) },
  };
}
