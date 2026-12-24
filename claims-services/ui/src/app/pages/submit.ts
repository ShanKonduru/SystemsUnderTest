import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { MatSelectModule } from '@angular/material/select';
import { Router } from '@angular/router';
import { catchError, of } from 'rxjs';

import { ApiService } from '../core/api.service';
import { INVALID_KINDS, InvalidKind, invalidClaim, validClaim } from '../core/claim-generator';
import { money, parseMoney, toYmd, ymd } from '../core/format';
import { ReferenceData, SubmitClaimRequest } from '../core/models';
import { describeError } from '../core/polling';

/** Section 9.6 (demo only): build a claim, send it with POST /api/claims, then watch it flow
 *  on its detail page. Only the message format is checked here; a claim the business rules
 *  reject is sent on purpose, so the demo can show rejections. */
@Component({
  selector: 'hc-submit',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [MatButtonModule, MatFormFieldModule, MatInputModule, MatSelectModule, ReactiveFormsModule],
  templateUrl: './submit.html',
  styleUrl: './submit.scss',
})
export class Submit {
  private readonly api = inject(ApiService);
  private readonly router = inject(Router);
  private readonly fb = inject(FormBuilder).nonNullable;

  readonly invalidKinds = Object.entries(INVALID_KINDS) as [InvalidKind, string][];
  readonly invalidKind = signal<InvalidKind | ''>('');
  readonly generated = signal<string | null>(null);
  readonly sending = signal(false);
  readonly sendError = signal<string | null>(null);

  readonly reference = toSignal(
    this.api.reference().pipe(catchError((e: unknown) => of({ error: describeError(e) }))),
  );
  readonly ref = computed(() => {
    const r = this.reference();
    return r && !('error' in r) ? (r as ReferenceData) : null;
  });
  readonly refError = computed(() => {
    const r = this.reference();
    return r && 'error' in r ? r.error : null;
  });
  readonly payers = computed(() => [...new Set((this.ref()?.plans ?? []).map((p) => p.payer_code))]);
  readonly cpts = computed(() => [...new Set((this.ref()?.fees ?? []).map((f) => f.cpt_code))].sort());

  readonly form = this.fb.group({
    claim_id: ['', [Validators.maxLength(16), Validators.pattern(/^[\x20-\x7E]*$/)]],
    patient_id: ['', [Validators.required, Validators.maxLength(16)]],
    provider_npi: ['', [Validators.required, Validators.maxLength(10)]],
    payer_code: ['', [Validators.required, Validators.maxLength(8)]],
    service_date: ['', Validators.required], // YYYY-MM-DD from the date input
    cpt_code: ['', [Validators.required, Validators.maxLength(5)]],
    icd10_code: ['J06.9', [Validators.required, Validators.maxLength(8)]],
    units: [1, [Validators.required, Validators.min(0), Validators.max(65535)]],
    billed: ['', Validators.required], // dollars
  });

  /** Picking a known patient fills in their payer. */
  patientChosen(): void {
    const p = this.ref()?.patients.find((x) => x.patient_id === this.form.controls.patient_id.value);
    if (p) this.form.controls.payer_code.setValue(p.payer_code);
  }

  generateValid(): void {
    const ref = this.ref();
    if (!ref) return;
    this.fill(validClaim(ref));
    this.generated.set('A valid claim (it should be adjudicated)');
  }

  generateInvalid(): void {
    const ref = this.ref();
    if (!ref) return;
    const { kind, claim } = invalidClaim(ref, this.invalidKind() || undefined);
    this.fill(claim);
    this.generated.set(`An invalid claim: ${kind} – ${INVALID_KINDS[kind]}`);
  }

  private fill(c: SubmitClaimRequest): void {
    this.form.setValue({
      claim_id: c.claim_id ?? '',
      patient_id: c.patient_id,
      provider_npi: c.provider_npi,
      payer_code: c.payer_code,
      service_date: ymd(c.service_date),
      cpt_code: c.cpt_code,
      icd10_code: c.icd10_code,
      units: c.units,
      billed: (c.billed_amount_cents / 100).toFixed(2),
    });
    this.sendError.set(null);
  }

  readonly billedError = signal<string | null>(null);

  request(): SubmitClaimRequest | null {
    const v = this.form.getRawValue();
    const cents = parseMoney(v.billed);
    this.billedError.set(cents === null ? 'Enter an amount like 150.00' : null);
    if (this.form.invalid || cents === null) return null;
    const req: SubmitClaimRequest = {
      patient_id: v.patient_id.trim(),
      provider_npi: v.provider_npi.trim(),
      payer_code: v.payer_code.trim().toUpperCase(),
      service_date: toYmd(v.service_date),
      cpt_code: v.cpt_code.trim(),
      icd10_code: v.icd10_code.trim(),
      units: v.units,
      billed_amount_cents: cents,
    };
    if (v.claim_id.trim()) req.claim_id = v.claim_id.trim();
    return req;
  }

  submit(): void {
    this.form.markAllAsTouched();
    const req = this.request();
    if (!req) return;
    this.sending.set(true);
    this.sendError.set(null);
    this.api.submitClaim(req).subscribe({
      next: (r) => {
        this.sending.set(false);
        void this.router.navigate(['/claims', r.claim_id]);
      },
      error: (e: unknown) => {
        this.sending.set(false);
        this.sendError.set(describeError(e));
      },
    });
  }

  readonly money = money;
}
