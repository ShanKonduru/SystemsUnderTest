import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { MatToolbarModule } from '@angular/material/toolbar';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';

import { ApiService } from './core/api.service';
import { poll } from './core/polling';

@Component({
  selector: 'app-root',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [MatToolbarModule, RouterLink, RouterLinkActive, RouterOutlet],
  template: `
    <mat-toolbar class="bar">
      <span class="brand" data-testid="brand">Harbor Mutual Claims Monitor</span>
      <nav>
        @for (l of links; track l.path) {
          <a
            [routerLink]="l.path"
            routerLinkActive="active"
            [routerLinkActiveOptions]="{ exact: l.path === '/' }"
            [attr.data-testid]="'nav-' + l.id"
            >{{ l.label }}</a
          >
        }
      </nav>
      <span class="spacer"></span>
      <span class="api" data-testid="api-status" [attr.data-state]="apiState()" [title]="apiTitle()">
        <span class="dot"></span>API {{ apiState() }}
      </span>
    </mat-toolbar>
    <main><router-outlet /></main>
  `,
  styles: `
    .bar { gap: 24px; background: #12324a; color: #fff; }
    .brand { font-weight: 700; }
    nav { display: flex; gap: 4px; }
    nav a { color: #cfe3f3; text-decoration: none; padding: 6px 12px; border-radius: 6px; font-size: 14px; }
    nav a.active { background: rgba(255, 255, 255, 0.16); color: #fff; }
    .spacer { flex: 1; }
    .api { font-size: 13px; display: flex; align-items: center; gap: 6px; }
    .dot { width: 9px; height: 9px; border-radius: 50%; background: #9e9e9e; }
    .api[data-state='ok'] .dot { background: #66bb6a; }
    .api[data-state='degraded'] .dot { background: #ffca28; }
    .api[data-state='down'] .dot { background: #ef5350; }
    main { padding: 16px 24px 48px; }
  `,
})
export class App {
  private readonly api = inject(ApiService);

  readonly links = [
    { id: 'dashboard', path: '/', label: 'Dashboard' },
    { id: 'claims', path: '/claims', label: 'Claims' },
    { id: 'files', path: '/files', label: 'Files' },
    { id: 'queues', path: '/queues', label: 'Queues' },
    { id: 'errors', path: '/errors', label: 'Errors' },
    { id: 'submit', path: '/submit', label: 'Submit' },
  ];

  readonly health = poll(() => this.api.health());

  /** ok = API and database fine; degraded = API up, database not; down = no answer. */
  readonly apiState = computed(() => {
    if (this.health.error()) return 'down';
    const h = this.health.value();
    if (!h) return '…';
    return h.database === 'ok' ? 'ok' : 'degraded';
  });

  readonly apiTitle = computed(() => this.health.error() ?? this.health.value()?.database ?? '');
}
