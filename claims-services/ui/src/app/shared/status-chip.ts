import { ChangeDetectionStrategy, Component, input } from '@angular/core';

/** Status chip. Claims (section 9.2): RECEIVED grey, VALIDATED blue, ADJUDICATED green,
 *  REJECTED orange, ERROR red. Files and their claims (step 13): PROCESSING grey, ACCEPTED
 *  and SENT green, PARTIAL amber, REJECTED orange. */
@Component({
  selector: 'hc-status-chip',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `<span class="chip" [class]="'chip status-' + status().toLowerCase()" [attr.data-status]="status()">{{
    status()
  }}</span>`,
  styles: `
    .chip {
      display: inline-block;
      padding: 2px 10px;
      border-radius: 12px;
      font-size: 12px;
      font-weight: 600;
      letter-spacing: 0.03em;
      color: #fff;
      background: #757575;
    }
    .status-validated { background: #1e6fd9; }
    .status-adjudicated,
    .status-accepted,
    .status-sent { background: #2e7d32; }
    .status-partial { background: #b26a00; }
    .status-rejected { background: #e65100; }
    .status-error { background: #c62828; }
  `,
})
export class StatusChip {
  readonly status = input.required<string>();
}
