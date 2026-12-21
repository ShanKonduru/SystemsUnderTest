import { TestBed } from '@angular/core/testing';

import { queue, service } from '../testing/fixtures';
import { answer, answerError, byTestId, http, settle, testProviders, text } from '../testing/setup';
import { Dashboard } from './dashboard';

const STATS = {
  generated_utc: 0,
  by_status: { all: {}, today: { RECEIVED: 2, VALIDATED: 151, REJECTED: 150, ADJUDICATED: 1050 } },
  throughput: {
    last_5_min: { completed: 210, per_minute: 42 },
    last_15_min: { completed: 0, per_minute: 0 },
    last_60_min: { completed: 0, per_minute: 0 },
  },
  latency: { count: 1050, avg_ms: 820, p95_ms: 1900 },
  rejections: { finished: 1200, rejected: 150, rate: 0.125, by_code: { V005: 150 } },
  files: {
    all: { received: 40, processing: 0, accepted: 30, partial: 6, rejected: 4 },
    today: { received: 12, processing: 1, accepted: 8, partial: 2, rejected: 1 },
  },
};

function queues(adjudicate: number) {
  return [
    queue({ key: 'intake', count: 0 }),
    queue({ key: 'validate', count: 0 }),
    queue({ key: 'adjudicate', count: adjudicate }),
    queue({ key: 'result', count: 1212 }),
    queue({ key: 'error', exists: false, count: null }),
  ];
}

describe('Dashboard (section 9.1)', () => {
  beforeEach(() => TestBed.configureTestingModule({ imports: [Dashboard], providers: testProviders() }));
  afterEach(() => http().verify());

  async function render(adjudicateDepth = 151) {
    const f = TestBed.createComponent(Dashboard);
    await settle(f);
    answer('/api/services', [
      service({ key: 'file_ingest', name: 'FileIngest', scm_name: 'HarborClaimFileIngest', messages_processed: 9 }),
      service(),
      service({ key: 'validator', name: 'Validator' }),
      service({ key: 'adjudicator', name: 'Adjudicator', scm_state: 'STOPPED', heartbeat_age_sec: 47, stale: true }),
    ]);
    answer('/api/queues', queues(adjudicateDepth));
    answer('/api/stats', STATS);
    answer('/api/errors', { items: [], page: 1, size: 1, total: 4 });
    await settle(f);
    return f;
  }

  it('shows each service with state, heartbeat and counters', async () => {
    const f = await render();
    expect(byTestId(f, 'service-tile-intake')?.getAttribute('data-health')).toBe('running');
    expect(text(f, 'service-state-intake')).toBe('RUNNING');
    expect(text(f, 'service-heartbeat-intake')).toBe('hb 2s');
    expect(text(f, 'service-processed-intake')).toBe('✓ 1,204');
    expect(text(f, 'service-failed-intake')).toBe('✗ 3');
    expect(byTestId(f, 'service-stale-intake')).toBeNull();
  });

  it('makes a stopped service obvious: red tile, stale heartbeat, busy input queue (section 10.4)', async () => {
    const f = await render();
    expect(byTestId(f, 'service-tile-adjudicator')?.getAttribute('data-health')).toBe('stopped');
    expect(text(f, 'service-stale-adjudicator')).toBe('⚠ stale');
    expect(byTestId(f, 'stage-adjudicator')?.getAttribute('data-health')).toBe('stopped');
    expect(text(f, 'queue-depth-adjudicate')).toBe('151');
    expect(byTestId(f, 'queue-adjudicate')?.getAttribute('data-level')).toBe('busy');
    expect(byTestId(f, 'queue-intake')?.getAttribute('data-level')).toBe('empty');
    expect(text(f, 'queue-depth-error')).toBe('missing');
  });

  it('shows the KPI row', async () => {
    const f = await render();
    expect(text(f, 'kpi-received')).toContain('1,353');
    expect(text(f, 'kpi-validated')).toContain('1,201'); // VALIDATED + ADJUDICATED
    expect(text(f, 'kpi-rejected')).toContain('150');
    expect(text(f, 'kpi-adjudicated')).toContain('1,050');
    expect(text(f, 'kpi-errors')).toContain('4');
    expect(text(f, 'kpi-latency-avg')).toContain('820 ms');
    expect(text(f, 'kpi-latency-p95')).toContain('1.9 s');
    expect(text(f, 'kpi-throughput')).toContain('42/min');
    expect(text(f, 'kpi-reject-rate')).toContain('12.5%');
  });

  it('shows the File Ingest service and the files received today (step 13)', async () => {
    const f = await render();
    expect(byTestId(f, 'service-tile-file_ingest')?.getAttribute('data-health')).toBe('running');
    expect(text(f, 'service-processed-file_ingest')).toBe('✓ 9');
    expect(byTestId(f, 'stage-file_ingest')?.getAttribute('data-health')).toBe('running');
    expect(byTestId(f, 'pipeline-files')?.getAttribute('href')).toBe('/files');
    expect(text(f, 'kpi-files-received')).toContain('12');
    expect(text(f, 'kpi-files-accepted')).toContain('8');
    expect(text(f, 'kpi-files-partial')).toContain('2');
    expect(text(f, 'kpi-files-rejected')).toContain('1');
    expect(byTestId(f, 'kpi-files-rejected')?.getAttribute('href')).toBe('/files?status=REJECTED');
  });

  it('leaves out the files row when the API does not count files', async () => {
    const f = TestBed.createComponent(Dashboard);
    await settle(f);
    answer('/api/services', [service()]);
    answer('/api/queues', queues(0));
    answer('/api/stats', { ...STATS, files: undefined });
    answer('/api/errors', { items: [], page: 1, size: 1, total: 0 });
    await settle(f);
    expect(byTestId(f, 'kpis-files')).toBeNull();
    expect(byTestId(f, 'stage-file_ingest')?.getAttribute('data-health')).toBeNull();
  });

  it('shows an error banner when the API fails', async () => {
    const f = TestBed.createComponent(Dashboard);
    await settle(f);
    answerError('/api/services', 503, 'database not found');
    answer('/api/queues', queues(0));
    answer('/api/stats', STATS);
    answer('/api/errors', { items: [], page: 1, size: 1, total: 0 });
    await settle(f);
    expect(text(f, 'dashboard-error')).toBe('503: database not found');
  });
});

describe('Dashboard polling', () => {
  beforeEach(() => TestBed.configureTestingModule({ imports: [Dashboard], providers: testProviders(30) }));

  it('marks a queue that grew since the last poll', async () => {
    const f = TestBed.createComponent(Dashboard);
    await settle(f);
    const respond = (depth: number) => {
      for (const r of http().match((x) => x.url === '/api/queues')) if (!r.cancelled) r.flush(queues(depth));
      for (const r of http().match((x) => x.url !== '/api/queues')) if (!r.cancelled) r.flush(r.request.url === '/api/errors'
        ? { items: [], page: 1, size: 1, total: 0 } : r.request.url === '/api/stats' ? STATS : []);
    };
    respond(2);
    await settle(f);
    expect(byTestId(f, 'queue-adjudicate')?.getAttribute('data-level')).toBe('ok');
    await new Promise((r) => setTimeout(r, 40));
    respond(5);
    await settle(f);
    expect(byTestId(f, 'queue-adjudicate')?.getAttribute('data-level')).toBe('growing');
    f.destroy();
  });
});
