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
  protected connect(): void { this.facade.connect(this.ticket()); this.ticket.set(''); }
  protected act(event: { action: LegalAction; raiseTo?: number }): void { this.facade.act(event.action, event.raiseTo); }
  async ngOnInit(): Promise<void> { if (this.route.snapshot.data['authenticated']) await this.connectAuthenticated(); }
  protected async connectAuthenticated(): Promise<void> { try { this.facade.connect(await this.auth.gameplayTicket()); } catch { await this.auth.logout(); await this.router.navigateByUrl('/login'); } }
  protected async logout(): Promise<void> { await this.auth.logout(); await this.router.navigateByUrl('/login'); }
}
