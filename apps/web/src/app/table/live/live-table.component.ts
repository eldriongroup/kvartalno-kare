import { Component, OnDestroy, OnInit, computed, inject, signal } from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { AuthService } from '../../auth/auth.service';
import { TableComponent } from '../table.component';
import { LegalAction } from '../table-view.model';
import { LiveTableFacade } from './live-table.facade';

@Component({ selector: 'app-live-table', imports: [RouterLink, TableComponent], providers: [LiveTableFacade], templateUrl: './live-table.component.html', styleUrl: './live-table.component.scss' })
export class LiveTableComponent implements OnInit, OnDestroy {
  protected readonly facade = inject(LiveTableFacade);
  protected readonly auth = inject(AuthService);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  protected readonly ticket = signal('');
  protected readonly fundsAmount = signal(20);
  protected readonly fundsMessage = signal('');
  protected readonly now = signal(Date.now());
  protected readonly countdown = computed(() => { const deadline = this.facade.actionDeadline(); return deadline ? Math.max(0, Math.ceil((Date.parse(deadline.expires_at) - this.now()) / 1000)) : null; });
  private clock?: ReturnType<typeof setInterval>;
  protected connect(): void { this.facade.connect(this.ticket()); this.ticket.set(''); }
  protected act(event: { action: LegalAction; raiseTo?: number }): void { this.facade.act(event.action, event.raiseTo); }
  async ngOnInit(): Promise<void> { this.clock = setInterval(() => this.now.set(Date.now()), 250); if (this.route.snapshot.data['authenticated']) { this.facade.enableReconnect(() => this.auth.gameplayTicket()); await this.connectAuthenticated(); } }
  ngOnDestroy(): void { if (this.clock) clearInterval(this.clock); }
  protected async connectAuthenticated(): Promise<void> { try { this.facade.connect(await this.auth.gameplayTicket()); } catch (error) { if (error instanceof Error && (error.message === 'not_seated' || error.message === 'not_funded')) { await this.router.navigateByUrl('/lobby'); return; } await this.auth.logout(); await this.router.navigateByUrl('/login'); } }
  protected async logout(): Promise<void> { await this.auth.logout(); await this.router.navigateByUrl('/login'); }
  protected async moveFunds(action: 'buy-in' | 'top-up' | 'cash-out'): Promise<void> { try { await this.auth.moveTableFunds(action, action === 'cash-out' ? undefined : this.fundsAmount()); if (action === 'cash-out') { await this.router.navigateByUrl('/lobby'); return; } this.fundsMessage.set('Wallet updated'); this.facade.requestSnapshot(); } catch (error) { this.fundsMessage.set(error instanceof Error ? error.message : 'Wallet operation failed'); } }
}
