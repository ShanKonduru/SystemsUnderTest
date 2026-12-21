import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButtonToggleModule } from '@angular/material/button-toggle';
import { MatExpansionModule } from '@angular/material/expansion';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatSelectModule } from '@angular/material/select';
import { ActivatedRoute, Router } from '@angular/router';

import { ApiService } from '../core/api.service';
import { dateTime } from '../core/format';
import { QUEUE_KEYS, QueueKey } from '../core/models';
import { livePoll } from '../core/polling';

interface PeekParams {
  key: QueueKey;
  top: number;
}

/** Section 9.4: "What's sitting in MSMQ?" A non-destructive peek of the top N messages,
 *  with the decoded section 4 fields and a hex dump. */
@Component({
  selector: 'hc-queues',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [FormsModule, MatButtonToggleModule, MatExpansionModule, MatFormFieldModule, MatSelectModule],
  templateUrl: './queues.html',
  styleUrl: './queues.scss',
})
export class Queues {
  private readonly api = inject(ApiService);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);

  readonly keys = QUEUE_KEYS;
  readonly tops = [5, 20, 50, 100];
  readonly fmt = { dateTime };

  readonly params = signal<PeekParams>({
    key: asQueueKey(this.route.snapshot.queryParamMap.get('q')),
    top: 20,
  });
  readonly peek = livePoll(this.params, (p) => this.api.queueMessages(p.key, p.top));

  choose(key: QueueKey): void {
    this.params.update((p) => ({ ...p, key }));
    void this.router.navigate([], { relativeTo: this.route, queryParams: { q: key }, replaceUrl: true });
  }

  setTop(top: number): void {
    this.params.update((p) => ({ ...p, top }));
  }

  fields(o: Record<string, unknown> | null): [string, unknown][] {
    return o ? Object.entries(o) : [];
  }
}

export function asQueueKey(text: string | null): QueueKey {
  return (QUEUE_KEYS as readonly string[]).includes(text ?? '') ? (text as QueueKey) : 'intake';
}
