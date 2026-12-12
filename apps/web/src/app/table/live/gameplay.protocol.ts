export type ConnectionState = 'idle' | 'connecting' | 'ready' | 'disconnected' | 'error';
export type ActionKind = 'fold' | 'check' | 'call' | 'raise_to' | 'all_in';

export interface WireCard { readonly rank: string; readonly suit: string; }
export interface WireLegalActions {
  readonly can_fold: boolean;
  readonly can_check: boolean;
  readonly call_amount: number | null;
  readonly min_raise_to: number | null;
  readonly max_raise_to: number | null;
  readonly can_all_in: boolean;
}
export interface WirePlayer {
  readonly player_id: string;
  readonly seat: number;
  readonly stack: number;
  readonly street_contribution: number;
  readonly total_contribution: number;
  readonly folded: boolean;
  readonly all_in: boolean;
  readonly hole_cards: readonly WireCard[] | null;
  readonly last_action: string | null;
  readonly last_action_amount: number | null;
}
export interface WireHand {
  readonly hand_id: string;
  readonly hand_sequence: number;
  readonly phase: string;
  readonly board: readonly WireCard[];
  readonly dealer_seat: number;
  readonly small_blind_seat: number;
  readonly big_blind_seat: number;
  readonly current_actor_seat: number | null;
  readonly current_bet: number;
  readonly pot: number;
  readonly players: readonly WirePlayer[];
}
export interface WireAmount { readonly player_id: string; readonly amount: number; }
export interface WireResult {
  readonly hand_id: string;
  readonly hand_sequence: number;
  readonly reason: string;
  readonly board: readonly WireCard[];
  readonly payouts: readonly WireAmount[];
  readonly refunds: readonly WireAmount[];
  readonly final_stacks: readonly WireAmount[];
  readonly showdown_ranks: readonly [string, number, readonly number[]][];
  readonly showdown_hole_cards: readonly [string, readonly WireCard[]][];
  readonly winning_cards: readonly [string, readonly WireCard[]][];
}
export interface WireTable {
  readonly hand_sequence: number;
  readonly active_hand: WireHand | null;
  readonly completed_hand: WireResult | null;
  readonly viewer_legal_actions: WireLegalActions | null;
  readonly viewer_player_id: string | null;
  readonly seats: readonly { readonly player_id: string; readonly seat: number; readonly stack: number }[];
  readonly next_dealer_seat: number | null;
}
export interface SnapshotFrame {
  readonly version: 1;
  readonly type: 'table.snapshot';
  readonly payload: {
    readonly revision: number;
    readonly action_deadline?: { readonly token: string; readonly expires_at: string; readonly player_id: string } | null;
    readonly table: WireTable;
    readonly capabilities: { readonly can_start_hand: boolean; readonly can_advance_hand: boolean };
  };
}
export interface AckFrame {
  readonly version: 1;
  readonly type: 'command.ack';
  readonly command_id: string;
  readonly payload: {
    readonly accepted: boolean;
    readonly code: string;
    readonly revision: number;
    readonly resync_required: boolean;
    readonly message: string | null;
  };
}
export interface ProtocolErrorFrame {
  readonly version: 1;
  readonly type: 'protocol.error';
  readonly payload: { readonly code: string };
}
export type ServerFrame = SnapshotFrame | AckFrame | ProtocolErrorFrame;

export interface PendingCommand {
  readonly command_id: string;
  readonly expected_revision: number;
  readonly frame: Record<string, unknown>;
  readonly acceptedRevision?: number;
}

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function parseServerFrame(raw: string): ServerFrame | null {
  let value: unknown;
  try { value = JSON.parse(raw); } catch { return null; }
  if (!record(value) || value['version'] !== 1 || typeof value['type'] !== 'string' || !record(value['payload'])) return null;
  const payload = value['payload'];
  if (value['type'] === 'table.snapshot') {
    if (!Number.isInteger(payload['revision']) || !record(payload['table']) || !record(payload['capabilities'])) return null;
    const table = payload['table'];
    if (!Number.isInteger(table['hand_sequence']) || !('active_hand' in table) || !('completed_hand' in table)) return null;
    return value as unknown as SnapshotFrame;
  }
  if (value['type'] === 'command.ack') {
    if (typeof value['command_id'] !== 'string' || typeof payload['accepted'] !== 'boolean' ||
        typeof payload['code'] !== 'string' || !Number.isInteger(payload['revision']) ||
        typeof payload['resync_required'] !== 'boolean') return null;
    return value as unknown as AckFrame;
  }
  if (value['type'] === 'protocol.error' && typeof payload['code'] === 'string') return value as unknown as ProtocolErrorFrame;
  return null;
}
