import { Injectable, computed, signal } from '@angular/core';
import { apiUrl } from '../core/deployment-config';

export interface Account { readonly id: string; readonly username: string; readonly role: 'admin' | 'player'; }
export interface LobbySeat { readonly seat: number; readonly username: string; readonly stack: number; readonly ready: boolean; readonly disconnected: boolean; }
export interface LobbyState { readonly status: 'closed'|'open'|'closing'; readonly small_blind: number; readonly big_blind: number; readonly minimum_buy_in: number; readonly maximum_buy_in: number; readonly capacity: number; readonly seats: readonly LobbySeat[]; readonly available_seats: readonly number[]; readonly own_wallet: number; readonly own_seat: LobbySeat|null; }

@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly accessToken = signal<string | null>(null);
  readonly account = signal<Account | null>(null);
  readonly authenticated = computed(() => this.accessToken() !== null);

  async login(username: string, password: string): Promise<void> {
    const response = await fetch(apiUrl('/auth/login'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username, password }) });
    const body = await response.json() as { access_token?: string; account?: Account; detail?: string };
    if (!response.ok || !body.access_token || !body.account) throw new Error(body.detail ?? 'Login failed');
    this.accessToken.set(body.access_token); this.account.set(body.account);
  }

  async logout(): Promise<void> {
    const token = this.accessToken();
    if (token) await fetch(apiUrl('/auth/logout'), { method: 'POST', headers: { Authorization: `Bearer ${token}` } });
    this.accessToken.set(null); this.account.set(null);
  }

  async redeem(token: string, username: string, password: string, avatar: string | null): Promise<void> {
    const response = await fetch(apiUrl('/auth/redeem'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token, username, password, avatar }) });
    if (!response.ok) throw new Error(((await response.json()) as { detail?: string }).detail ?? 'Invitation failed');
  }

  async recover(token: string, password: string): Promise<void> {
    const response = await fetch(apiUrl('/auth/recover'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token, password }) });
    if (!response.ok) throw new Error(((await response.json()) as { detail?: string }).detail ?? 'Recovery failed');
  }

  async invitation(recoveryUsername?: string): Promise<string> {
    const response = await this.authorized('/auth/invitations', { method: 'POST', body: JSON.stringify({ recovery_username: recoveryUsername ?? null }) });
    if (!response.ok) throw new Error(((await response.json()) as { detail?: string }).detail ?? 'Invitation failed');
    return ((await response.json()) as { url_fragment: string }).url_fragment;
  }

  async gameplayTicket(): Promise<string> {
    const response = await this.authorized('/auth/gameplay-ticket', { method: 'POST', body: JSON.stringify({ table_id: 'demo' }) });
    if (!response.ok) throw new Error(((await response.json()) as { detail?: string }).detail ?? 'Ticket failed');
    return ((await response.json()) as { ticket: string }).ticket;
  }

  async walletBalance(): Promise<number> {
    const response = await this.authorized('/auth/wallet', { method: 'GET' });
    if (!response.ok) throw new Error('Wallet unavailable');
    return ((await response.json()) as { balance: number }).balance;
  }

  async creditWallet(username: string, amount: number, reason: string): Promise<number> {
    const response = await this.authorized('/auth/wallet/credits', { method: 'POST', body: JSON.stringify({ username, amount, reason, operation_id: crypto.randomUUID() }) });
    if (!response.ok) throw new Error(((await response.json()) as { detail?: string }).detail ?? 'Credit failed');
    return ((await response.json()) as { balance: number }).balance;
  }

  async moveTableFunds(action: 'buy-in' | 'top-up' | 'cash-out', amount?: number, seat?: number): Promise<void> {
    const response = await this.authorized(`/auth/table-funds/${action}`, {
      method: 'POST',
      body: JSON.stringify({ table_id: 'demo', operation_id: crypto.randomUUID(), ...(amount === undefined ? {} : { amount }), ...(seat === undefined ? {} : { seat }) }),
    });
    if (!response.ok) throw new Error(((await response.json()) as { detail?: string }).detail ?? 'Wallet operation failed');
  }

  async lobby(): Promise<LobbyState> { const response = await this.authorized('/lobby', { method: 'GET' }); if (!response.ok) throw new Error('Lobby unavailable'); return response.json() as Promise<LobbyState>; }
  async readiness(action: 'sit-out'|'return'): Promise<LobbyState> { const response = await this.authorized(`/lobby/${action}`, { method:'POST', body:JSON.stringify({operation_id:crypto.randomUUID()}) }); if (!response.ok) throw new Error(((await response.json()) as {detail?:string}).detail ?? 'Action failed'); return response.json() as Promise<LobbyState>; }
  async tableAdmin(action: 'start'|'close', settings?: {small_blind:number;big_blind:number;minimum_buy_in:number;maximum_buy_in:number;capacity:number}): Promise<LobbyState> { const route = settings ? 'open' : action; const response = await this.authorized(`/lobby/admin/${route}`, {method:'POST', body:JSON.stringify({operation_id:crypto.randomUUID(), ...(settings ?? {})})}); if (!response.ok) throw new Error(((await response.json()) as {detail?:string}).detail ?? 'Admin action failed'); return response.json() as Promise<LobbyState>; }
  async removePlayer(username: string): Promise<LobbyState> { const response = await this.authorized('/lobby/admin/remove', {method:'POST', body:JSON.stringify({operation_id:crypto.randomUUID(), username})}); if (!response.ok) throw new Error(((await response.json()) as {detail?:string}).detail ?? 'Remove failed'); return response.json() as Promise<LobbyState>; }

  private authorized(url: string, init: RequestInit): Promise<Response> {
    const token = this.accessToken();
    if (!token) return Promise.resolve(new Response(null, { status: 401 }));
    return fetch(apiUrl(url), { ...init, headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` } });
  }
}
