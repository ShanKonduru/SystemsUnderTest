import { TestBed } from '@angular/core/testing';

import { claim, happyDetail } from '../testing/fixtures';
import { answer, answerError, byTestId, http, settle, testProviders, text } from '../testing/setup';
import { ClaimDetailPage } from './claim-detail';

describe('ClaimDetailPage (section 9.3)', () => {
  beforeEach(() => TestBed.configureTestingModule({ imports: [ClaimDetailPage], providers: testProviders() }));
  afterEach(() => http().verify());

  async function render(id = 'CLM-000123') {
    const f = TestBed.createComponent(ClaimDetailPage);
    f.componentRef.setInput('id', id);
    await settle(f);
    return f;
  }

  it('shows the header, the adjudication breakdown and the timed timeline (section 10.1)', async () => {
    const f = await render();
    answer('/api/claims/CLM-000123', happyDetail());
    await settle(f);
    expect(text(f, 'detail-claim-id')).toBe('CLM-000123');
    expect(text(f, 'detail-status')).toBe('ADJUDICATED');
    expect(text(f, 'detail-correlation-id')).toBe('3f2a0000-0000-4000-8000-000000000001');
    expect(text(f, 'amount-allowed')).toBe('$120.00');
    expect(text(f, 'amount-copay')).toBe('− $25.00');
    expect(text(f, 'amount-deductible')).toBe('− $50.00');
    expect(text(f, 'amount-coinsurance')).toBe('− $9.00');
    expect(text(f, 'amount-paid')).toBe('$36.00');
    expect(text(f, 'amount-patient-resp')).toBe('$84.00');
    expect(text(f, 'detail-latency')).toBe('604 ms');
    const events = [...(f.nativeElement as HTMLElement).querySelectorAll('[data-testid="timeline-event"]')];
    expect(events.map((e) => e.getAttribute('data-event-type'))).toEqual([
      'RECEIVED', 'FORWARDED', 'VALIDATED', 'ADJUDICATED', 'RESULT_PUBLISHED',
    ]);
    expect(events[2].textContent).toContain('+210 ms');
    expect(byTestId(f, 'detail-rejection')).toBeNull();
    expect(text(f, 'detail-source')).toBe('sent straight to harbor.claims.intake');
  });

  it('links a claim that came in an 837 file to that file (step 13)', async () => {
    const f = await render();
    answer('/api/claims/CLM-000123', { ...happyDetail(), file: { file_id: 4, original_name: 'monday.837', seq: 2 } });
    await settle(f);
    expect(text(f, 'detail-source')).toBe('claim 2 of file monday.837');
    expect(byTestId(f, 'detail-source-file')?.getAttribute('href')).toBe('/files/4');
  });

  it('shows the reject code and reason instead of a breakdown (section 10.2)', async () => {
    const f = await render();
    const d = happyDetail();
    answer('/api/claims/CLM-000123', {
      claim: claim({ status: 'REJECTED', reject_code: 'V005', reject_reason: 'CPT 99999 not covered by payer PAYER-A',
                     adjudicated_utc: null, paid_cents: null }),
      adjudication: null,
      events: d.events.slice(0, 2),
    });
    await settle(f);
    expect(text(f, 'detail-reject-code')).toBe('V005');
    expect(text(f, 'detail-reject-reason')).toBe('CPT 99999 not covered by payer PAYER-A');
    expect(byTestId(f, 'detail-breakdown')).toBeNull();
  });

  it('waits for a just-submitted claim instead of failing (404)', async () => {
    const f = await render('CLM-000999');
    answerError('/api/claims/CLM-000999', 404, 'claim CLM-000999 not found');
    await settle(f);
    expect(text(f, 'detail-waiting')).toContain('Waiting for CLM-000999');
    expect(byTestId(f, 'detail-error')).toBeNull();
  });

  it('shows other errors', async () => {
    const f = await render();
    answerError('/api/claims/CLM-000123', 503, 'database not found');
    await settle(f);
    expect(text(f, 'detail-error')).toBe('503: database not found');
  });
});
