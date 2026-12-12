import { Route } from '@angular/router';
import { adminGuard, authGuard } from './auth/auth.guard';

export const appRoutes: Route[] = [
  { path: '', pathMatch: 'full', redirectTo: 'lobby' },
  {
    path: 'lobby',
    loadComponent: () =>
      import('./lobby/lobby.component').then((module) => module.LobbyComponent),
  },
  {
    path: 'table',
    loadComponent: () =>
      import('./table/live/live-table.component').then((module) => module.LiveTableComponent),
  },
  { path: 'play', canActivate: [authGuard], data: { authenticated: true }, loadComponent: () => import('./table/live/live-table.component').then((module) => module.LiveTableComponent) },
  { path: 'login', data: { mode: 'login' }, loadComponent: () => import('./auth/auth.component').then((module) => module.AuthComponent) },
  { path: 'redeem', data: { mode: 'redeem' }, loadComponent: () => import('./auth/auth.component').then((module) => module.AuthComponent) },
  { path: 'recover', data: { mode: 'recover' }, loadComponent: () => import('./auth/auth.component').then((module) => module.AuthComponent) },
  { path: 'admin/invitations', canActivate: [adminGuard], loadComponent: () => import('./auth/admin.component').then((module) => module.AdminComponent) },
  {
    path: 'table/preview',
    loadComponent: () =>
      import('./table/table.component').then((module) => module.TableComponent),
  },
  { path: '**', redirectTo: 'lobby' },
];
