import { happyDetail, queue, service } from '../testing/fixtures';
import { BUSY_QUEUE_DEPTH, claimLatency, queueLevel, serviceHealth, timeline } from './pipeline';

describe('queueLevel', () => {
  it('flags a missing queue', () => {
    expect(queueLevel(queue({ exists: false, count: null }), 0)).toBe('missing');
  });

  it('is empty or ok while the depth is steady or falling', () => {
    expect(queueLevel(queue({ count: 0 }), 0)).toBe('empty');
    expect(queueLevel(queue({ count: 3 }), 3)).toBe('ok');
    expect(queueLevel(queue({ count: 3 }), 5)).toBe('ok');
  });

  it('is growing when deeper than at the last poll', () => {
    expect(queueLevel(queue({ count: 4 }), 3)).toBe('growing');
  });

  it('has no trend on the first poll', () => {
    expect(queueLevel(queue({ count: 4 }), undefined)).toBe('ok');
    expect(queueLevel(queue({ count: 4 }), null)).toBe('ok');
  });

  it('is busy above the threshold, even when shrinking', () => {
    expect(queueLevel(queue({ count: BUSY_QUEUE_DEPTH + 1 }), 500)).toBe('busy');
    expect(queueLevel(queue({ count: BUSY_QUEUE_DEPTH }), BUSY_QUEUE_DEPTH)).toBe('ok');
    expect(queueLevel(queue({ count: 3 }), 0, 2)).toBe('busy');
  });
});

describe('serviceHealth', () => {
  it('maps the SCM state and heartbeat', () => {
    expect(serviceHealth(service())).toBe('running');
    expect(serviceHealth(service({ stale: true }))).toBe('stale');
    expect(serviceHealth(service({ scm_state: 'STOPPED' }))).toBe('stopped');
    expect(serviceHealth(service({ scm_state: 'START_PENDING' }))).toBe('other');
    expect(serviceHealth(service({ installed: false, scm_state: 'NOT_INSTALLED' }))).toBe('not-installed');
  });
});

describe('timeline', () => {
  it('orders events by id and times each step (section 9.3)', () => {
    const steps = timeline([...happyDetail().events].reverse());
    expect(steps.map((s) => s.event.event_type)).toEqual([
      'RECEIVED',
      'FORWARDED',
      'VALIDATED',
      'ADJUDICATED',
      'RESULT_PUBLISHED',
    ]);
    expect(steps.map((s) => s.sincePrevious)).toEqual([null, 4, 210, 390, 1]);
    expect(steps[4].sinceStart).toBe(605);
  });

  it('handles no events', () => {
    expect(timeline([])).toEqual([]);
  });
});

describe('claimLatency', () => {
  const base = { received_utc: 1000, validated_utc: null, adjudicated_utc: null, status: 'RECEIVED' };

  it('is received -> adjudicated, or -> validated for a rejection, else unknown', () => {
    expect(claimLatency({ ...base, status: 'ADJUDICATED', validated_utc: 1200, adjudicated_utc: 1820 })).toBe(820);
    expect(claimLatency({ ...base, status: 'REJECTED', validated_utc: 1026 })).toBe(26);
    expect(claimLatency({ ...base, status: 'VALIDATED', validated_utc: 1200 })).toBeNull();
    expect(claimLatency(base)).toBeNull();
  });
});
