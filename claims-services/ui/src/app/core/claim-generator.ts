import { ReferenceData, SubmitClaimRequest } from './models';
import { utcYmd } from './format';

/** A random number in [0, 1). Injected so the tests are repeatable. */
export type Rng = () => number;

/** The validation rules a generated invalid claim can break (section 6.2). V008 needs a
 *  claim that was adjudicated first, so it is not generated. */
export const INVALID_KINDS = {
  V001: 'Claim ID not in the CLM-###### format',
  V002: 'Unknown patient',
  V003: 'Patient not covered on the service date',
  V004: 'Inactive provider',
  V005: 'CPT not in the payer fee schedule',
  V006: 'Billed amount is zero',
  V007: 'Service date in the future',
} as const;
export type InvalidKind = keyof typeof INVALID_KINDS;

const ICD10 = ['J06.9', 'E11.9', 'I10', 'M54.5', 'Z00.00', 'R51.9'];
const DAY_MS = 86_400_000;

function pick<T>(items: readonly T[], rng: Rng): T {
  if (!items.length) throw new Error('nothing to pick from');
  return items[Math.floor(rng() * items.length)];
}

function covered(p: { coverage_start: string; coverage_end: string }, date: string): boolean {
  return p.coverage_start <= date && date <= p.coverage_end;
}

/**
 * A claim that passes every rule V001-V007 against the reference data (V008 is unlikely: the
 * service date is a random day in the last 60 days). The claim ID is left out, so the API
 * generates an unused one.
 */
export function validClaim(ref: ReferenceData, rng: Rng = Math.random, now = new Date()): SubmitClaimRequest {
  const providers = ref.providers.filter((p) => p.active === 1 && /^\d{10}$/.test(p.npi));
  // A patient covered on some day of the last 60, whose payer has a fee row (or SELF).
  const days = Array.from({ length: 60 }, (_, i) => utcYmd(new Date(now.getTime() - i * DAY_MS)));
  const candidates = ref.patients.flatMap((patient) => {
    const fees = ref.fees.filter((f) => f.payer_code === patient.payer_code);
    const cpts = patient.payer_code === 'SELF' ? [...new Set(ref.fees.map((f) => f.cpt_code))] : fees.map((f) => f.cpt_code);
    const dates = days.filter((d) => covered(patient, d));
    return cpts.length && dates.length ? [{ patient, cpts, dates, fees }] : [];
  });
  if (!providers.length || !candidates.length) {
    throw new Error('The reference data has no covered patient with an active provider');
  }
  const c = pick(candidates, rng);
  const cpt = pick(c.cpts, rng);
  const units = 1 + Math.floor(rng() * 3);
  const allowed = c.fees.find((f) => f.cpt_code === cpt)?.allowed_amount_cents ?? 10_000;
  // Billed a little above the allowed amount, like a real charge master.
  const billed = Math.round((allowed * units * (1 + 0.1 + rng() * 0.4)) / 100) * 100;
  return {
    patient_id: c.patient.patient_id,
    provider_npi: pick(providers, rng).npi,
    payer_code: c.patient.payer_code,
    service_date: pick(c.dates, rng),
    cpt_code: cpt,
    icd10_code: pick(ICD10, rng),
    units,
    billed_amount_cents: billed,
  };
}

/** A claim that a given rule (or a random one) rejects; everything else about it is valid. */
export function invalidClaim(
  ref: ReferenceData,
  kind?: InvalidKind,
  rng: Rng = Math.random,
  now = new Date(),
): { kind: InvalidKind; claim: SubmitClaimRequest } {
  const rule = kind ?? pick(Object.keys(INVALID_KINDS) as InvalidKind[], rng);
  const claim = validClaim(ref, rng, now);
  switch (rule) {
    case 'V001':
      claim.claim_id = `BAD-${Math.floor(rng() * 1000)}`;
      break;
    case 'V002': {
      const known = new Set(ref.patients.map((p) => p.patient_id));
      let id = 'P-9999';
      for (let n = 9999; known.has(id); n--) id = `P-${n}`;
      claim.patient_id = id;
      break;
    }
    case 'V003': {
      const today = utcYmd(now);
      const uncovered = ref.patients.find((p) => !covered(p, today));
      if (uncovered) {
        claim.patient_id = uncovered.patient_id;
        claim.payer_code = uncovered.payer_code;
        claim.service_date = today;
      } else {
        // Nobody is uncovered today: claim the patient's payer is a different one.
        claim.payer_code = claim.payer_code === 'PAYER-A' ? 'PAYER-B' : 'PAYER-A';
      }
      break;
    }
    case 'V004': {
      const inactive = ref.providers.find((p) => p.active !== 1);
      claim.provider_npi = inactive ? inactive.npi : '0000000000';
      break;
    }
    case 'V005':
      claim.cpt_code = '99999';
      if (claim.payer_code === 'SELF') {
        // SELF skips V005; use a covered patient of another payer.
        const other = ref.patients.find((p) => p.payer_code !== 'SELF' && covered(p, claim.service_date));
        if (other) {
          claim.patient_id = other.patient_id;
          claim.payer_code = other.payer_code;
        }
      }
      break;
    case 'V006':
      claim.billed_amount_cents = 0;
      break;
    case 'V007': {
      const future = utcYmd(new Date(now.getTime() + 7 * DAY_MS));
      claim.service_date = future;
      // V003 runs first: the patient must still be covered on that future day.
      const current = ref.patients.find((p) => p.patient_id === claim.patient_id);
      if (current && !covered(current, future)) {
        const other = ref.patients.find(
          (p) => p.payer_code === 'SELF' && covered(p, future),
        ) ?? ref.patients.find((p) => covered(p, future) && ref.fees.some(
          (f) => f.payer_code === p.payer_code && f.cpt_code === claim.cpt_code,
        ));
        if (other) {
          claim.patient_id = other.patient_id;
          claim.payer_code = other.payer_code;
        }
      }
      break;
    }
  }
  return { kind: rule, claim };
}
