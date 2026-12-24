import { ClaimEvent, QueueStatus, ServiceStatus } from './models';

/** Queue depth above this is highlighted on the dashboard (section 9.1). */
export const BUSY_QUEUE_DEPTH = 10;

export type QueueLevel = 'missing' | 'empty' | 'ok' | 'growing' | 'busy';

/**
 * How a queue looks on the pipeline diagram. `busy` (over the threshold) beats `growing`
 * (deeper than at the last poll): either one means a stage downstream is not keeping up,
 * which is how a stopped service shows itself (section 10.4).
 */
export function queueLevel(
  current: QueueStatus,
  previousCount: number | null | undefined,
  threshold = BUSY_QUEUE_DEPTH,
): QueueLevel {
  if (!current.exists || current.count === null) return 'missing';
  if (current.count > threshold) return 'busy';
  if (previousCount !== null && previousCount !== undefined && current.count > previousCount) {
    return 'growing';
  }
  return current.count === 0 ? 'empty' : 'ok';
}

export type ServiceHealth = 'running' | 'stale' | 'stopped' | 'not-installed' | 'other';

/** Green only when the SCM says RUNNING and the heartbeat is fresh. */
export function serviceHealth(s: ServiceStatus): ServiceHealth {
  if (!s.installed || s.scm_state === 'NOT_INSTALLED') return 'not-installed';
  if (s.scm_state === 'STOPPED') return 'stopped';
  if (s.scm_state !== 'RUNNING') return 'other';
  return s.stale ? 'stale' : 'running';
}

export interface TimelineStep {
  event: ClaimEvent;
  /** Milliseconds since the previous event; null for the first one. */
  sincePrevious: number | null;
  /** Milliseconds since the first event. */
  sinceStart: number;
}

/** claim_events in order, with the time each step took (section 9.3). */
export function timeline(events: readonly ClaimEvent[]): TimelineStep[] {
  const sorted = [...events].sort((a, b) => a.id - b.id);
  const start = sorted.length ? sorted[0].event_utc : 0;
  return sorted.map((event, i) => ({
    event,
    sincePrevious: i === 0 ? null : event.event_utc - sorted[i - 1].event_utc,
    sinceStart: event.event_utc - start,
  }));
}

/** End-to-end latency of a claim (received -> adjudicated, or -> validated when rejected). */
export function claimLatency(c: {
  received_utc: number;
  validated_utc: number | null;
  adjudicated_utc: number | null;
  status: string;
}): number | null {
  if (c.adjudicated_utc !== null) return c.adjudicated_utc - c.received_utc;
  if (c.status === 'REJECTED' && c.validated_utc !== null) return c.validated_utc - c.received_utc;
  return null;
}
