import { NgTemplateOutlet } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { MatCardModule } from '@angular/material/card';
import { RouterLink } from '@angular/router';
import { map } from 'rxjs';

import { ApiService } from '../core/api.service';
import { age, count, duration, percent } from '../core/format';
import { QueueKey, QueueStatus, ServiceKey, ServiceStatus } from '../core/models';
import { QueueLevel, queueLevel, serviceHealth } from '../core/pipeline';
import { poll } from '../core/polling';

/** Section 9.1: "Is the pipeline healthy right now?" */
@Component({
  selector: 'hc-dashboard',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [MatCardModule, NgTemplateOutlet, RouterLink],
  templateUrl: './dashboard.html',
  styleUrl: './dashboard.scss',
})
export class Dashboard {
  private readonly api = inject(ApiService);

  readonly services = poll(() => this.api.services());
  readonly queues = poll(() => this.api.queues());
  readonly stats = poll(() => this.api.stats());
  readonly errorCount = poll(() => this.api.errors(undefined, 1, 1).pipe(map((p) => p.total)));

  readonly fmt = { age, count, duration, percent };
  readonly health = serviceHealth;

  /** Each queue with its level; the previous poll's depth shows a growing queue. */
  readonly queueByKey = computed(() => {
    const out = new Map<QueueKey, { q: QueueStatus; level: QueueLevel }>();
    const before = new Map((this.queues.previous() ?? []).map((q) => [q.key, q.count]));
    for (const q of this.queues.value() ?? []) out.set(q.key, { q, level: queueLevel(q, before.get(q.key)) });
    return out;
  });

  readonly serviceByKey = computed(() => {
    const out = new Map<ServiceKey, ServiceStatus>();
    for (const s of this.services.value() ?? []) out.set(s.key, s);
    return out;
  });

  readonly today = computed(() => this.stats.value()?.by_status.today ?? {});

  /** 837 files received since UTC midnight, by outcome (step 13). */
  readonly filesToday = computed(() => this.stats.value()?.files?.today ?? null);

  /** Every claim received today has been validated or rejected, except those still RECEIVED. */
  readonly todayCounts = computed(() => {
    const t = this.today();
    const n = (k: keyof typeof t) => t[k] ?? 0;
    const received = Object.values(t).reduce((a, b) => a + (b ?? 0), 0);
    return {
      received,
      validated: n('VALIDATED') + n('ADJUDICATED'),
      rejected: n('REJECTED'),
      adjudicated: n('ADJUDICATED'),
    };
  });

  stageHealth(key: ServiceKey): string | null {
    const s = this.serviceByKey().get(key);
    return s ? serviceHealth(s) : null;
  }

  depth(key: QueueKey): string {
    const e = this.queueByKey().get(key);
    if (!e) return '…';
    return e.q.exists ? count(e.q.count) : 'missing';
  }

  level(key: QueueKey): QueueLevel | 'unknown' {
    return this.queueByKey().get(key)?.level ?? 'unknown';
  }
}
