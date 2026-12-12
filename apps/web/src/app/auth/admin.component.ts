import { Component, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { AuthService } from './auth.service';

@Component({
  selector: 'app-admin-auth', imports: [RouterLink],
  template: `<main><a routerLink="/lobby">Back to lobby</a><h1>Administration</h1><h2>Table</h2><label>Small blind <input type="number" [value]="small()" (input)="small.set(+$any($event.target).value)" /></label><label>Big blind <input type="number" [value]="big()" (input)="big.set(+$any($event.target).value)" /></label><label>Minimum buy-in <input type="number" [value]="minimum()" (input)="minimum.set(+$any($event.target).value)" /></label><label>Maximum buy-in <input type="number" [value]="maximum()" (input)="maximum.set(+$any($event.target).value)" /></label><label>Seats <input type="number" min="2" max="8" [value]="capacity()" (input)="capacity.set(+$any($event.target).value)" /></label><button (click)="open()">Open table</button><button (click)="table('start')">Start first hand</button><button (click)="table('close')">Close table</button><label>Remove player <input [value]="removeUsername()" (input)="removeUsername.set($any($event.target).value)" /></label><button (click)="remove()">Cash out & remove</button><h2>Invitations</h2><button (click)="create()">Create player invitation</button><label>Recovery username <input [value]="username()" (input)="username.set($any($event.target).value)" /></label><button (click)="create(username())">Create recovery link</button><h2>Wallet credit</h2><label>Player <input [value]="creditUsername()" (input)="creditUsername.set($any($event.target).value)" /></label><label>Chips <input type="number" min="1" [value]="amount()" (input)="amount.set(+$any($event.target).value)" /></label><label>Reason <input [value]="reason()" (input)="reason.set($any($event.target).value)" /></label><button (click)="credit()">Add chips</button>@if (result()) { <output>{{ result() }}</output> }</main>`,
  styles: [`main{display:grid;gap:1rem;max-width:30rem;margin:4rem auto}output{overflow-wrap:anywhere}`],
})
export class AdminComponent {
  private readonly auth = inject(AuthService);
  protected readonly username = signal(''); protected readonly creditUsername = signal('');
  protected readonly amount = signal(100); protected readonly reason = signal(''); protected readonly result = signal('');
  protected readonly small = signal(10); protected readonly big = signal(20); protected readonly minimum = signal(20); protected readonly maximum = signal(100); protected readonly capacity = signal(8);
  protected readonly removeUsername = signal('');
  protected async create(username?: string): Promise<void> { try { this.result.set(await this.auth.invitation(username || undefined)); } catch (error) { this.result.set(error instanceof Error ? error.message : 'Failed'); } }
  protected async credit(): Promise<void> { try { this.result.set(`Wallet balance: ${await this.auth.creditWallet(this.creditUsername(), this.amount(), this.reason())}`); } catch (error) { this.result.set(error instanceof Error ? error.message : 'Failed'); } }
  protected async open(): Promise<void> { try { const state = await this.auth.tableAdmin('start', {small_blind:this.small(),big_blind:this.big(),minimum_buy_in:this.minimum(),maximum_buy_in:this.maximum(),capacity:this.capacity()}); this.result.set(`Table ${state.status}`); } catch (error) { this.result.set(error instanceof Error ? error.message : 'Failed'); } }
  protected async table(action: 'start'|'close'): Promise<void> { try { const state = await this.auth.tableAdmin(action); this.result.set(`Table ${state.status}`); } catch (error) { this.result.set(error instanceof Error ? error.message : 'Failed'); } }
  protected async remove(): Promise<void> { try { await this.auth.removePlayer(this.removeUsername()); this.result.set('Player cashed out and removed'); } catch (error) { this.result.set(error instanceof Error ? error.message : 'Failed'); } }
}
