import { TestBed } from '@angular/core/testing';

import { http, testProviders } from '../testing/setup';
import { ApiService, toParams } from './api.service';

describe('toParams', () => {
  it('drops empty filter values', () => {
    const p = toParams({ status: 'REJECTED', payer: '', q: undefined, from: null, page: 2 });
    expect(p.keys()).toEqual(['status', 'page']);
    expect(p.get('page')).toBe('2');
  });
});

describe('ApiService', () => {
  let api: ApiService;

  beforeEach(() => {
    TestBed.configureTestingModule({ providers: testProviders() });
    api = TestBed.inject(ApiService);
  });

  afterEach(() => http().verify());

  it('calls the section 8 endpoints with relative URLs', () => {
    api.health().subscribe();
    api.services().subscribe();
    api.queues().subscribe();
    api.stats().subscribe();
    for (const url of ['/api/health', '/api/services', '/api/queues', '/api/stats']) {
      const req = http().expectOne(url);
      expect(req.request.method).toBe('GET');
      req.flush({});
    }
  });

  it('lists files with filters and gets one file (step 13)', () => {
    api.files({ status: 'PARTIAL', q: '', page: 2 }).subscribe();
    const list = http().expectOne((r) => r.url === '/api/files');
    expect(list.request.method).toBe('GET');
    expect(list.request.params.toString()).toBe('status=PARTIAL&page=2');
    list.flush({ items: [], page: 2, size: 25, total: 0 });
    api.file(7).subscribe();
    http().expectOne('/api/files/7').flush({});
  });

  it('uploads a file as raw bytes with its name as a query parameter', () => {
    const blob = new Blob(['ISA*00~']);
    api.uploadFile(blob, 'a b.837').subscribe();
    const req = http().expectOne((r) => r.url === '/api/files');
    expect(req.request.method).toBe('POST');
    expect(req.request.params.get('name')).toBe('a b.837');
    expect(req.request.headers.get('Content-Type')).toBe('application/octet-stream');
    expect(req.request.body).toBe(blob);
    req.flush({});
  });

  it('passes claim filters as query parameters', () => {
    api.claims({ status: 'VALIDATED', payer: 'PAYER-A', from: '2026-11-01', q: '', page: 3, size: 50 }).subscribe();
    const req = http().expectOne((r) => r.url === '/api/claims');
    expect(req.request.params.toString()).toBe('status=VALIDATED&payer=PAYER-A&from=2026-11-01&page=3&size=50');
    req.flush({ items: [], page: 3, size: 50, total: 0 });
  });

  it('encodes IDs in paths', () => {
    api.claim('CLM 1/2').subscribe();
    const detail = http().expectOne('/api/claims/CLM%201%2F2');
    expect(detail.request.method).toBe('GET');
    detail.flush({});
    api.queueMessages('error', 5).subscribe();
    const peek = http().expectOne((r) => r.url === '/api/queues/error/messages');
    expect(peek.request.params.get('top')).toBe('5');
    peek.flush({});
  });

  it('asks for errors by service and page', () => {
    api.errors('Intake', 2, 10).subscribe();
    const first = http().expectOne((r) => r.url === '/api/errors');
    expect(first.request.params.toString()).toBe('service=Intake&page=2&size=10');
    first.flush({});
    api.errors(undefined, 1, 1).subscribe();
    const second = http().expectOne((r) => r.url === '/api/errors');
    expect(second.request.params.toString()).toBe('page=1&size=1');
    second.flush({});
  });

  it('loads all reference data in one go', () => {
    let got: unknown;
    api.reference().subscribe((r) => (got = r));
    for (const kind of ['patients', 'providers', 'fees', 'plans']) {
      http().expectOne(`/api/reference/${kind}`).flush([kind]);
    }
    expect(got).toEqual({ patients: ['patients'], providers: ['providers'], fees: ['fees'], plans: ['plans'] });
  });

  it('posts a claim', () => {
    const claim = {
      patient_id: 'P-1001', provider_npi: '1234567893', payer_code: 'PAYER-A', service_date: '20261101',
      cpt_code: '99213', icd10_code: 'J06.9', units: 1, billed_amount_cents: 15000,
    };
    api.submitClaim(claim).subscribe();
    const req = http().expectOne('/api/claims');
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual(claim);
    req.flush({ claim_id: 'CLM-000001', correlation_id: 'x' });
  });
});
