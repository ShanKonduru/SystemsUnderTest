import { JsonPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, computed, inject, input } from '@angular/core';
import { MatCardModule } from '@angular/material/card';
import { RouterLink } from '@angular/router';

import { ApiService } from '../core/api.service';
import { count, dateTime, duration } from '../core/format';
import { livePoll } from '../core/polling';
import { StatusChip } from '../shared/status-chip';

/** Step 13: one 837 file. What the service decided for the file and each claim in it, where
 *  each sent claim is in the pipeline now (with a link to it), and the ack the submitter got.
 *  Keeps polling: a PROCESSING file gets its outcome, and its claims move through the pipeline. */
@Component({
  selector: 'hc-file-detail',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [JsonPipe, MatCardModule, RouterLink, StatusChip],
  templateUrl: './file-detail.html',
  styleUrl: './file-detail.scss',
})
export class FileDetailPage {
  private readonly api = inject(ApiService);

  /** Route parameter :id (withComponentInputBinding). */
  readonly id = input.required<string>();

  readonly detail = livePoll(this.id, (id) => this.api.file(id));
  readonly fmt = { count, dateTime, duration };

  readonly took = computed(() => {
    const f = this.detail.value()?.file;
    return f && f.completed_utc !== null ? f.completed_utc - f.received_utc : null;
  });
}
