import { Injectable, OnDestroy, computed, inject, signal } from '@angular/core';
import { LegalAction, TableViewModel } from '../table-view.model';
import { GameplayWebsocketService } from './gameplay-websocket.service';
import { AckFrame, ConnectionState, PendingCommand, ServerFrame, SnapshotFrame } from './gameplay.protocol';
import { mapSnapshot } from './snapshot.mapper';

@Injectable()
export class LiveTableFacade implements OnDestroy {
  private readonly transport = inject(GameplayWebsocketService);
  private readonly snapshot = signal<SnapshotFrame | null>(null);
  private readonly tableId = signal('demo');
  private pendingIdentity: string | null = null;
  private pendingTimeout?: ReturnType<typeof setTimeout>;
  private reconnectTimeout?: ReturnType<typeof setTimeout>;
  private ticketProvider?: () => Promise<string>;
  private reconnectAttempt = 0;
  private destroyed = false;

  readonly connection = signal<ConnectionState>('idle');
  readonly error = signal<string | null>(null);
  readonly pending = signal<PendingCommand | null>(null);
  readonly view = computed<TableViewModel | null>(() => {
    const snapshot = this.snapshot();
    return snapshot ? mapSnapshot(snapshot) : null;
  });
  readonly revision = computed(() => this.snapshot()?.payload.revision ?? -1);
  readonly actionDeadline = computed(() => this.snapshot()?.payload.action_deadline ?? null);
  readonly capabilities = computed(() => this.snapshot()?.payload.capabilities ?? {
    can_start_hand: false, can_advance_hand: false,
  });
  readonly controlsDisabled = computed(() => this.connection() !== 'ready' || this.pending() !== null);

  connect(ticket: string, tableId = 'demo'): void {
    if (!ticket.trim()) { this.error.set('Paste a fresh ticket first.'); return; }
    if (tableId !== this.tableId()) this.clearSession();
    this.tableId.set(tableId);
    this.connection.set('connecting');
    this.error.set(null);
    this.transport.connect(tableId, ticket.trim(), {
      open: () => undefined,
      frame: (frame) => this.receive(frame),
      invalidFrame: () => { this.connection.set('error'); this.error.set('The server sent an invalid frame. Resync required.'); this.requestSnapshot(); },
      close: () => { this.connection.set('disconnected'); if (this.pending()) this.error.set('Action outcome is unknown. Reconnecting and resyncing.'); this.scheduleReconnect(); },
    });
  }

  enableReconnect(provider: () => Promise<string>): void { this.ticketProvider = provider; }

  disconnect(): void {
    this.ticketProvider = undefined;
    if (this.reconnectTimeout) clearTimeout(this.reconnectTimeout);
    this.transport.disconnect();
    this.connection.set('disconnected');
  }

  requestSnapshot(): void {
    if (!this.transport.send({ version: 1, type: 'table.snapshot.request', payload: {} })) {
      this.error.set('Reconnect with a fresh ticket to resync.');
    }
  }

  act(action: LegalAction, raiseTo?: number): void {
    const snapshot = this.snapshot();
    const hand = snapshot?.payload.table.active_hand;
    if (!snapshot || !hand || this.controlsDisabled()) return;
    const kind = action.type === 'all-in' ? 'all_in' : action.type === 'raise' ? 'raise_to' : action.type;
    const amount = action.type === 'raise' ? raiseTo ?? action.amount : null;
    this.submit({
      version: 1, type: 'table.action', command_id: crypto.randomUUID(),
      expected_revision: snapshot.payload.revision,
      payload: { hand_id: hand.hand_id, hand_sequence: hand.hand_sequence, kind, amount },
    });
  }

  startHand(): void {
    const snapshot = this.snapshot();
    if (!snapshot || !this.capabilities().can_start_hand || this.controlsDisabled()) return;
    const occupied = snapshot.payload.table.seats.map((seat) => seat.seat).sort((a, b) => a - b);
    this.submit({
      version: 1, type: 'table.start_hand', command_id: crypto.randomUUID(),
      expected_revision: snapshot.payload.revision,
      payload: { dealer_seat: snapshot.payload.table.next_dealer_seat ?? occupied[0] ?? 1, small_blind: 5, big_blind: 10 },
    });
  }

  advanceHand(): void {
    const snapshot = this.snapshot();
    if (!snapshot || !this.capabilities().can_advance_hand || this.controlsDisabled()) return;
    this.submit({
      version: 1, type: 'table.advance_hand', command_id: crypto.randomUUID(),
      expected_revision: snapshot.payload.revision, payload: {},
    });
  }

  retryPending(): void {
    const pending = this.pending();
    if (!pending || this.connection() !== 'ready') return;
    this.transport.send(pending.frame);
    this.armTimeout();
  }

  ngOnDestroy(): void {
    this.destroyed = true;
    this.transport.disconnect();
    if (this.pendingTimeout) clearTimeout(this.pendingTimeout);
    if (this.reconnectTimeout) clearTimeout(this.reconnectTimeout);
  }

  private submit(frame: Record<string, unknown>): void {
    const command = frame['command_id'];
    const revision = frame['expected_revision'];
    if (typeof command !== 'string' || typeof revision !== 'number') return;
    const pending: PendingCommand = { command_id: command, expected_revision: revision, frame };
    if (!this.transport.send(frame)) { this.error.set('Not connected.'); return; }
    this.pendingIdentity = this.snapshot()?.payload.table.viewer_player_id ?? null;
    this.pending.set(pending);
    this.armTimeout();
  }

  private receive(frame: ServerFrame): void {
    if (frame.type === 'table.snapshot') { this.receiveSnapshot(frame); return; }
    if (frame.type === 'command.ack') { this.receiveAck(frame); return; }
    this.error.set(`Server rejected the message: ${frame.payload.code}.`);
  }

  private receiveSnapshot(frame: SnapshotFrame): void {
    try { mapSnapshot(frame); } catch {
      this.connection.set('error');
      this.error.set('The server sent an invalid snapshot. Controls remain disabled.');
      this.requestSnapshot();
      return;
    }
    const previous = this.snapshot();
    const identity = frame.payload.table.viewer_player_id;
    if (this.pendingIdentity && identity !== this.pendingIdentity) this.clearPending();
    if (previous && frame.payload.revision < previous.payload.revision) return;
    this.snapshot.set(frame);
    this.reconnectAttempt = 0;
    this.connection.set('ready');
    this.error.set(null);
    const pending = this.pending();
    if (pending?.acceptedRevision !== undefined && frame.payload.revision >= pending.acceptedRevision) this.clearPending();
  }

  private receiveAck(frame: AckFrame): void {
    const pending = this.pending();
    if (!pending || pending.command_id !== frame.command_id) return;
    if (!frame.payload.accepted) {
      this.clearPending();
      this.error.set(`Action rejected: ${frame.payload.code}.`);
      if (frame.payload.resync_required || frame.payload.code === 'stale_revision') this.requestSnapshot();
      return;
    }
    if (this.revision() >= frame.payload.revision) { this.clearPending(); return; }
    this.pending.set({ ...pending, acceptedRevision: frame.payload.revision });
  }

  private armTimeout(): void {
    if (this.pendingTimeout) clearTimeout(this.pendingTimeout);
    this.pendingTimeout = setTimeout(() => {
      if (this.pending()) this.error.set('Still waiting for the authoritative result. Resync or reconnect before retrying.');
    }, 5000);
  }

  private clearPending(): void {
    this.pending.set(null);
    this.pendingIdentity = null;
    if (this.pendingTimeout) clearTimeout(this.pendingTimeout);
    this.pendingTimeout = undefined;
  }

  private clearSession(): void {
    this.snapshot.set(null);
    this.clearPending();
  }

  private scheduleReconnect(): void {
    if (!this.ticketProvider || this.destroyed || this.reconnectAttempt >= 5 || this.reconnectTimeout) return;
    const delay = Math.min(8000, 500 * 2 ** this.reconnectAttempt++);
    this.reconnectTimeout = setTimeout(async () => {
      this.reconnectTimeout = undefined;
      if (!this.ticketProvider || this.destroyed) return;
      try { this.connect(await this.ticketProvider(), this.tableId()); }
      catch (error) {
        this.connection.set('error');
        if (error instanceof Error && error.message === 'invalid_session') {
          this.ticketProvider = undefined;
          this.error.set('Session expired. Sign in again.');
          return;
        }
        this.scheduleReconnect();
      }
    }, delay);
  }
}
