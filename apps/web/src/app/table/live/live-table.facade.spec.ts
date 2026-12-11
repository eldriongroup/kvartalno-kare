import { TestBed } from '@angular/core/testing';
import { GameplaySocketHandlers, GameplayWebsocketService } from './gameplay-websocket.service';
import { ServerFrame, SnapshotFrame } from './gameplay.protocol';
import { LiveTableFacade } from './live-table.facade';

class MockTransport {
  handlers?: GameplaySocketHandlers;
  sent: Record<string, unknown>[] = [];
  disconnected = false;
  connect(_table: string, _ticket: string, handlers: GameplaySocketHandlers): void { this.handlers = handlers; }
  disconnect(): void { this.disconnected = true; }
  send(frame: Record<string, unknown>): boolean { this.sent.push(frame); return true; }
  emit(frame: ServerFrame): void { this.handlers?.frame(frame); }
}

function snapshot(revision: number): SnapshotFrame {
  return { version: 1, type: 'table.snapshot', payload: { revision,
    capabilities: { can_start_hand: false, can_advance_hand: false }, table: {
      hand_sequence: 1, completed_hand: null, viewer_player_id: 'p1', next_dealer_seat: null,
      seats: [{ player_id: 'p1', seat: 1, stack: 95 }, { player_id: 'p2', seat: 5, stack: 90 }],
      viewer_legal_actions: { can_fold: true, can_check: false, call_amount: 5, min_raise_to: 20, max_raise_to: 95, can_all_in: true },
      active_hand: { hand_id: 'h1', hand_sequence: 1, phase: 'preflop', board: [], dealer_seat: 1,
        small_blind_seat: 1, big_blind_seat: 5, current_actor_seat: 1, current_bet: 10, pot: 15,
        players: [
          { player_id: 'p1', seat: 1, stack: 95, street_contribution: 5, total_contribution: 5, folded: false, all_in: false, hole_cards: [{ rank: 'ace', suit: 'spades' }, { rank: 'king', suit: 'hearts' }], last_action: null, last_action_amount: null },
          { player_id: 'p2', seat: 5, stack: 90, street_contribution: 10, total_contribution: 10, folded: false, all_in: false, hole_cards: null, last_action: null, last_action_amount: null },
        ] },
    } } };
}

describe('LiveTableFacade', () => {
  let facade: LiveTableFacade;
  let transport: MockTransport;

  beforeEach(() => {
    transport = new MockTransport();
    TestBed.configureTestingModule({ providers: [LiveTableFacade, { provide: GameplayWebsocketService, useValue: transport }] });
    facade = TestBed.inject(LiveTableFacade);
    facade.connect('fresh-ticket');
    transport.emit(snapshot(1));
  });

  it('keeps controls pending until both accepted ack and authoritative snapshot arrive in either order', () => {
    facade.act({ type: 'call', label: 'Call 5', amount: 5 });
    const commandId = transport.sent[transport.sent.length - 1]?.['command_id'] as string;
    expect(facade.pending()).not.toBeNull();
    transport.emit(snapshot(2));
    expect(facade.pending()).not.toBeNull();
    transport.emit({ version: 1, type: 'command.ack', command_id: commandId,
      payload: { accepted: true, code: 'accepted', revision: 2, resync_required: false, message: null } });
    expect(facade.pending()).toBeNull();

    facade.act({ type: 'check', label: 'Check' });
    const secondId = transport.sent[transport.sent.length - 1]?.['command_id'] as string;
    transport.emit({ version: 1, type: 'command.ack', command_id: secondId,
      payload: { accepted: true, code: 'accepted', revision: 3, resync_required: false, message: null } });
    expect(facade.pending()).not.toBeNull();
    transport.emit(snapshot(3));
    expect(facade.pending()).toBeNull();
  });

  it('ignores stale snapshots and retains uncertain commands across disconnect', () => {
    transport.emit(snapshot(4));
    transport.emit(snapshot(2));
    expect(facade.revision()).toBe(4);
    facade.act({ type: 'call', label: 'Call 5', amount: 5 });
    transport.handlers?.close();
    expect(facade.connection()).toBe('disconnected');
    expect(facade.pending()).not.toBeNull();
    expect(facade.error()).toContain('unknown');
  });
});
