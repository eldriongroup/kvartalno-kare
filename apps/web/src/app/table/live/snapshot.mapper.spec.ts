import { SnapshotFrame } from './gameplay.protocol';
import { mapSnapshot } from './snapshot.mapper';

function snapshot(playerCount = 2): SnapshotFrame {
  const players = Array.from({ length: playerCount }, (_, index) => ({
    player_id: `p${index + 1}`, seat: index + 1, stack: 100, street_contribution: index === 0 ? 5 : 10,
    total_contribution: index === 0 ? 5 : 10, folded: false, all_in: false,
    hole_cards: index === 0 ? [{ rank: 'ace', suit: 'spades' }, { rank: 'king', suit: 'hearts' }] : null,
    last_action: index === 1 ? 'call' : null, last_action_amount: index === 1 ? 10 : null,
  }));
  return {
    version: 1, type: 'table.snapshot', payload: { revision: 1, capabilities: { can_start_hand: false, can_advance_hand: false }, table: {
      hand_sequence: 1, completed_hand: null, viewer_player_id: 'p1', next_dealer_seat: null, seats: players.map(({ player_id, seat, stack }) => ({ player_id, seat, stack })),
      viewer_legal_actions: { can_fold: true, can_check: false, call_amount: 5, min_raise_to: 20, max_raise_to: 100, can_all_in: true },
      active_hand: { hand_id: 'h1', hand_sequence: 1, phase: 'preflop', board: [], dealer_seat: 1,
        small_blind_seat: 1, big_blind_seat: 2, current_actor_seat: 1, current_bet: 10, pot: 15, players },
    } },
  };
}

describe('mapSnapshot', () => {
  it.each([2, 5, 8])('normalizes %i players to eight seats and rotates the hero', (count) => {
    const view = mapSnapshot(snapshot(count));
    expect(view?.seats).toHaveLength(8);
    expect(view?.heroPlayerId).toBe('p1');
    expect(view?.seats.filter((seat) => seat.status === 'occupied')).toHaveLength(count);
  });

  it('maps only supplied hero cards and server-provided legal action bounds', () => {
    const view = mapSnapshot(snapshot());
    const hero = view?.seats.find((seat) => seat.status === 'occupied' && seat.playerId === 'p1');
    const opponent = view?.seats.find((seat) => seat.status === 'occupied' && seat.playerId === 'p2');
    expect(hero?.status === 'occupied' && hero.holeCards.visibility).toBe('visible');
    expect(opponent?.status === 'occupied' && opponent.holeCards.visibility).toBe('hidden');
    expect(opponent?.status === 'occupied' && opponent.lastAction).toBe('CALL 10');
    expect(view?.heroTurn.actions).toEqual([
      { type: 'fold', label: 'Fold' }, { type: 'call', label: 'Call 5', amount: 5 },
      { type: 'raise', label: 'Raise to 20', amount: 20, maximum: 100 }, { type: 'all-in', label: 'All in' },
    ]);
  });
});
