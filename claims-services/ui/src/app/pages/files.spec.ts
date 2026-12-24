import { TestBed } from '@angular/core/testing';

import { FileDetail, IngestClaim, IngestFile } from '../core/models';
import { answer, answerError, byTestId, http, settle, testProviders, text } from '../testing/setup';
import { FileDetailPage } from './file-detail';
import { Files, filesFromQuery, filesToQuery } from './files';

function ingestFile(over: Partial<IngestFile> = {}): IngestFile {
  return {
    file_id: 1,
    original_name: 'batch1.837',
    stored_name: '20261113T101500123_batch1.837',
    sha256: 'ab'.repeat(32),
    size_bytes: 1234,
    interchange_control: '000000001',
    status: 'ACCEPTED',
    error_code: null,
    detail: null,
    claims_total: 2,
    claims_sent: 2,
    claims_rejected: 0,
    received_utc: 1_794_564_900_123,
    completed_utc: 1_794_564_900_456,
    ...over,
  };
}

function ingestClaim(over: Partial<IngestClaim> = {}): IngestClaim {
  return {
    file_id: 1, seq: 1, claim_id: 'CLM-000123', correlation_id: 'c-1', outcome: 'SENT', error_code: null,
    detail: null, segment_no: 11, pipeline_claim_id: null, claim_status: null, reject_code: null, ...over,
  };
}

const page = (items: IngestFile[]) => ({ items, page: 1, size: 25, total: items.length });

describe('Files page (step 13)', () => {
  beforeEach(() => TestBed.configureTestingModule({ imports: [Files], providers: testProviders() }));
  afterEach(() => http().verify());

  async function render(items: IngestFile[]) {
    const f = TestBed.createComponent(Files);
    await settle(f);
    answer('/api/files', page(items));
    await settle(f);
    return f;
  }

  it('lists files with status, counts and the file-level error', async () => {
    const f = await render([
      ingestFile({ file_id: 3, original_name: 'broken.837', status: 'REJECTED', error_code: 'F004',
                   detail: 'segment 17: SE01 says 99', claims_total: 0, claims_sent: 0 }),
      ingestFile({ file_id: 2, original_name: 'mixed.837', status: 'PARTIAL', claims_total: 3, claims_sent: 2,
                   claims_rejected: 1 }),
      ingestFile({ file_id: 1, status: 'PROCESSING', completed_utc: null }),
    ]);
    expect(text(f, 'files-total')).toBe('3 files');
    const row3 = byTestId(f, 'file-row-3')!;
    expect(row3.getAttribute('data-status')).toBe('REJECTED');
    expect(row3.querySelector('[data-testid="file-error"]')?.textContent).toContain('F004');
    expect(row3.querySelector('[data-testid="file-link"]')?.getAttribute('href')).toBe('/files/3');
    const row2 = byTestId(f, 'file-row-2')!;
    expect(row2.querySelector('[data-testid="file-claims-sent"]')?.textContent?.trim()).toBe('2');
    expect(row2.querySelector('[data-testid="file-claims-rejected"]')?.textContent?.trim()).toBe('1');
    expect(row2.querySelector('[data-status]')?.getAttribute('data-status')).toBe('PARTIAL');
    expect(byTestId(f, 'file-row-1')?.textContent).toContain('–'); // PROCESSING: no "took" yet
  });

  it('filters by status and search text', async () => {
    const f = await render([]);
    expect(text(f, 'files-empty')).toBe('No files match these filters.');
    f.componentInstance.set({ status: 'PARTIAL', q: 'mixed' });
    await settle(f);
    const req = http().expectOne((r) => r.url === '/api/files');
    expect(req.request.params.toString()).toBe('status=PARTIAL&q=mixed&page=1&size=25');
    req.flush(page([]));
  });

  it('uploads the chosen file under its own name and highlights its row', async () => {
    const f = await render([]);
    const blob = new Blob(['ISA*00~']);
    f.componentInstance.upload(blob, 'batch1.837');
    await settle(f);
    const req = http().expectOne((r) => r.url === '/api/files' && r.method === 'POST');
    expect(req.request.params.get('name')).toBe('batch1.837');
    expect(req.request.headers.get('Content-Type')).toBe('application/octet-stream');
    expect(req.request.body).toBe(blob);
    expect(text(f, 'upload-button')).toBe('Uploading…');
    req.flush({ name: 'batch1.837', size_bytes: 7, sha256: 'ab'.repeat(32), inbox_path: 'C:\\x\\batch1.837' },
              { status: 202, statusText: 'Accepted' });
    await settle(f);
    expect(text(f, 'upload-result')).toContain('Uploaded batch1.837 (7 bytes)');
    expect(f.componentInstance.isUploaded(ingestFile())).toBeTrue();
    expect(f.componentInstance.isUploaded(ingestFile({ sha256: 'cd'.repeat(32) }))).toBeFalse();
    expect(f.componentInstance.isUploaded(ingestFile({ original_name: 'other.837' }))).toBeFalse();
  });

  it('shows why an upload was refused', async () => {
    const f = await render([]);
    f.componentInstance.upload(new Blob(['x']), 'claims.txt');
    await settle(f);
    answerError('/api/files', 422, 'name: the service only picks up *.837; *.x12; *.edi');
    await settle(f);
    expect(text(f, 'upload-error')).toBe('422: name: the service only picks up *.837; *.x12; *.edi');
    expect(byTestId(f, 'upload-result')).toBeNull();
    expect(text(f, 'upload-button')).toBe('Upload an 837 file');
  });

  it('keeps the filter in the URL', () => {
    const q = new Map([['status', 'REJECTED'], ['page', '2'], ['size', 'x']]);
    const filter = filesFromQuery({ get: (n) => q.get(n) ?? null });
    expect(filter).toEqual({ status: 'REJECTED', q: '', page: 2, size: 25 });
    expect(filesToQuery(filter)).toEqual({ status: 'REJECTED', q: null, page: 2, size: null });
  });
});

describe('File detail page (step 13)', () => {
  beforeEach(() => TestBed.configureTestingModule({ imports: [FileDetailPage], providers: testProviders() }));
  afterEach(() => http().verify());

  async function render(detail: FileDetail | null, status = 200) {
    const f = TestBed.createComponent(FileDetailPage);
    f.componentRef.setInput('id', '1');
    await settle(f);
    if (detail) answer('/api/files/1', detail);
    else answerError('/api/files/1', status, 'file 1 not found');
    await settle(f);
    return f;
  }

  it('shows each claim at the gate and in the pipeline, with links, and the ack', async () => {
    const ack = { status: 'PARTIAL', claims_sent: 2 };
    const f = await render({
      file: ingestFile({ status: 'PARTIAL', claims_total: 3, claims_sent: 2, claims_rejected: 1 }),
      claims: [
        ingestClaim({ pipeline_claim_id: 'CLM-000123', claim_status: 'ADJUDICATED' }),
        ingestClaim({ seq: 2, claim_id: 'CLM-000124', pipeline_claim_id: 'CLM-000124', claim_status: 'REJECTED',
                      reject_code: 'V002' }),
        ingestClaim({ seq: 3, claim_id: '', correlation_id: null, outcome: 'REJECTED', error_code: 'C001',
                      detail: 'no SV1' }),
      ],
      ack,
      ack_path: 'C:\\edi\\archive\\x.ack.json',
    });
    expect(text(f, 'file-name')).toBe('batch1.837');
    expect(text(f, 'file-detail-status')).toBe('PARTIAL');
    expect(text(f, 'file-counts')).toBe('3 in the file · 2 sent · 1 rejected');
    const c1 = byTestId(f, 'file-claim-1')!;
    expect(c1.getAttribute('data-outcome')).toBe('SENT');
    expect(c1.querySelector('[data-testid="file-claim-link"]')?.getAttribute('href')).toBe('/claims/CLM-000123');
    expect(c1.querySelector('[data-testid="file-claim-pipeline"]')?.textContent).toContain('ADJUDICATED');
    expect(byTestId(f, 'file-claim-2')?.textContent).toContain('V002');
    const c3 = byTestId(f, 'file-claim-3')!;
    expect(c3.getAttribute('data-outcome')).toBe('REJECTED');
    expect(c3.querySelector('[data-testid="file-claim-id"]')?.textContent?.trim()).toBe('(blank)');
    expect(c3.querySelector('[data-testid="file-claim-code"]')?.textContent?.trim()).toBe('C001');
    expect(c3.querySelector('[data-testid="file-claim-pipeline"]')?.textContent).toContain('stopped at the gate');
    expect(JSON.parse(text(f, 'file-ack-json')!)).toEqual(ack);
    expect(byTestId(f, 'file-rejection')).toBeNull();
  });

  it('shows a rejected file with its error code and no claims', async () => {
    const f = await render({
      file: ingestFile({ status: 'REJECTED', error_code: 'F009', detail: 'duplicate of file 4', claims_total: 0,
                         claims_sent: 0 }),
      claims: [], ack: null, ack_path: null,
    });
    expect(text(f, 'file-error-code')).toBe('F009');
    expect(text(f, 'file-error-detail')).toBe('duplicate of file 4');
    expect(byTestId(f, 'file-claims')).toBeNull();
    expect(text(f, 'file-ack-none')).toBe('The ack file could not be read.');
  });

  it('says a PROCESSING file is being worked on, and a sent claim not stored yet', async () => {
    const f = await render({
      file: ingestFile({ status: 'PROCESSING', completed_utc: null, claims_total: 0, claims_sent: 0 }),
      claims: [ingestClaim()], ack: null, ack_path: null,
    });
    expect(byTestId(f, 'file-processing')).not.toBeNull();
    expect(text(f, 'file-ack-none')).toBe('Written when the file is done.');
    expect(byTestId(f, 'file-claim-1')?.textContent).toContain('not stored by Intake');
  });

  it('says when there is no such file', async () => {
    const f = await render(null, 404);
    expect(text(f, 'file-not-found')).toBe('No file with this ID.');
  });

  it('shows other API errors', async () => {
    const f = await render(null, 503);
    expect(text(f, 'file-detail-error')).toBe('503: file 1 not found');
  });
});
