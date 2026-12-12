import { Component, OnDestroy, OnInit, inject, signal } from '@angular/core';
import { AuthService, LobbyState } from '../auth/auth.service';
import { RouterLink } from '@angular/router';
import { HealthService } from '../core/health.service';
import { WebsocketService } from '../core/websocket.service';

@Component({
  selector: 'app-lobby',
  imports: [RouterLink],
  templateUrl: './lobby.component.html',
  styleUrl: './lobby.component.scss',
})
export class LobbyComponent implements OnInit, OnDestroy {
  protected readonly health = inject(HealthService);
  protected readonly websocket = inject(WebsocketService);
  protected readonly auth = inject(AuthService);
  protected readonly wallet = signal<number | null>(null);
  protected readonly buyInAmount = signal(20);
  protected readonly walletMessage = signal('');
  protected readonly lobby = signal<LobbyState | null>(null);
  protected readonly selectedSeat = signal(0);
  private poll?: ReturnType<typeof setInterval>;

  ngOnInit(): void {
    this.health.check();
    this.websocket.connect();
    if (this.auth.authenticated()) {
      void this.refresh();
      this.poll = setInterval(() => void this.refresh(), 5000);
    }
  }

  ngOnDestroy(): void {
    this.websocket.disconnect();
    if (this.poll) clearInterval(this.poll);
  }

  protected async buyIn(): Promise<void> {
    try {
      await this.auth.moveTableFunds('buy-in', this.buyInAmount(), this.selectedSeat());
      await this.refresh();
      this.walletMessage.set('Buy-in accepted. You can enter the table.');
    } catch (error) {
      this.walletMessage.set(error instanceof Error ? error.message : 'Buy-in failed');
    }
  }
  protected async refresh(): Promise<void> { try { const state = await this.auth.lobby(); this.lobby.set(state); this.wallet.set(state.own_wallet); if (state.available_seats.length && !state.available_seats.includes(this.selectedSeat())) this.selectedSeat.set(state.available_seats[0]); } catch { /* retain last safe projection */ } }
  protected async ready(action: 'sit-out'|'return'): Promise<void> { try { this.lobby.set(await this.auth.readiness(action)); } catch (error) { this.walletMessage.set(error instanceof Error ? error.message : 'Action failed'); } }
}
