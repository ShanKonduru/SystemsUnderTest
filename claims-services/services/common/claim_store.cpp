#include "claim_store.h"

namespace hc {

namespace {

constexpr const char* kClaimColumns =
    "claim_id, correlation_id, patient_id, provider_npi, payer_code, plan_code, service_date, cpt_code, "
    "icd10_code, units, billed_amount_cents, status, reject_code, reject_reason, received_utc, "
    "validated_utc, adjudicated_utc, updated_utc";

ClaimRecord ReadClaim(const Statement& s) {
    ClaimRecord c;
    c.claim_id = s.Text(0);
    c.correlation_id = s.Text(1);
    c.patient_id = s.Text(2);
    c.provider_npi = s.Text(3);
    c.payer_code = s.Text(4);
    c.plan_code = s.OptText(5);
    c.service_date = s.Text(6);
    c.cpt_code = s.Text(7);
    c.icd10_code = s.Text(8);
    c.units = static_cast<int>(s.Int64(9));
    c.billed_amount_cents = s.Int64(10);
    c.status = s.Text(11);
    c.reject_code = s.OptText(12);
    c.reject_reason = s.OptText(13);
    c.received_utc = s.Int64(14);
    c.validated_utc = s.OptInt64(15);
    c.adjudicated_utc = s.OptInt64(16);
    c.updated_utc = s.Int64(17);
    return c;
}

}  // namespace

void SqliteClaimStore::Begin() { db_.ExecScript("BEGIN IMMEDIATE"); }
void SqliteClaimStore::Commit() { db_.ExecScript("COMMIT"); }
void SqliteClaimStore::Rollback() {
    if (db_.InTransaction()) db_.ExecScript("ROLLBACK");
}

void SqliteClaimStore::ExpectOneRow(const char* what, const std::string& key) {
    if (db_.Changes() != 1) {
        throw StoreError(std::string(what) + ": no row for '" + key + "'");
    }
}

// --- claims ---------------------------------------------------------------------

std::optional<ClaimRecord> SqliteClaimStore::GetClaim(const std::string& claim_id) {
    auto s = db_.Prepare(std::string("SELECT ") + kClaimColumns + " FROM claims WHERE claim_id = ?");
    s.BindAll(claim_id);
    if (!s.Step()) return std::nullopt;
    return ReadClaim(s);
}

void SqliteClaimStore::InsertClaim(const ClaimRecord& c) {
    auto s = db_.Prepare(std::string("INSERT INTO claims (") + kClaimColumns +
                         ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)");
    s.BindAll(c.claim_id, c.correlation_id, c.patient_id, c.provider_npi, c.payer_code, c.plan_code,
              c.service_date, c.cpt_code, c.icd10_code, c.units, c.billed_amount_cents, c.status,
              c.reject_code, c.reject_reason, c.received_utc, c.validated_utc, c.adjudicated_utc,
              c.updated_utc);
    s.Exec();
}

void SqliteClaimStore::MarkValidated(const std::string& claim_id, const std::string& plan_code, std::int64_t now) {
    auto s = db_.Prepare(
        "UPDATE claims SET status = 'VALIDATED', plan_code = ?, reject_code = NULL, reject_reason = NULL, "
        "validated_utc = ?, updated_utc = ? WHERE claim_id = ?");
    s.BindAll(plan_code, now, now, claim_id);
    s.Exec();
    ExpectOneRow("MarkValidated", claim_id);
}

void SqliteClaimStore::MarkRejected(const std::string& claim_id, const std::string& reject_code,
                                    const std::string& reject_reason, std::int64_t now) {
    auto s = db_.Prepare(
        "UPDATE claims SET status = 'REJECTED', reject_code = ?, reject_reason = ?, validated_utc = ?, "
        "updated_utc = ? WHERE claim_id = ?");
    s.BindAll(reject_code, reject_reason, now, now, claim_id);
    s.Exec();
    ExpectOneRow("MarkRejected", claim_id);
}

void SqliteClaimStore::MarkAdjudicated(const std::string& claim_id, std::int64_t now) {
    auto s = db_.Prepare(
        "UPDATE claims SET status = 'ADJUDICATED', adjudicated_utc = ?, updated_utc = ? WHERE claim_id = ?");
    s.BindAll(now, now, claim_id);
    s.Exec();
    ExpectOneRow("MarkAdjudicated", claim_id);
}

void SqliteClaimStore::MarkError(const std::string& claim_id, std::int64_t now) {
    auto s = db_.Prepare("UPDATE claims SET status = 'ERROR', updated_utc = ? WHERE claim_id = ?");
    s.BindAll(now, claim_id);
    s.Exec();
    ExpectOneRow("MarkError", claim_id);
}

bool SqliteClaimStore::HasAdjudicatedDuplicate(const ClaimRecord& c) {
    auto s = db_.Prepare(
        "SELECT 1 FROM claims WHERE patient_id = ? AND provider_npi = ? AND cpt_code = ? AND service_date = ? "
        "AND status = 'ADJUDICATED' AND claim_id <> ? LIMIT 1");
    s.BindAll(c.patient_id, c.provider_npi, c.cpt_code, c.service_date, c.claim_id);
    return s.Step();
}

bool SqliteClaimStore::HasAdjudicatedDuplicateAnyProvider(const ClaimRecord& c) {
    auto s = db_.Prepare(
        "SELECT 1 FROM claims WHERE patient_id = ? AND cpt_code = ? AND service_date = ? "
        "AND status = 'ADJUDICATED' AND claim_id <> ? LIMIT 1");
    s.BindAll(c.patient_id, c.cpt_code, c.service_date, c.claim_id);
    return s.Step();
}

// --- claim_events -----------------------------------------------------------------

void SqliteClaimStore::AddEvent(const std::string& claim_id, const std::string& correlation_id,
                                const std::string& service, const std::string& event_type,
                                const std::string& detail, std::int64_t now) {
    auto s = db_.Prepare(
        "INSERT INTO claim_events (claim_id, correlation_id, service, event_type, detail, event_utc) "
        "VALUES (?, ?, ?, ?, ?, ?)");
    s.BindAll(claim_id, correlation_id, service, event_type,
              detail.empty() ? std::optional<std::string>() : std::optional<std::string>(detail), now);
    s.Exec();
}

// --- reference data ---------------------------------------------------------------

std::optional<Patient> SqliteClaimStore::GetPatient(const std::string& patient_id) {
    auto s = db_.Prepare(
        "SELECT patient_id, name, dob, payer_code, plan_code, coverage_start, coverage_end, "
        "deductible_remaining_cents FROM patients WHERE patient_id = ?");
    s.BindAll(patient_id);
    if (!s.Step()) return std::nullopt;
    return Patient{s.Text(0), s.Text(1), s.Text(2), s.Text(3), s.Text(4), s.Text(5), s.Text(6), s.Int64(7)};
}

std::optional<Provider> SqliteClaimStore::GetProvider(const std::string& npi) {
    auto s = db_.Prepare("SELECT npi, name, active FROM providers WHERE npi = ?");
    s.BindAll(npi);
    if (!s.Step()) return std::nullopt;
    return Provider{s.Text(0), s.Text(1), s.Int64(2) != 0};
}

std::optional<PayerPlan> SqliteClaimStore::GetPlan(const std::string& plan_code) {
    auto s = db_.Prepare(
        "SELECT plan_code, payer_code, coinsurance_bps, copay_cents FROM payer_plans WHERE plan_code = ?");
    s.BindAll(plan_code);
    if (!s.Step()) return std::nullopt;
    return PayerPlan{s.Text(0), s.Text(1), static_cast<int>(s.Int64(2)), s.Int64(3)};
}

std::optional<std::int64_t> SqliteClaimStore::GetFee(const std::string& payer_code, const std::string& cpt_code) {
    auto s = db_.Prepare("SELECT allowed_amount_cents FROM fee_schedule WHERE payer_code = ? AND cpt_code = ?");
    s.BindAll(payer_code, cpt_code);
    if (!s.Step()) return std::nullopt;
    return s.Int64(0);
}

// --- adjudication -----------------------------------------------------------------

std::optional<Adjudication> SqliteClaimStore::GetAdjudication(const std::string& claim_id) {
    auto s = db_.Prepare(
        "SELECT claim_id, allowed_cents, copay_cents, deductible_cents, coinsurance_cents, paid_cents, "
        "patient_resp_cents, adjudicated_utc FROM adjudications WHERE claim_id = ?");
    s.BindAll(claim_id);
    if (!s.Step()) return std::nullopt;
    return Adjudication{s.Text(0), s.Int64(1), s.Int64(2), s.Int64(3), s.Int64(4), s.Int64(5), s.Int64(6), s.Int64(7)};
}

void SqliteClaimStore::InsertAdjudication(const Adjudication& a) {
    auto s = db_.Prepare(
        "INSERT INTO adjudications (claim_id, allowed_cents, copay_cents, deductible_cents, coinsurance_cents, "
        "paid_cents, patient_resp_cents, adjudicated_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?)");
    s.BindAll(a.claim_id, a.allowed_cents, a.copay_cents, a.deductible_cents, a.coinsurance_cents, a.paid_cents,
              a.patient_resp_cents, a.adjudicated_utc);
    s.Exec();
}

void SqliteClaimStore::ApplyDeductible(const std::string& patient_id, std::int64_t cents) {
    if (cents < 0) throw StoreError("ApplyDeductible: negative amount");
    auto s = db_.Prepare(
        "UPDATE patients SET deductible_remaining_cents = deductible_remaining_cents - ? WHERE patient_id = ?");
    s.BindAll(cents, patient_id);
    s.Exec();  // the schema's CHECK (>= 0) rejects over-subtraction
    ExpectOneRow("ApplyDeductible", patient_id);
}

// --- operations -------------------------------------------------------------------

void SqliteClaimStore::LogError(const ErrorLogEntry& e, std::int64_t now) {
    auto s = db_.Prepare(
        "INSERT INTO error_log (service, queue, msmq_message_id, error_code, detail, raw_body, created_utc) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)");
    s.BindAll(e.service, e.queue,
              e.msmq_message_id.empty() ? std::optional<std::string>() : std::optional<std::string>(e.msmq_message_id),
              e.error_code, e.detail);
    s.Bind(6, std::span<const std::uint8_t>(e.raw_body));
    s.Bind(7, now);
    s.Exec();
}

int SqliteClaimStore::IncrementAttempts(const std::string& msmq_message_id, const std::string& service,
                                        const std::string& last_error, std::int64_t now) {
    auto s = db_.Prepare(
        "INSERT INTO message_attempts (msmq_message_id, service, attempts, last_error, updated_utc) "
        "VALUES (?, ?, 1, ?, ?) "
        "ON CONFLICT (msmq_message_id) DO UPDATE SET attempts = attempts + 1, last_error = excluded.last_error, "
        "updated_utc = excluded.updated_utc "
        "RETURNING attempts");
    s.BindAll(msmq_message_id, service, last_error, now);
    if (!s.Step()) throw StoreError("IncrementAttempts returned no row");
    const int attempts = static_cast<int>(s.Int64(0));
    s.Exec();  // finish the statement
    return attempts;
}

void SqliteClaimStore::ClearAttempts(const std::string& msmq_message_id) {
    auto s = db_.Prepare("DELETE FROM message_attempts WHERE msmq_message_id = ?");
    s.BindAll(msmq_message_id);
    s.Exec();
}

std::optional<AttemptRecord> SqliteClaimStore::GetAttempts(const std::string& msmq_message_id) {
    auto s = db_.Prepare("SELECT attempts, last_error FROM message_attempts WHERE msmq_message_id = ?");
    s.BindAll(msmq_message_id);
    if (!s.Step()) return std::nullopt;
    return AttemptRecord{static_cast<int>(s.Int64(0)), s.OptText(1).value_or("")};
}

void SqliteClaimStore::UpsertHeartbeat(const Heartbeat& h) {
    auto s = db_.Prepare(
        "INSERT INTO service_heartbeats (service_name, pid, state, version, started_utc, last_heartbeat_utc, "
        "messages_processed, messages_failed, last_message_utc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (service_name) DO UPDATE SET pid = excluded.pid, state = excluded.state, "
        "version = excluded.version, started_utc = excluded.started_utc, "
        "last_heartbeat_utc = excluded.last_heartbeat_utc, messages_processed = excluded.messages_processed, "
        "messages_failed = excluded.messages_failed, last_message_utc = excluded.last_message_utc");
    s.BindAll(h.service_name, h.pid, h.state, h.version, h.started_utc, h.last_heartbeat_utc, h.messages_processed,
              h.messages_failed, h.last_message_utc);
    s.Exec();
}

// --- file ingestion -------------------------------------------------------------------

namespace {

constexpr const char* kIngestFileColumns =
    "file_id, original_name, stored_name, sha256, size_bytes, interchange_control, status, error_code, detail, "
    "claims_total, claims_sent, claims_rejected, received_utc, completed_utc";

IngestFile ReadIngestFile(const Statement& s) {
    IngestFile f;
    f.file_id = s.Int64(0);
    f.original_name = s.Text(1);
    f.stored_name = s.Text(2);
    f.sha256 = s.Text(3);
    f.size_bytes = s.Int64(4);
    f.interchange_control = s.OptText(5);
    f.status = s.Text(6);
    f.error_code = s.OptText(7);
    f.detail = s.OptText(8);
    f.claims_total = static_cast<int>(s.Int64(9));
    f.claims_sent = static_cast<int>(s.Int64(10));
    f.claims_rejected = static_cast<int>(s.Int64(11));
    f.received_utc = s.Int64(12);
    f.completed_utc = s.OptInt64(13);
    return f;
}

}  // namespace

std::int64_t SqliteClaimStore::InsertIngestFile(const IngestFile& f) {
    auto s = db_.Prepare(
        "INSERT INTO ingest_files (original_name, stored_name, sha256, size_bytes, interchange_control, status, "
        "error_code, detail, claims_total, claims_sent, claims_rejected, received_utc, completed_utc) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)");
    s.BindAll(f.original_name, f.stored_name, f.sha256, f.size_bytes, f.interchange_control, f.status, f.error_code,
              f.detail, f.claims_total, f.claims_sent, f.claims_rejected, f.received_utc, f.completed_utc);
    s.Exec();
    return db_.LastInsertRowId();
}

std::optional<IngestFile> SqliteClaimStore::GetIngestFileByStoredName(const std::string& stored_name) {
    auto s = db_.Prepare(std::string("SELECT ") + kIngestFileColumns + " FROM ingest_files WHERE stored_name = ?");
    s.BindAll(stored_name);
    if (!s.Step()) return std::nullopt;
    return ReadIngestFile(s);
}

std::optional<IngestFile> SqliteClaimStore::FindIngestedSha256(const std::string& sha256, std::int64_t except_file_id) {
    auto s = db_.Prepare(std::string("SELECT ") + kIngestFileColumns +
                         " FROM ingest_files WHERE sha256 = ? AND status IN ('ACCEPTED', 'PARTIAL') "
                         "AND file_id <> ? ORDER BY file_id LIMIT 1");
    s.BindAll(sha256, except_file_id);
    if (!s.Step()) return std::nullopt;
    return ReadIngestFile(s);
}

std::optional<IngestFile> SqliteClaimStore::FindIngestedInterchange(const std::string& control,
                                                                    std::int64_t except_file_id) {
    auto s = db_.Prepare(std::string("SELECT ") + kIngestFileColumns +
                         " FROM ingest_files WHERE interchange_control = ? AND status IN ('ACCEPTED', 'PARTIAL') "
                         "AND file_id <> ? ORDER BY file_id LIMIT 1");
    s.BindAll(control, except_file_id);
    if (!s.Step()) return std::nullopt;
    return ReadIngestFile(s);
}

std::optional<std::pair<IngestFile, int>> SqliteClaimStore::FindFileThatSentClaim(const std::string& claim_id_key,
                                                                                  std::int64_t except_file_id) {
    auto s = db_.Prepare(
        "SELECT c.file_id, c.seq FROM ingest_claims c WHERE UPPER(TRIM(c.claim_id)) = ? AND c.outcome = 'SENT' "
        "AND c.file_id <> ? ORDER BY c.file_id LIMIT 1");
    s.BindAll(claim_id_key, except_file_id);
    if (!s.Step()) return std::nullopt;
    const std::int64_t file_id = s.Int64(0);
    const int seq = static_cast<int>(s.Int64(1));
    auto f = db_.Prepare(std::string("SELECT ") + kIngestFileColumns + " FROM ingest_files WHERE file_id = ?");
    f.BindAll(file_id);
    if (!f.Step()) return std::nullopt;
    return std::make_pair(ReadIngestFile(f), seq);
}

void SqliteClaimStore::UpdateIngestFile(const IngestFile& f) {
    auto s = db_.Prepare(
        "UPDATE ingest_files SET original_name = ?, sha256 = ?, size_bytes = ?, interchange_control = ?, "
        "status = ?, error_code = ?, detail = ?, claims_total = ?, claims_sent = ?, claims_rejected = ?, "
        "completed_utc = ? WHERE file_id = ?");
    s.BindAll(f.original_name, f.sha256, f.size_bytes, f.interchange_control, f.status, f.error_code, f.detail,
              f.claims_total, f.claims_sent, f.claims_rejected, f.completed_utc, f.file_id);
    s.Exec();
    ExpectOneRow("UpdateIngestFile", std::to_string(f.file_id));
}

void SqliteClaimStore::ReplaceIngestClaims(std::int64_t file_id, const std::vector<IngestClaim>& claims) {
    auto del = db_.Prepare("DELETE FROM ingest_claims WHERE file_id = ?");
    del.BindAll(file_id);
    del.Exec();
    auto ins = db_.Prepare(
        "INSERT INTO ingest_claims (file_id, seq, claim_id, correlation_id, outcome, error_code, detail, segment_no) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)");
    for (const auto& c : claims) {
        ins.Reset();
        ins.BindAll(file_id, c.seq, c.claim_id, c.correlation_id, c.outcome, c.error_code, c.detail, c.segment_no);
        ins.Exec();
    }
}

std::vector<IngestClaim> SqliteClaimStore::GetIngestClaims(std::int64_t file_id) {
    auto s = db_.Prepare(
        "SELECT file_id, seq, claim_id, correlation_id, outcome, error_code, detail, segment_no "
        "FROM ingest_claims WHERE file_id = ? ORDER BY seq");
    s.BindAll(file_id);
    std::vector<IngestClaim> out;
    while (s.Step()) {
        IngestClaim c;
        c.file_id = s.Int64(0);
        c.seq = static_cast<int>(s.Int64(1));
        c.claim_id = s.Text(2);
        c.correlation_id = s.OptText(3);
        c.outcome = s.Text(4);
        c.error_code = s.OptText(5);
        c.detail = s.OptText(6);
        c.segment_no = s.OptInt64(7);
        out.push_back(std::move(c));
    }
    return out;
}

}  // namespace hc
