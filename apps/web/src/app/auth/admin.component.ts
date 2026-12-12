import { Component, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { AuthService } from './auth.service';

@Component({
  selector: 'app-admin-auth', imports: [RouterLink],
  template: `<main><a routerLink="/lobby">Back to lobby</a><h1>Invitations</h1><button (click)="create()">Create player invitation</button><label>Recovery username <input [value]="username()" (input)="username.set($any($event.target).value)" /></label><button (click)="create(username())">Create recovery link</button><h2>Wallet credit</h2><label>Player <input [value]="creditUsername()" (input)="creditUsername.set($any($event.target).value)" /></label><label>Chips <input type="number" min="1" [value]="amount()" (input)="amount.set(+$any($event.target).value)" /></label><label>Reason <input [value]="reason()" (input)="reason.set($any($event.target).value)" /></label><button (click)="credit()">Add chips</button>@if (result()) { <output>{{ result() }}</output> }</main>`,
  styles: [`main{display:grid;gap:1rem;max-width:30rem;margin:4rem auto}output{overflow-wrap:anywhere}`],
})
export class AdminComponent {
  private readonly auth = inject(AuthService);
  protected readonly username = signal(''); protected readonly creditUsername = signal('');
  protected readonly amount = signal(100); protected readonly reason = signal(''); protected readonly result = signal('');
  protected async create(username?: string): Promise<void> { try { this.result.set(await this.auth.invitation(username || undefined)); } catch (error) { this.result.set(error instanceof Error ? error.message : 'Failed'); } }
  protected async credit(): Promise<void> { try { this.result.set(`Wallet balance: ${await this.auth.creditWallet(this.creditUsername(), this.amount(), this.reason())}`); } catch (error) { this.result.set(error instanceof Error ? error.message : 'Failed'); } }
}
