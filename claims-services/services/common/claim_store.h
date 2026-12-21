// ClaimStore - the services' only way to reach the database (DESIGN.md section 5).
//
// Services depend on the IClaimStore interface, never on SQLite directly. SQLite is
// the v1 implementation; a different store (section 15 option B) can replace it
// without touching service code.
#pragma once

#include <cstdint>
#include <memory>
#include <optional>
#include <string>
#include <utility>
#include <vector>

#include "sqlite_db.h"

namespace hc {

namespace status {
inline constexpr const char* kReceived = "RECEIVED";
inline constexpr const char* kValidated = "VALIDATED";
inline constexpr const char* kRejected = "REJECTED";
inline constexpr const char* kAdjudicated = "ADJUDICATED";
inline constexpr const char* kError = "ERROR";
}  // namespace status

namespace event {
inline constexpr const char* kReceived = "RECEIVED";
inline constexpr const char* kDuplicateSubmission = "DUPLICATE_SUBMISSION";
inline constexpr const char* kForwarded = "FORWARDED";
inline constexpr const char* kValidated = "VALIDATED";
inline constexpr const char* kRejected = "REJECTED";
inline constexpr const char* kAdjudicated = "ADJUDICATED";
inline constexpr const char* kResultPublished = "RESULT_PUBLISHED";
inline constexpr const char* kRetry = "RETRY";
inline constexpr const char* kError = "ERROR";
}  // namespace event

struct ClaimRecord {
    std::string claim_id;
    std::string correlation_id;
    std::string patient_id;
    std::string provider_npi;
    std::string payer_code;
    std::optional<std::string> plan_code;
    std::string service_date;  // YYYYMMDD
    std::string cpt_code;
    std::string icd10_code;
    int units = 1;
    std::int64_t billed_amount_cents = 0;
    std::string status = status::kReceived;
    std::optional<std::string> reject_code;
    std::optional<std::string> reject_reason;
    std::int64_t received_utc = 0;
    std::optional<std::int64_t> validated_utc;
    std::optional<std::int64_t> adjudicated_utc;
    std::int64_t updated_utc = 0;
};

struct Patient {
    std::string patient_id;
    std::string name;
    std::string dob;
    std::string payer_code;
    std::string plan_code;
    std::string coverage_start;
    std::string coverage_end;
    std::int64_t deductible_remaining_cents = 0;
};

struct Provider {
    std::string npi;
    std::string name;
    bool active = false;
};

struct PayerPlan {
    std::string plan_code;
    std::string payer_code;
    int coinsurance_bps = 0;
    std::int64_t copay_cents = 0;
};

struct Adjudication {
    std::string claim_id;
    std::int64_t allowed_cents = 0;
    std::int64_t copay_cents = 0;
    std::int64_t deductible_cents = 0;
    std::int64_t coinsurance_cents = 0;
    std::int64_t paid_cents = 0;
    std::int64_t patient_resp_cents = 0;
    std::int64_t adjudicated_utc = 0;
};

struct ErrorLogEntry {
    std::string service;
    std::string queue;
    std::string msmq_message_id;
    std::string error_code;
    std::string detail;
    std::vector<std::uint8_t> raw_body;
};

// A message_attempts row: how often one MSMQ message has failed so far.
struct AttemptRecord {
    int attempts = 0;
    std::string last_error;
};

struct Heartbeat {
    std::string service_name;
    std::int64_t pid = 0;
    std::string state;  // STARTING / RUNNING / STOPPING / STOPPED
    std::string version;
    std::int64_t started_utc = 0;
    std::int64_t last_heartbeat_utc = 0;
    std::int64_t messages_processed = 0;
    std::int64_t messages_failed = 0;
    std::optional<std::int64_t> last_message_utc;
};

// --- File ingestion (section 6.4) ---------------------------------------------------

namespace ingest_status {
inline constexpr const char* kProcessing = "PROCESSING";
inline constexpr const char* kAccepted = "ACCEPTED";
inline constexpr const char* kPartial = "PARTIAL";
inline constexpr const char* kRejected = "REJECTED";
}  // namespace ingest_status

namespace ingest_outcome {
inline constexpr const char* kSent = "SENT";
inline constexpr const char* kRejected = "REJECTED";
}  // namespace ingest_outcome

// An ingest_files row.
struct IngestFile {
    std::int64_t file_id = 0;  // set by InsertIngestFile
    std::string original_name;
    std::string stored_name;
    std::string sha256;
    std::int64_t size_bytes = 0;
    std::optional<std::string> interchange_control;
    std::string status = ingest_status::kProcessing;
    std::optional<std::string> error_code;
    std::optional<std::string> detail;
    int claims_total = 0;
    int claims_sent = 0;
    int claims_rejected = 0;
    std::int64_t received_utc = 0;
    std::optional<std::int64_t> completed_utc;
};

// An ingest_claims row.
struct IngestClaim {
    std::int64_t file_id = 0;
    int seq = 0;
    std::string claim_id;
    std::optional<std::string> correlation_id;
    std::string outcome;
    std::optional<std::string> error_code;
    std::optional<std::string> detail;
    std::optional<std::int64_t> segment_no;
};

// Thrown when an update finds no row to change (e.g. MarkValidated on a claim
// that does not exist). It points to a service bug, not a transient failure.
class StoreError : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

class IClaimStore {
public:
    virtual ~IClaimStore() = default;

    // --- Unit of work (one per message; see StoreTransaction) ---
    virtual void Begin() = 0;
    virtual void Commit() = 0;
    virtual void Rollback() = 0;
    virtual bool InTransaction() const = 0;

    // --- claims ---
    virtual std::optional<ClaimRecord> GetClaim(const std::string& claim_id) = 0;
    virtual void InsertClaim(const ClaimRecord& claim) = 0;
    virtual void MarkValidated(const std::string& claim_id, const std::string& plan_code, std::int64_t now) = 0;
    virtual void MarkRejected(const std::string& claim_id, const std::string& reject_code,
                              const std::string& reject_reason, std::int64_t now) = 0;
    virtual void MarkAdjudicated(const std::string& claim_id, std::int64_t now) = 0;
    virtual void MarkError(const std::string& claim_id, std::int64_t now) = 0;
    // Rule V008: another ADJUDICATED claim with the same patient, provider, CPT and date.
    virtual bool HasAdjudicatedDuplicate(const ClaimRecord& claim) = 0;
    // The same without the provider: only for the planted defect duplicate_ignores_provider.
    virtual bool HasAdjudicatedDuplicateAnyProvider(const ClaimRecord& claim) { return HasAdjudicatedDuplicate(claim); }

    // --- claim_events ---
    virtual void AddEvent(const std::string& claim_id, const std::string& correlation_id,
                          const std::string& service, const std::string& event_type,
                          const std::string& detail, std::int64_t now) = 0;

    // --- reference data ---
    virtual std::optional<Patient> GetPatient(const std::string& patient_id) = 0;
    virtual std::optional<Provider> GetProvider(const std::string& npi) = 0;
    virtual std::optional<PayerPlan> GetPlan(const std::string& plan_code) = 0;
    virtual std::optional<std::int64_t> GetFee(const std::string& payer_code, const std::string& cpt_code) = 0;

    // --- adjudication ---
    virtual std::optional<Adjudication> GetAdjudication(const std::string& claim_id) = 0;
    virtual void InsertAdjudication(const Adjudication& adjudication) = 0;
    // Subtracts `cents` from the patient's remaining deductible. Throws if the
    // result would be negative (a double-applied deductible is a bug).
    virtual void ApplyDeductible(const std::string& patient_id, std::int64_t cents) = 0;

    // --- operations ---
    virtual void LogError(const ErrorLogEntry& entry, std::int64_t now) = 0;
    // Returns the new attempt count for this MSMQ message.
    virtual int IncrementAttempts(const std::string& msmq_message_id, const std::string& service,
                                  const std::string& last_error, std::int64_t now) = 0;
    virtual void ClearAttempts(const std::string& msmq_message_id) = 0;
    virtual std::optional<AttemptRecord> GetAttempts(const std::string& msmq_message_id) = 0;
    virtual void UpsertHeartbeat(const Heartbeat& heartbeat) = 0;

    // --- file ingestion (section 6.4) ---
    // Inserts the row and returns its new file_id.
    virtual std::int64_t InsertIngestFile(const IngestFile& file) = 0;
    virtual std::optional<IngestFile> GetIngestFileByStoredName(const std::string& stored_name) = 0;
    // Rule F009: another file with this SHA-256 that is ACCEPTED or PARTIAL.
    virtual std::optional<IngestFile> FindIngestedSha256(const std::string& sha256, std::int64_t except_file_id) = 0;
    // Rule F010: another ACCEPTED or PARTIAL file with this ISA13 interchange control number.
    virtual std::optional<IngestFile> FindIngestedInterchange(const std::string& control,
                                                              std::int64_t except_file_id) = 0;
    // Rule C009: another file that already SENT a claim with this CLM01 (trimmed, upper-cased) into the
    // pipeline; with the claim's number in that file.
    virtual std::optional<std::pair<IngestFile, int>> FindFileThatSentClaim(const std::string& claim_id_key,
                                                                            std::int64_t except_file_id) = 0;
    // Updates every column but file_id, stored_name and received_utc. Throws StoreError if the row is missing.
    virtual void UpdateIngestFile(const IngestFile& file) = 0;
    virtual void ReplaceIngestClaims(std::int64_t file_id, const std::vector<IngestClaim>& claims) = 0;
    virtual std::vector<IngestClaim> GetIngestClaims(std::int64_t file_id) = 0;
};

// RAII unit of work: Begin() now, Rollback() on scope exit unless Commit() ran.
class StoreTransaction {
public:
    explicit StoreTransaction(IClaimStore& store) : store_(store) { store_.Begin(); }
    ~StoreTransaction() {
        if (active_) {
            try {
                store_.Rollback();
            } catch (...) {
            }
        }
    }
    StoreTransaction(const StoreTransaction&) = delete;
    StoreTransaction& operator=(const StoreTransaction&) = delete;

    void Commit() {
        store_.Commit();
        active_ = false;
    }

private:
    IClaimStore& store_;
    bool active_ = true;
};

class SqliteClaimStore final : public IClaimStore {
public:
    explicit SqliteClaimStore(Database db) : db_(std::move(db)) {}
    static std::unique_ptr<SqliteClaimStore> Open(const std::string& path) {
        return std::make_unique<SqliteClaimStore>(Database::Open(path));
    }

    void Begin() override;
    void Commit() override;
    void Rollback() override;
    bool InTransaction() const override { return db_.InTransaction(); }

    std::optional<ClaimRecord> GetClaim(const std::string& claim_id) override;
    void InsertClaim(const ClaimRecord& claim) override;
    void MarkValidated(const std::string& claim_id, const std::string& plan_code, std::int64_t now) override;
    void MarkRejected(const std::string& claim_id, const std::string& reject_code,
                      const std::string& reject_reason, std::int64_t now) override;
    void MarkAdjudicated(const std::string& claim_id, std::int64_t now) override;
    void MarkError(const std::string& claim_id, std::int64_t now) override;
    bool HasAdjudicatedDuplicate(const ClaimRecord& claim) override;
    bool HasAdjudicatedDuplicateAnyProvider(const ClaimRecord& claim) override;

    void AddEvent(const std::string& claim_id, const std::string& correlation_id, const std::string& service,
                  const std::string& event_type, const std::string& detail, std::int64_t now) override;

    std::optional<Patient> GetPatient(const std::string& patient_id) override;
    std::optional<Provider> GetProvider(const std::string& npi) override;
    std::optional<PayerPlan> GetPlan(const std::string& plan_code) override;
    std::optional<std::int64_t> GetFee(const std::string& payer_code, const std::string& cpt_code) override;

    std::optional<Adjudication> GetAdjudication(const std::string& claim_id) override;
    void InsertAdjudication(const Adjudication& adjudication) override;
    void ApplyDeductible(const std::string& patient_id, std::int64_t cents) override;

    void LogError(const ErrorLogEntry& entry, std::int64_t now) override;
    int IncrementAttempts(const std::string& msmq_message_id, const std::string& service,
                          const std::string& last_error, std::int64_t now) override;
    void ClearAttempts(const std::string& msmq_message_id) override;
    std::optional<AttemptRecord> GetAttempts(const std::string& msmq_message_id) override;
    void UpsertHeartbeat(const Heartbeat& heartbeat) override;

    std::int64_t InsertIngestFile(const IngestFile& file) override;
    std::optional<IngestFile> GetIngestFileByStoredName(const std::string& stored_name) override;
    std::optional<IngestFile> FindIngestedSha256(const std::string& sha256, std::int64_t except_file_id) override;
    std::optional<IngestFile> FindIngestedInterchange(const std::string& control, std::int64_t except_file_id) override;
    std::optional<std::pair<IngestFile, int>> FindFileThatSentClaim(const std::string& claim_id_key,
                                                                    std::int64_t except_file_id) override;
    void UpdateIngestFile(const IngestFile& file) override;
    void ReplaceIngestClaims(std::int64_t file_id, const std::vector<IngestClaim>& claims) override;
    std::vector<IngestClaim> GetIngestClaims(std::int64_t file_id) override;

    Database& db() { return db_; }

private:
    void ExpectOneRow(const char* what, const std::string& key);
    Database db_;
};

}  // namespace hc
