import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { claim } from '../testing/fixtures';
import { answer, byTestId, http, settle, testProviders, text } from '../testing/setup';
import { Claims, fromQuery, toQuery } from './claims';

describe('claims filter <-> URL', () => {
  const q = (o: Record<string, string>) => ({ get: (k: string) => o[k] ?? null });

  it('reads the filter from the URL with defaults', () => {
    expect(fromQuery(q({}))).toEqual({ status: '', payer: '', from: '', to: '', q: '', page: 1, size: 25 });
    expect(fromQuery(q({ status: 'REJECTED', page: '3', size: '50', q: 'CLM' }))).toEqual({
      status: 'REJECTED', payer: '', from: '', to: '', q: 'CLM', page: 3, size: 50,
    });
    expect(fromQuery(q({ page: 'x', size: '-1' }))).toEqual(jasmine.objectContaining({ page: 1, size: 25 }));
  });

  it('writes only non-default values back', () => {
    expect(toQuery({ status: '', page: 1, size: 25 })).toEqual({
      status: null, payer: null, from: null, to: null, q: null, page: null, size: null,
    });
    expect(toQuery({ status: 'VALIDATED', from: '2026-11-01', page: 2, size: 50 })).toEqual(
      jasmine.objectContaining({ status: 'VALIDATED', from: '2026-11-01', page: 2, size: 50 }),
    );
  });
});

describe('Claims page (section 9.2)', () => {
  beforeEach(() => TestBed.configureTestingModule({ imports: [Claims], providers: testProviders() }));
  afterEach(() => http().verify());

  it('lists claims with money, status chips, reject codes and latency', async () => {
    const f = TestBed.createComponent(Claims);
    await settle(f);
    answer('/api/claims', {
      items: [
        claim(),
        claim({ claim_id: 'CLM-000124', status: 'REJECTED', reject_code: 'V005', adjudicated_utc: null,
                paid_cents: null, validated_utc: 1_794_000_000_026 }),
      ],
      page: 1, size: 25, total: 2,
    });
    await settle(f);
    const row = byTestId(f, 'claim-row-CLM-000123')!;
    expect(row.getAttribute('data-status')).toBe('ADJUDICATED');
    expect(row.textContent).toContain('$150.00');
    expect(row.querySelector('[data-testid="claim-paid"]')?.textContent?.trim()).toBe('$36.00');
    expect(row.textContent).toContain('2026-11-01');
    expect(row.textContent).toContain('604 ms');
    const rejected = byTestId(f, 'claim-row-CLM-000124')!;
    expect(rejected.querySelector('[data-testid="claim-reject-code"]')?.textContent?.trim()).toBe('V005');
    expect(rejected.querySelector('.chip')?.classList).toContain('status-rejected');
    expect(rejected.textContent).toContain('26 ms');
  });

  it('changing a filter re-queries from page 1 and puts it in the URL', async () => {
    const router = TestBed.inject(Router);
    const nav = spyOn(router, 'navigate').and.resolveTo(true);
    const f = TestBed.createComponent(Claims);
    await settle(f);
    answer('/api/claims', { items: [], page: 1, size: 25, total: 0 });
    await settle(f);
    expect(text(f, 'claims-empty')).toBe('No claims match these filters.');

    f.componentInstance.set({ status: 'REJECTED' });
    await settle(f);
    const req = http().expectOne((r) => r.url === '/api/claims');
    expect(req.request.params.get('status')).toBe('REJECTED');
    expect(req.request.params.get('page')).toBe('1');
    req.flush({ items: [], page: 1, size: 25, total: 0 });
    expect(nav.calls.mostRecent().args[1]?.queryParams).toEqual(jasmine.objectContaining({ status: 'REJECTED' }));

    f.componentInstance.set({ status: 'REJECTED' }); // no change: no new request
    await settle(f);
    http().expectNone((r) => r.url === '/api/claims');
  });
});
