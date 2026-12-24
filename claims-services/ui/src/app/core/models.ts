// Response shapes of the monitoring API, DESIGN.md section 8.1.
// Times are epoch milliseconds UTC (*_utc); ages and uptimes are seconds; money is cents.

export type ServiceKey = 'file_ingest' | 'intake' | 'validator' | 'adjudicator';
export type QueueKey = 'intake' | 'validate' | 'adjudicate' | 'result' | 'error';
export type ClaimStatus = 'RECEIVED' | 'VALIDATED' | 'REJECTED' | 'ADJUDICATED' | 'ERROR';

export const QUEUE_KEYS: readonly QueueKey[] = ['intake', 'validate', 'adjudicate', 'result', 'error'];
export const CLAIM_STATUSES: readonly ClaimStatus[] = [
  'RECEIVED',
  'VALIDATED',
  'REJECTED',
  'ADJUDICATED',
  'ERROR',
];
export const SERVICE_NAMES = ['Intake', 'Validator', 'Adjudicator'] as const;

/** ingest_files.status (section 5.2, step 13). */
export type FileStatus = 'PROCESSING' | 'ACCEPTED' | 'PARTIAL' | 'REJECTED';
export const FILE_STATUSES: readonly FileStatus[] = ['PROCESSING', 'ACCEPTED', 'PARTIAL', 'REJECTED'];

export interface Health {
  status: string;
  version: string;
  time_utc: number;
  database: string;
}

export interface ServiceStatus {
  key: ServiceKey;
  name: string;
  scm_name: string;
  display_name: string;
  installed: boolean;
  scm_state: string; // RUNNING, STOPPED, ..., NOT_INSTALLED
  pid: number | null;
  heartbeat_state: string | null;
  started_utc: number | null;
  last_heartbeat_utc: number | null;
  heartbeat_age_sec: number | null;
  uptime_sec: number | null;
  messages_processed: number;
  messages_failed: number;
  last_message_utc: number | null;
  stale: boolean;
}

export interface QueueStatus {
  key: QueueKey;
  path: string;
  exists: boolean;
  count: number | null;
  oldest_age_sec: number | null;
}

export interface QueueMessage {
  id: string;
  label: string;
  correlation_id: string;
  app_specific: number;
  size: number;
  arrived_utc: number | null;
  type_name: string | null;
  header: Record<string, unknown> | null;
  body: Record<string, unknown> | null;
  decode_error: string | null;
  hex: string;
}

export interface QueueMessages {
  key: QueueKey;
  path: string;
  count: number;
  messages: QueueMessage[];
}

export interface Claim {
  claim_id: string;
  correlation_id: string;
  patient_id: string;
  provider_npi: string;
  payer_code: string;
  plan_code: string | null;
  service_date: string; // YYYYMMDD
  cpt_code: string;
  icd10_code: string;
  units: number;
  billed_amount_cents: number;
  status: ClaimStatus;
  reject_code: string | null;
  reject_reason: string | null;
  received_utc: number;
  validated_utc: number | null;
  adjudicated_utc: number | null;
  updated_utc: number;
  // Not a claims column, but the list shows it when the API joins it in.
  paid_cents?: number | null;
}

export interface Adjudication {
  claim_id: string;
  allowed_cents: number;
  copay_cents: number;
  deductible_cents: number;
  coinsurance_cents: number;
  paid_cents: number;
  patient_resp_cents: number;
  adjudicated_utc: number;
}

export interface ClaimEvent {
  id: number;
  claim_id: string;
  correlation_id: string;
  service: string;
  event_type: string;
  detail: string | null;
  event_utc: number;
}

export interface Page<T> {
  items: T[];
  page: number;
  size: number;
  total: number;
}

export interface ClaimDetail {
  claim: Claim;
  adjudication: Adjudication | null;
  events: ClaimEvent[];
  /** The 837 file the claim came in (step 13); null when it was sent straight to harbor.claims.intake. */
  file?: SourceFile | null;
}

export interface SourceFile {
  file_id: number;
  original_name: string;
  seq: number;
}

/** An ingest_files row (section 5.2). */
export interface IngestFile {
  file_id: number;
  original_name: string;
  stored_name: string;
  sha256: string;
  size_bytes: number;
  interchange_control: string | null;
  status: FileStatus;
  error_code: string | null; // F001-F010
  detail: string | null;
  claims_total: number;
  claims_sent: number;
  claims_rejected: number;
  received_utc: number;
  completed_utc: number | null;
}

/** An ingest_claims row plus where the claim is in the pipeline now (null until Intake stores it). */
export interface IngestClaim {
  file_id: number;
  seq: number;
  claim_id: string; // CLM01 as in the file, may be blank
  correlation_id: string | null;
  outcome: 'SENT' | 'REJECTED';
  error_code: string | null; // C001-C009
  detail: string | null;
  segment_no: number | null;
  pipeline_claim_id: string | null;
  claim_status: ClaimStatus | null;
  reject_code: string | null;
}

export interface FileDetail {
  file: IngestFile;
  claims: IngestClaim[];
  /** The .ack.json the service wrote, as on disk; null while PROCESSING or unreadable. */
  ack: Record<string, unknown> | null;
  ack_path: string | null;
}

export interface FileFilter {
  status?: string;
  q?: string;
  page?: number;
  size?: number;
}

export interface UploadFileResponse {
  name: string;
  size_bytes: number;
  sha256: string;
  inbox_path: string;
}

export interface FileCounts {
  received: number;
  processing: number;
  accepted: number;
  partial: number;
  rejected: number;
}

export interface ErrorEntry {
  id: number;
  service: string;
  queue: string;
  msmq_message_id: string | null;
  error_code: string;
  detail: string | null;
  created_utc: number;
  raw_size: number;
  raw_hex: string;
}

export interface Window {
  completed: number;
  per_minute: number;
}

export interface Stats {
  generated_utc: number;
  by_status: { all: Partial<Record<ClaimStatus, number>>; today: Partial<Record<ClaimStatus, number>> };
  throughput: { last_5_min: Window; last_15_min: Window; last_60_min: Window };
  latency: { count: number; avg_ms: number | null; p95_ms: number | null };
  rejections: { finished: number; rejected: number; rate: number; by_code: Record<string, number> };
  /** 837 files by status (step 13); received = all of them. */
  files?: { all: FileCounts; today: FileCounts };
}

export interface ClaimFilter {
  status?: string;
  payer?: string;
  from?: string; // YYYY-MM-DD
  to?: string;
  q?: string;
  page?: number;
  size?: number;
}

export interface Patient {
  patient_id: string;
  name: string;
  dob: string;
  payer_code: string;
  plan_code: string;
  coverage_start: string;
  coverage_end: string;
  deductible_remaining_cents: number;
}

export interface Provider {
  npi: string;
  name: string;
  active: number;
}

export interface Fee {
  payer_code: string;
  cpt_code: string;
  allowed_amount_cents: number;
}

export interface Plan {
  plan_code: string;
  payer_code: string;
  coinsurance_bps: number;
  copay_cents: number;
}

export interface ReferenceData {
  patients: Patient[];
  providers: Provider[];
  fees: Fee[];
  plans: Plan[];
}

export interface SubmitClaimRequest {
  claim_id?: string;
  patient_id: string;
  provider_npi: string;
  payer_code: string;
  service_date: string; // YYYYMMDD
  cpt_code: string;
  icd10_code: string;
  units: number;
  billed_amount_cents: number;
  correlation_id?: string;
}

export interface SubmitClaimResponse {
  claim_id: string;
  correlation_id: string;
}
