// Test data shaped like the API's answers (DESIGN.md sections 8.1 and 10).
import { Claim, ClaimDetail, QueueStatus, ReferenceData, ServiceStatus } from '../core/models';

export function service(over: Partial<ServiceStatus> = {}): ServiceStatus {
  return {
    key: 'intake',
    name: 'Intake',
    scm_name: 'HarborClaimIntake',
    display_name: 'Harbor Claim Intake',
    installed: true,
    scm_state: 'RUNNING',
    pid: 100,
    heartbeat_state: 'RUNNING',
    started_utc: 0,
    last_heartbeat_utc: 0,
    heartbeat_age_sec: 2,
    uptime_sec: 60,
    messages_processed: 1204,
    messages_failed: 3,
    last_message_utc: 0,
    stale: false,
    ...over,
  };
}

export function queue(over: Partial<QueueStatus> = {}): QueueStatus {
  return { key: 'intake', path: '.\\private$\\harbor.claims.intake', exists: true, count: 0, oldest_age_sec: null, ...over };
}

export function claim(over: Partial<Claim> = {}): Claim {
  return {
    claim_id: 'CLM-000123',
    correlation_id: '3f2a0000-0000-4000-8000-000000000001',
    patient_id: 'P-1001',
    provider_npi: '1234567893',
    payer_code: 'PAYER-A',
    plan_code: 'PA-PPO',
    service_date: '20261101',
    cpt_code: '99213',
    icd10_code: 'J06.9',
    units: 1,
    billed_amount_cents: 15000,
    status: 'ADJUDICATED',
    reject_code: null,
    reject_reason: null,
    received_utc: 1_794_000_000_000,
    validated_utc: 1_794_000_000_214,
    adjudicated_utc: 1_794_000_000_604,
    updated_utc: 1_794_000_000_604,
    paid_cents: 3600,
    ...over,
  };
}

/** Section 10.1: CLM-000123 adjudicated, paid $36.00, patient owes $84.00. */
export function happyDetail(): ClaimDetail {
  const base = { claim_id: 'CLM-000123', correlation_id: '3f2a0000-0000-4000-8000-000000000001', detail: null };
  return {
    claim: claim(),
    adjudication: {
      claim_id: 'CLM-000123',
      allowed_cents: 12000,
      copay_cents: 2500,
      deductible_cents: 5000,
      coinsurance_cents: 900,
      paid_cents: 3600,
      patient_resp_cents: 8400,
      adjudicated_utc: 1_794_000_000_604,
    },
    events: [
      { ...base, id: 1, service: 'Intake', event_type: 'RECEIVED', event_utc: 1_794_000_000_000 },
      { ...base, id: 2, service: 'Intake', event_type: 'FORWARDED', event_utc: 1_794_000_000_004 },
      { ...base, id: 3, service: 'Validator', event_type: 'VALIDATED', event_utc: 1_794_000_000_214 },
      { ...base, id: 4, service: 'Adjudicator', event_type: 'ADJUDICATED', event_utc: 1_794_000_000_604 },
      { ...base, id: 5, service: 'Adjudicator', event_type: 'RESULT_PUBLISHED', event_utc: 1_794_000_000_605 },
    ],
  };
}

/** A slice of seed.sql. */
export function reference(): ReferenceData {
  return {
    patients: [
      {
        patient_id: 'P-1001', name: 'Avery', dob: '19850314', payer_code: 'PAYER-A', plan_code: 'PA-PPO',
        coverage_start: '20260101', coverage_end: '20271231', deductible_remaining_cents: 5000,
      },
      {
        patient_id: 'P-1005', name: 'Casey', dob: '20010222', payer_code: 'SELF', plan_code: 'SELF',
        coverage_start: '20250101', coverage_end: '20271231', deductible_remaining_cents: 0,
      },
      {
        patient_id: 'P-1006', name: 'Quinn', dob: '19681130', payer_code: 'PAYER-A', plan_code: 'PA-PPO',
        coverage_start: '20240101', coverage_end: '20251231', deductible_remaining_cents: 50000,
      },
    ],
    providers: [
      { npi: '1234567893', name: 'Lakeside', active: 1 },
      { npi: '1003000126', name: 'Old Mill (closed)', active: 0 },
    ],
    fees: [
      { payer_code: 'PAYER-A', cpt_code: '99213', allowed_amount_cents: 12000 },
      { payer_code: 'PAYER-A', cpt_code: '36415', allowed_amount_cents: 1200 },
    ],
    plans: [
      { plan_code: 'PA-PPO', payer_code: 'PAYER-A', coinsurance_bps: 2000, copay_cents: 2500 },
      { plan_code: 'SELF', payer_code: 'SELF', coinsurance_bps: 10000, copay_cents: 0 },
    ],
  };
}

/** A repeatable "random" number generator that cycles through the given values. */
export function seq(...values: number[]): () => number {
  let i = 0;
  return () => values[i++ % values.length];
}
