import { Component, OnDestroy, OnInit, inject, signal } from '@angular/core';
import { AuthService } from '../auth/auth.service';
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

  ngOnInit(): void {
    this.health.check();
    this.websocket.connect();
    if (this.auth.authenticated()) {
      void this.auth.walletBalance().then((balance) => this.wallet.set(balance));
    }
  }

  ngOnDestroy(): void {
    this.websocket.disconnect();
  }

  protected async buyIn(): Promise<void> {
    try {
      await this.auth.moveTableFunds('buy-in', this.buyInAmount());
      this.wallet.set(await this.auth.walletBalance());
      this.walletMessage.set('Buy-in accepted. You can enter the table.');
    } catch (error) {
      this.walletMessage.set(error instanceof Error ? error.message : 'Buy-in failed');
    }
  }
}
