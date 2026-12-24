import { reference, seq } from '../testing/fixtures';
import { INVALID_KINDS, InvalidKind, invalidClaim, validClaim } from './claim-generator';
import { utcYmd } from './format';

const NOW = new Date(Date.UTC(2026, 10, 12, 12, 0));
const RNGS = [seq(0), seq(0.99), seq(0.5, 0.1, 0.9, 0.3), seq(0.25, 0.75)];

describe('validClaim', () => {
  RNGS.forEach((rng, i) => {
    it(`passes rules V002-V007 against the reference data (rng ${i})`, () => {
      const ref = reference();
      const c = validClaim(ref, rng, NOW);
      const patient = ref.patients.find((p) => p.patient_id === c.patient_id);
      expect(patient).withContext('V002 known patient').toBeDefined();
      expect(c.payer_code).withContext('V003 payer').toBe(patient!.payer_code);
      expect(patient!.coverage_start <= c.service_date && c.service_date <= patient!.coverage_end)
        .withContext('V003 coverage')
        .toBeTrue();
      expect(ref.providers.find((p) => p.npi === c.provider_npi)?.active).withContext('V004').toBe(1);
      if (c.payer_code !== 'SELF') {
        expect(ref.fees.some((f) => f.payer_code === c.payer_code && f.cpt_code === c.cpt_code))
          .withContext('V005 fee row')
          .toBeTrue();
      }
      expect(c.billed_amount_cents).withContext('V006').toBeGreaterThan(0);
      expect(c.service_date <= utcYmd(NOW)).withContext('V007 not in the future').toBeTrue();
      expect(c.claim_id).withContext('the API generates the ID').toBeUndefined();
      expect(c.units).toBeGreaterThanOrEqual(1);
    });
  });

  it('bills at least the allowed amount', () => {
    const c = validClaim(reference(), seq(0), NOW);
    expect(c.cpt_code).toBe('99213');
    expect(c.billed_amount_cents).toBeGreaterThanOrEqual(12000 * c.units);
  });

  it('explains when the reference data cannot make a valid claim', () => {
    const ref = { ...reference(), providers: [] };
    expect(() => validClaim(ref, seq(0), NOW)).toThrowError(/no covered patient/);
  });
});

describe('invalidClaim', () => {
  const ref = reference();
  const today = utcYmd(NOW);
  const make = (k: InvalidKind) => invalidClaim(ref, k, seq(0), NOW).claim;

  it('V001: claim ID in the wrong format', () => {
    expect(make('V001').claim_id).not.toMatch(/^CLM-\d{6}$/);
  });

  it('V002: unknown patient', () => {
    expect(ref.patients.map((p) => p.patient_id)).not.toContain(make('V002').patient_id);
  });

  it('V003: patient not covered today', () => {
    const c = make('V003');
    expect(c.patient_id).toBe('P-1006'); // coverage ended 2025-12-31
    expect(c.payer_code).toBe('PAYER-A');
    expect(c.service_date).toBe(today);
  });

  it('V004: inactive provider', () => {
    expect(make('V004').provider_npi).toBe('1003000126');
  });

  it('V005: CPT not in the fee schedule, never for SELF (which skips V005)', () => {
    for (const rng of RNGS) {
      const c = invalidClaim(ref, 'V005', rng, NOW).claim;
      expect(c.cpt_code).toBe('99999');
      expect(c.payer_code).not.toBe('SELF');
    }
  });

  it('V006: zero amount', () => {
    expect(make('V006').billed_amount_cents).toBe(0);
  });

  it('V007: future date, with the patient still covered then (V003 runs first)', () => {
    const c = make('V007');
    expect(c.service_date > today).toBeTrue();
    const p = ref.patients.find((x) => x.patient_id === c.patient_id)!;
    expect(p.coverage_start <= c.service_date && c.service_date <= p.coverage_end).toBeTrue();
  });

  it('picks a random rule when none is given, and says which', () => {
    const kinds = new Set(RNGS.map((rng) => invalidClaim(ref, undefined, rng, NOW).kind));
    for (const k of kinds) expect(Object.keys(INVALID_KINDS)).toContain(k);
    expect(kinds.size).toBeGreaterThan(1);
  });
});
