import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable, forkJoin } from 'rxjs';

import {
  ClaimDetail,
  ClaimFilter,
  Claim,
  ErrorEntry,
  FileDetail,
  FileFilter,
  Health,
  IngestFile,
  Page,
  QueueKey,
  QueueMessages,
  QueueStatus,
  ReferenceData,
  ServiceStatus,
  Stats,
  SubmitClaimRequest,
  SubmitClaimResponse,
  UploadFileResponse,
  Patient,
  Provider,
  Fee,
  Plan,
} from './models';

/** The monitoring API (DESIGN.md section 8). URLs are relative: the API serves the
 *  built UI, and `ng serve` proxies /api to it (proxy.conf.json). */
@Injectable({ providedIn: 'root' })
export class ApiService {
  private readonly http = inject(HttpClient);

  health(): Observable<Health> {
    return this.http.get<Health>('/api/health');
  }

  services(): Observable<ServiceStatus[]> {
    return this.http.get<ServiceStatus[]>('/api/services');
  }

  queues(): Observable<QueueStatus[]> {
    return this.http.get<QueueStatus[]>('/api/queues');
  }

  queueMessages(key: QueueKey, top = 20): Observable<QueueMessages> {
    return this.http.get<QueueMessages>(`/api/queues/${encodeURIComponent(key)}/messages`, {
      params: { top },
    });
  }

  claims(filter: ClaimFilter = {}): Observable<Page<Claim>> {
    return this.http.get<Page<Claim>>('/api/claims', { params: toParams(filter) });
  }

  claim(claimId: string): Observable<ClaimDetail> {
    return this.http.get<ClaimDetail>(`/api/claims/${encodeURIComponent(claimId)}`);
  }

  stats(): Observable<Stats> {
    return this.http.get<Stats>('/api/stats');
  }

  errors(service?: string, page = 1, size = 25): Observable<Page<ErrorEntry>> {
    return this.http.get<Page<ErrorEntry>>('/api/errors', {
      params: toParams({ service, page, size }),
    });
  }

  reference(): Observable<ReferenceData> {
    return forkJoin({
      patients: this.http.get<Patient[]>('/api/reference/patients'),
      providers: this.http.get<Provider[]>('/api/reference/providers'),
      fees: this.http.get<Fee[]>('/api/reference/fees'),
      plans: this.http.get<Plan[]>('/api/reference/plans'),
    });
  }

  submitClaim(claim: SubmitClaimRequest): Observable<SubmitClaimResponse> {
    return this.http.post<SubmitClaimResponse>('/api/claims', claim);
  }

  files(filter: FileFilter = {}): Observable<Page<IngestFile>> {
    return this.http.get<Page<IngestFile>>('/api/files', { params: toParams(filter) });
  }

  file(fileId: number | string): Observable<FileDetail> {
    return this.http.get<FileDetail>(`/api/files/${encodeURIComponent(fileId)}`);
  }

  /** Demo only: the file's bytes, as they are, into the service's inbox. */
  uploadFile(file: Blob, name: string): Observable<UploadFileResponse> {
    return this.http.post<UploadFileResponse>('/api/files', file, {
      params: { name },
      headers: { 'Content-Type': 'application/octet-stream' },
    });
  }
}

/** Query parameters without the empty ones (an empty filter means "any"). */
export function toParams(values: object): HttpParams {
  let params = new HttpParams();
  for (const [key, value] of Object.entries(values)) {
    if (value === undefined || value === null || value === '') continue;
    params = params.set(key, String(value));
  }
  return params;
}
