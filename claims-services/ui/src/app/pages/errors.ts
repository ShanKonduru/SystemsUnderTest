import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatPaginatorModule, PageEvent } from '@angular/material/paginator';
import { MatSelectModule } from '@angular/material/select';

import { ApiService } from '../core/api.service';
import { dateTime } from '../core/format';
import { SERVICE_NAMES } from '../core/models';
import { livePoll } from '../core/polling';

interface ErrorParams {
  service: string;
  page: number;
  size: number;
}

/** Section 9.5: "What went wrong?" Expand a row to see the raw message as hex. */
@Component({
  selector: 'hc-errors',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [FormsModule, MatButtonModule, MatFormFieldModule, MatPaginatorModule, MatSelectModule],
  templateUrl: './errors.html',
  styleUrl: './errors.scss',
})
export class Errors {
  private readonly api = inject(ApiService);

  readonly services = SERVICE_NAMES;
  readonly fmt = { dateTime };
  readonly params = signal<ErrorParams>({ service: '', page: 1, size: 25 });
  readonly errors = livePoll(this.params, (p) => this.api.errors(p.service || undefined, p.page, p.size));
  readonly expanded = signal<ReadonlySet<number>>(new Set());

  setService(service: string): void {
    this.params.update((p) => ({ ...p, service, page: 1 }));
  }

  onPage(e: PageEvent): void {
    this.params.update((p) => ({ ...p, page: e.pageIndex + 1, size: e.pageSize }));
  }

  toggle(id: number): void {
    this.expanded.update((s) => {
      const next = new Set(s);
      if (!next.delete(id)) next.add(id);
      return next;
    });
  }
}
