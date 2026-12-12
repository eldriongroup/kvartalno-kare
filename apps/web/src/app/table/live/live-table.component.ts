import { Component, OnInit, inject, signal } from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { AuthService } from '../../auth/auth.service';
import { TableComponent } from '../table.component';
import { LegalAction } from '../table-view.model';
import { LiveTableFacade } from './live-table.facade';

@Component({ selector: 'app-live-table', imports: [RouterLink, TableComponent], providers: [LiveTableFacade], templateUrl: './live-table.component.html', styleUrl: './live-table.component.scss' })
export class LiveTableComponent implements OnInit {
  protected readonly facade = inject(LiveTableFacade);
  protected readonly auth = inject(AuthService);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  protected readonly ticket = signal('');
  protected readonly fundsAmount = signal(20);
  protected readonly fundsMessage = signal('');
  protected connect(): void { this.facade.connect(this.ticket()); this.ticket.set(''); }
  protected act(event: { action: LegalAction; raiseTo?: number }): void { this.facade.act(event.action, event.raiseTo); }
  async ngOnInit(): Promise<void> { if (this.route.snapshot.data['authenticated']) await this.connectAuthenticated(); }
  protected async connectAuthenticated(): Promise<void> { try { this.facade.connect(await this.auth.gameplayTicket()); } catch (error) { if (error instanceof Error && (error.message === 'not_seated' || error.message === 'not_funded')) { await this.router.navigateByUrl('/lobby'); return; } await this.auth.logout(); await this.router.navigateByUrl('/login'); } }
  protected async logout(): Promise<void> { await this.auth.logout(); await this.router.navigateByUrl('/login'); }
  protected async moveFunds(action: 'buy-in' | 'top-up' | 'cash-out'): Promise<void> { try { await this.auth.moveTableFunds(action, action === 'cash-out' ? undefined : this.fundsAmount()); if (action === 'cash-out') { await this.router.navigateByUrl('/lobby'); return; } this.fundsMessage.set('Wallet updated'); this.facade.requestSnapshot(); } catch (error) { this.fundsMessage.set(error instanceof Error ? error.message : 'Wallet operation failed'); } }
}
