import { TestBed } from '@angular/core/testing';
import { Router } from '@angular/router';

import { reference } from '../testing/fixtures';
import { answer, answerError, http, settle, testProviders, text } from '../testing/setup';
import { Submit } from './submit';

describe('Submit page (section 9.6)', () => {
  beforeEach(() => TestBed.configureTestingModule({ imports: [Submit], providers: testProviders() }));
  afterEach(() => http().verify());

  async function render() {
    const f = TestBed.createComponent(Submit);
    await settle(f);
    const ref = reference();
    answer('/api/reference/patients', ref.patients);
    answer('/api/reference/providers', ref.providers);
    answer('/api/reference/fees', ref.fees);
    answer('/api/reference/plans', ref.plans);
    await settle(f);
    return f;
  }

  it('sends the form as a section 4.2 claim and opens its detail page', async () => {
    const nav = spyOn(TestBed.inject(Router), 'navigate').and.resolveTo(true);
    const f = await render();
    const c = f.componentInstance;
    c.form.setValue({
      claim_id: '', patient_id: 'P-1001', provider_npi: '1234567893', payer_code: 'payer-a',
      service_date: '2026-11-01', cpt_code: '99213', icd10_code: 'J06.9', units: 1, billed: '$150.00',
    });
    c.submit();
    const req = http().expectOne('/api/claims');
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual({
      patient_id: 'P-1001', provider_npi: '1234567893', payer_code: 'PAYER-A', service_date: '20261101',
      cpt_code: '99213', icd10_code: 'J06.9', units: 1, billed_amount_cents: 15000,
    });
    req.flush({ claim_id: 'CLM-000777', correlation_id: 'x' });
    expect(nav).toHaveBeenCalledWith(['/claims', 'CLM-000777']);
  });

  it('keeps a claim ID that was typed in', async () => {
    spyOn(TestBed.inject(Router), 'navigate').and.resolveTo(true);
    const f = await render();
    f.componentInstance.generateValid();
    f.componentInstance.form.controls.claim_id.setValue('CLM-000123');
    f.componentInstance.submit();
    const req = http().expectOne('/api/claims');
    expect(req.request.body.claim_id).toBe('CLM-000123');
    req.flush({ claim_id: 'CLM-000123', correlation_id: 'x' });
  });

  it('does not send an incomplete form or a bad amount', async () => {
    const f = await render();
    f.componentInstance.submit();
    f.componentInstance.generateValid();
    f.componentInstance.form.controls.billed.setValue('12.345');
    f.componentInstance.submit();
    await settle(f);
    http().expectNone('/api/claims');
    expect(text(f, 'field-billed-error')).toBe('Enter an amount like 150.00');
  });

  it('fills the form with a generated valid or invalid claim', async () => {
    const f = await render();
    const c = f.componentInstance;
    c.generateValid();
    expect(c.form.valid).toBeTrue();
    expect(c.generated()).toContain('valid claim');
    c.invalidKind.set('V005');
    c.generateInvalid();
    expect(c.form.controls.cpt_code.value).toBe('99999');
    expect(c.generated()).toContain('V005');
  });

  it('picking a known patient fills in the payer', async () => {
    const f = await render();
    const c = f.componentInstance;
    c.form.controls.patient_id.setValue('P-1005');
    c.patientChosen();
    expect(c.form.controls.payer_code.value).toBe('SELF');
  });

  it('shows why the API refused the claim', async () => {
    const f = await render();
    f.componentInstance.generateValid();
    f.componentInstance.submit();
    answerError('/api/claims', 503, 'queue .\\private$\\harbor.claims.intake does not exist');
    await settle(f);
    expect(text(f, 'submit-error')).toContain('harbor.claims.intake does not exist');
    expect(f.componentInstance.sending()).toBeFalse();
  });
});
