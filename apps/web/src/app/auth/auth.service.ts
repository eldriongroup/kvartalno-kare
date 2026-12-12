import { Injectable, computed, signal } from '@angular/core';

export interface Account { readonly id: string; readonly username: string; readonly role: 'admin' | 'player'; }

@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly accessToken = signal<string | null>(null);
  readonly account = signal<Account | null>(null);
  readonly authenticated = computed(() => this.accessToken() !== null);

  async login(username: string, password: string): Promise<void> {
    const response = await fetch('/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username, password }) });
    const body = await response.json() as { access_token?: string; account?: Account; detail?: string };
    if (!response.ok || !body.access_token || !body.account) throw new Error(body.detail ?? 'Login failed');
    this.accessToken.set(body.access_token); this.account.set(body.account);
  }

  async logout(): Promise<void> {
    const token = this.accessToken();
    if (token) await fetch('/auth/logout', { method: 'POST', headers: { Authorization: `Bearer ${token}` } });
    this.accessToken.set(null); this.account.set(null);
  }

  async redeem(token: string, username: string, password: string, avatar: string | null): Promise<void> {
    const response = await fetch('/auth/redeem', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token, username, password, avatar }) });
    if (!response.ok) throw new Error(((await response.json()) as { detail?: string }).detail ?? 'Invitation failed');
  }

  async recover(token: string, password: string): Promise<void> {
    const response = await fetch('/auth/recover', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token, password }) });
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

  async moveTableFunds(action: 'buy-in' | 'top-up' | 'cash-out', amount?: number): Promise<void> {
    const response = await this.authorized(`/auth/table-funds/${action}`, {
      method: 'POST',
      body: JSON.stringify({ table_id: 'demo', operation_id: crypto.randomUUID(), ...(amount === undefined ? {} : { amount }) }),
    });
    if (!response.ok) throw new Error(((await response.json()) as { detail?: string }).detail ?? 'Wallet operation failed');
  }

  private authorized(url: string, init: RequestInit): Promise<Response> {
    const token = this.accessToken();
    if (!token) return Promise.resolve(new Response(null, { status: 401 }));
    return fetch(url, { ...init, headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` } });
  }
}
