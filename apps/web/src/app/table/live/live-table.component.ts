import { Component, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { TableComponent } from '../table.component';
import { LegalAction } from '../table-view.model';
import { LiveTableFacade } from './live-table.facade';

@Component({ selector: 'app-live-table', imports: [RouterLink, TableComponent], providers: [LiveTableFacade], templateUrl: './live-table.component.html', styleUrl: './live-table.component.scss' })
export class LiveTableComponent {
  protected readonly facade = inject(LiveTableFacade);
  protected readonly ticket = signal('');
  protected connect(): void { this.facade.connect(this.ticket()); this.ticket.set(''); }
  protected act(event: { action: LegalAction; raiseTo?: number }): void { this.facade.act(event.action, event.raiseTo); }
}
