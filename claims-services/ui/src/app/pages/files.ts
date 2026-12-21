import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatPaginatorModule, PageEvent } from '@angular/material/paginator';
import { MatSelectModule } from '@angular/material/select';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import { ApiService } from '../core/api.service';
import { count, dateTime, duration } from '../core/format';
import { FILE_STATUSES, FileFilter, IngestFile, UploadFileResponse } from '../core/models';
import { describeError, livePoll } from '../core/polling';
import { StatusChip } from '../shared/status-chip';

/** Step 13: "Which 837 files came in, and what happened to them?" The list refreshes by
 *  itself, so an uploaded file shows up PROCESSING and then its outcome. Filters live in the
 *  URL, like the claims list. */
@Component({
  selector: 'hc-files',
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
  templateUrl: './files.html',
  styleUrl: './files.scss',
})
export class Files {
  private readonly api = inject(ApiService);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);

  readonly statuses = FILE_STATUSES;
  readonly fmt = { count, dateTime, duration };
  readonly accept = '.837,.x12,.edi';

  readonly filter = signal<FileFilter>(filesFromQuery(this.route.snapshot.queryParamMap));
  readonly files = livePoll(this.filter, (f) => this.api.files(f));

  /** The last upload (the row with its SHA-256 is highlighted), or why it failed. */
  readonly uploaded = signal<UploadFileResponse | null>(null);
  readonly uploadError = signal<string | null>(null);
  readonly uploading = signal(false);

  set(changes: Partial<FileFilter>): void {
    const next: FileFilter = { ...this.filter(), page: 1, ...changes };
    if (JSON.stringify(next) === JSON.stringify(this.filter())) return;
    this.filter.set(next);
    void this.router.navigate([], { relativeTo: this.route, queryParams: filesToQuery(next), replaceUrl: true });
  }

  clear(): void {
    this.set({ status: '', q: '' });
  }

  onPage(e: PageEvent): void {
    this.set({ page: e.pageIndex + 1, size: e.pageSize });
  }

  /** The file input's change event: upload the chosen file under its own name. */
  onChoose(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = ''; // choosing the same file again fires change again
    if (file) this.upload(file, file.name);
  }

  upload(file: Blob, name: string): void {
    this.uploading.set(true);
    this.uploadError.set(null);
    this.uploaded.set(null);
    this.api.uploadFile(file, name).subscribe({
      next: (r) => {
        this.uploading.set(false);
        this.uploaded.set(r);
      },
      error: (e: unknown) => {
        this.uploading.set(false);
        this.uploadError.set(describeError(e));
      },
    });
  }

  isUploaded(f: IngestFile): boolean {
    const u = this.uploaded();
    return !!u && u.sha256 === f.sha256 && u.name === f.original_name;
  }

  /** How long the service took, received -> completed. */
  took(f: IngestFile): number | null {
    return f.completed_utc === null ? null : f.completed_utc - f.received_utc;
  }
}

export function filesFromQuery(q: { get(name: string): string | null }): FileFilter {
  const num = (name: string, fallback: number) => {
    const n = Number(q.get(name));
    return Number.isInteger(n) && n > 0 ? n : fallback;
  };
  return { status: q.get('status') ?? '', q: q.get('q') ?? '', page: num('page', 1), size: num('size', 25) };
}

export function filesToQuery(f: FileFilter): Record<string, string | number | null> {
  return {
    status: f.status || null,
    q: f.q || null,
    page: f.page && f.page > 1 ? f.page : null,
    size: f.size && f.size !== 25 ? f.size : null,
  };
}
