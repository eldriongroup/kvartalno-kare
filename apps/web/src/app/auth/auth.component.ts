import { Component, inject, signal } from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { AuthService } from './auth.service';

@Component({ selector: 'app-auth', imports: [RouterLink], templateUrl: './auth.component.html', styleUrl: './auth.component.scss' })
export class AuthComponent {
  protected readonly auth = inject(AuthService); private readonly route = inject(ActivatedRoute); private readonly router = inject(Router);
  protected readonly username = signal(''); protected readonly password = signal(''); protected readonly error = signal<string | null>(null);
  protected readonly token = signal(location.hash.includes('token=') ? decodeURIComponent(location.hash.split('token=')[1] ?? '') : '');
  protected get mode(): string { return this.route.snapshot.data['mode'] as string ?? 'login'; }
  protected async submit(): Promise<void> { try { this.error.set(null); if (this.mode === 'login') { await this.auth.login(this.username(), this.password()); await this.router.navigateByUrl('/play'); } else if (this.mode === 'redeem') { await this.auth.redeem(this.token(), this.username(), this.password(), null); location.hash = '#/login'; } else { await this.auth.recover(this.token(), this.password()); location.hash = '#/login'; } } catch (error) { this.error.set(error instanceof Error ? error.message : 'Request failed'); } }
}
