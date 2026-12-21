import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatPaginatorModule, PageEvent } from '@angular/material/paginator';
import { MatSelectModule } from '@angular/material/select';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import { ApiService } from '../core/api.service';
import { dateTime, duration, money, ymd } from '../core/format';
import { CLAIM_STATUSES, ClaimFilter } from '../core/models';
import { claimLatency } from '../core/pipeline';
import { livePoll } from '../core/polling';
import { StatusChip } from '../shared/status-chip';

/** Section 9.2: "What happened to the claims?" Auto-refreshes, so rows move through the
 *  statuses live. The filters live in the URL, so a filtered view can be linked to. */
@Component({
  selector: 'hc-claims',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [
    FormsModule,
    MatButtonModule,
    MatFormFieldModule,
    MatInputModule,
    MatPaginatorModule,
    MatSelectModule,
    RouterLink,
    StatusChip,
  ],
  templateUrl: './claims.html',
  styleUrl: './claims.scss',
})
export class Claims {
  private readonly api = inject(ApiService);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);

  readonly statuses = CLAIM_STATUSES;
  readonly payers = ['PAYER-A', 'PAYER-B', 'GOVT-B', 'SELF'];
  readonly fmt = { dateTime, duration, money, ymd };
  readonly latency = claimLatency;

  readonly filter = signal<ClaimFilter>(fromQuery(this.route.snapshot.queryParamMap));
  readonly claims = livePoll(this.filter, (f) => this.api.claims(f));
  readonly page = computed(() => this.claims.value());

  set(changes: Partial<ClaimFilter>): void {
    // Any filter change goes back to page 1.
    const next: ClaimFilter = { ...this.filter(), page: 1, ...changes };
    if (JSON.stringify(next) === JSON.stringify(this.filter())) return; // e.g. blur right after Enter
    this.filter.set(next);
    void this.router.navigate([], {
      relativeTo: this.route,
      queryParams: toQuery(next),
      replaceUrl: true,
    });
  }

  clear(): void {
    this.set({ status: '', payer: '', from: '', to: '', q: '' });
  }

  onPage(e: PageEvent): void {
    this.set({ page: e.pageIndex + 1, size: e.pageSize });
  }
}

export function fromQuery(q: { get(name: string): string | null }): ClaimFilter {
  const num = (name: string, fallback: number) => {
    const n = Number(q.get(name));
    return Number.isInteger(n) && n > 0 ? n : fallback;
  };
  return {
    status: q.get('status') ?? '',
    payer: q.get('payer') ?? '',
    from: q.get('from') ?? '',
    to: q.get('to') ?? '',
    q: q.get('q') ?? '',
    page: num('page', 1),
    size: num('size', 25),
  };
}

/** The filter as URL query parameters, without the empty and default ones. */
export function toQuery(f: ClaimFilter): Record<string, string | number | null> {
  return {
    status: f.status || null,
    payer: f.payer || null,
    from: f.from || null,
    to: f.to || null,
    q: f.q || null,
    page: f.page && f.page > 1 ? f.page : null,
    size: f.size && f.size !== 25 ? f.size : null,
  };
}
