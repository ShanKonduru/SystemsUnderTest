import { TestBed } from '@angular/core/testing';

import { App } from '../app';
import { StatusChip } from '../shared/status-chip';
import { answer, answerError, byTestId, http, settle, testProviders, text } from '../testing/setup';
import { Errors } from './errors';
import { Queues, asQueueKey } from './queues';

describe('Errors page (section 9.5)', () => {
  beforeEach(() => TestBed.configureTestingModule({ imports: [Errors], providers: testProviders() }));
  afterEach(() => http().verify());

  it('lists errors and expands a row to the raw hex', async () => {
    const f = TestBed.createComponent(Errors);
    await settle(f);
    answer('/api/errors', {
      items: [{
        id: 7, service: 'Intake', queue: '.\\private$\\harbor.claims.intake', msmq_message_id: '{abc}\\1',
        error_code: 'BAD_ENVELOPE', detail: 'wrong magic', created_utc: 0, raw_size: 4, raw_hex: 'de ad be ef',
      }],
      page: 1, size: 25, total: 1,
    });
    await settle(f);
    expect(text(f, 'errors-total')).toBe('1 error');
    expect(byTestId(f, 'error-row-7')?.getAttribute('data-error-code')).toBe('BAD_ENVELOPE');
    expect(byTestId(f, 'error-raw-7')).toBeNull();
    (byTestId(f, 'error-expand') as HTMLButtonElement).click();
    await settle(f);
    expect(text(f, 'error-hex')).toBe('de ad be ef');
  });

  it('filters by service', async () => {
    const f = TestBed.createComponent(Errors);
    await settle(f);
    answer('/api/errors', { items: [], page: 1, size: 25, total: 0 });
    f.componentInstance.setService('Validator');
    await settle(f);
    const req = http().expectOne((r) => r.url === '/api/errors');
    expect(req.request.params.get('service')).toBe('Validator');
    req.flush({ items: [], page: 1, size: 25, total: 0 });
    await settle(f);
    expect(text(f, 'errors-empty')).toBe('No errors logged.');
  });
});

describe('Queues page (section 9.4)', () => {
  beforeEach(() => TestBed.configureTestingModule({ imports: [Queues], providers: testProviders() }));
  afterEach(() => http().verify());

  it('only accepts known queue keys from the URL', () => {
    expect(asQueueKey('error')).toBe('error');
    expect(asQueueKey('nope')).toBe('intake');
    expect(asQueueKey(null)).toBe('intake');
  });

  it('peeks the chosen queue and shows decoded fields and hex', async () => {
    const f = TestBed.createComponent(Queues);
    await settle(f);
    answer('/api/queues/intake/messages', { key: 'intake', path: 'p', count: 0, messages: [] });
    await settle(f);
    expect(text(f, 'queue-empty')).toBe('The queue is empty.');

    f.componentInstance.choose('result');
    await settle(f);
    answer('/api/queues/result/messages', {
      key: 'result', path: '.\\private$\\harbor.claims.result', count: 3, messages: [{
        id: 'm1', label: 'ClaimResult', correlation_id: 'c1', app_specific: 4, size: 124, arrived_utc: 0,
        type_name: 'ClaimResult', header: { magic: '0x4C434348', msg_type: 4 },
        body: { claim_id: 'CLM-000123', status: 'ADJUDICATED', paid_cents: 3600 }, decode_error: null,
        hex: '48 43 43 4c',
      }],
    });
    await settle(f);
    expect(text(f, 'queue-count')).toBe('3');
    expect(text(f, 'message-label')).toBe('ClaimResult');
    expect(text(f, 'message-claim-id')).toBe('CLM-000123');
    expect(byTestId(f, 'message-body')?.textContent).toContain('paid_cents');
    expect(f.componentInstance.fields({ a: 1 })).toEqual([['a', 1]]);
    expect(f.componentInstance.fields(null)).toEqual([]);
  });
});

describe('App shell', () => {
  beforeEach(() => TestBed.configureTestingModule({ imports: [App], providers: testProviders() }));
  afterEach(() => http().verify());

  it('has a link to every section 9 screen', async () => {
    const f = TestBed.createComponent(App);
    await settle(f);
    answer('/api/health', { status: 'ok', version: '0.8.0', time_utc: 0, database: 'ok' });
    await settle(f);
    for (const id of ['dashboard', 'claims', 'files', 'queues', 'errors', 'submit']) {
      expect(byTestId(f, `nav-${id}`)).withContext(id).not.toBeNull();
    }
    expect(byTestId(f, 'api-status')?.getAttribute('data-state')).toBe('ok');
    expect(text(f, 'brand')).toBe('Harbor Mutual Claims Monitor');
  });

  it('shows a degraded API (no database) and an unreachable one', async () => {
    const f = TestBed.createComponent(App);
    await settle(f);
    answer('/api/health', { status: 'ok', version: '0.8.0', time_utc: 0, database: 'error: not found' });
    await settle(f);
    expect(byTestId(f, 'api-status')?.getAttribute('data-state')).toBe('degraded');
  });

  it('shows the API as down when it does not answer', async () => {
    const f = TestBed.createComponent(App);
    await settle(f);
    http().expectOne('/api/health').error(new ProgressEvent('error')); // network failure: status 0
    await settle(f);
    expect(byTestId(f, 'api-status')?.getAttribute('data-state')).toBe('down');
  });
});

describe('StatusChip', () => {
  beforeEach(() => TestBed.configureTestingModule({ imports: [StatusChip], providers: testProviders() }));

  it('colours each claim, file and file-claim status (section 9.2, step 13)', async () => {
    for (const s of ['RECEIVED', 'VALIDATED', 'ADJUDICATED', 'REJECTED', 'ERROR', 'PROCESSING', 'ACCEPTED',
                     'PARTIAL', 'SENT']) {
      const f = TestBed.createComponent(StatusChip);
      f.componentRef.setInput('status', s);
      await settle(f);
      const chip = (f.nativeElement as HTMLElement).querySelector('.chip')!;
      expect(chip.textContent?.trim()).toBe(s);
      expect(chip.classList).toContain(`status-${s.toLowerCase()}`);
      expect(chip.getAttribute('data-status')).toBe(s);
    }
  });
});
