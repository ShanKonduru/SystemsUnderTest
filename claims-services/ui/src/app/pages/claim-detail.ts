import { ChangeDetectionStrategy, Component, computed, inject, input } from '@angular/core';
import { MatCardModule } from '@angular/material/card';
import { RouterLink } from '@angular/router';

import { ApiService } from '../core/api.service';
import { clock, dateTime, duration, money, ymd } from '../core/format';
import { claimLatency, timeline } from '../core/pipeline';
import { livePoll } from '../core/polling';
import { StatusChip } from '../shared/status-chip';

/** Section 9.3: "Show me one claim's journey". Keeps polling, so a claim submitted a moment
 *  ago appears (404 until Intake stores it) and then moves through its statuses. */
@Component({
  selector: 'hc-claim-detail',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [MatCardModule, RouterLink, StatusChip],
  templateUrl: './claim-detail.html',
  styleUrl: './claim-detail.scss',
})
export class ClaimDetailPage {
  private readonly api = inject(ApiService);

  /** Route parameter :id (withComponentInputBinding). */
  readonly id = input.required<string>();

  readonly detail = livePoll(this.id, (id) => this.api.claim(id));
  readonly steps = computed(() => timeline(this.detail.value()?.events ?? []));
  readonly waiting = computed(() => !this.detail.value() && this.detail.status() === 404);
  readonly fmt = { clock, dateTime, duration, money, ymd };
  readonly latency = claimLatency;
}
