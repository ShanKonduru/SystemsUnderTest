// config.ini loader - DESIGN.md section 11.
#pragma once

#include <cstdint>
#include <map>
#include <optional>
#include <stdexcept>
#include <string>
#include <string_view>

#include "defects.h"

namespace hc {

class ConfigError : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

// Minimal INI parser: [section], key = value, ';' or '#' comment lines.
// Section and key names are case-insensitive; values are trimmed.
class IniFile {
public:
    static IniFile Parse(std::string_view text);
    std::optional<std::string> Get(std::string_view section, std::string_view key) const;

private:
    std::map<std::string, std::string> values_;  // "section.key" (lower-case) -> value
};

// A 1-based range of occurrences for the fault-injection hooks: "3" is the third one,
// "1-3" the first three, "" never. first == 0 means never.
struct OccurrenceRange {
    int first = 0;
    int last = 0;
    bool empty() const { return first == 0; }
    bool Contains(int n) const { return first > 0 && n >= first && n <= last; }
    std::string ToString() const;
    bool operator==(const OccurrenceRange&) const = default;
};
// Throws std::invalid_argument for anything but "", "N" or "N-M" with 1 <= N <= M.
OccurrenceRange ParseOccurrenceRange(std::string_view text);

inline constexpr const char* kDefaultConfigPath = "C:\\ProgramData\\HarborClaims\\config.ini";

struct Config {
    // [common]
    std::string db_path = "C:\\ProgramData\\HarborClaims\\claims.db";
    std::string log_dir = "C:\\ProgramData\\HarborClaims\\logs";
    std::string log_level = "INFO";
    int heartbeat_sec = 5;
    int max_attempts = 3;

    // [queues]
    std::string queue_intake = ".\\private$\\harbor.claims.intake";
    std::string queue_validate = ".\\private$\\harbor.claims.validate";
    std::string queue_adjudicate = ".\\private$\\harbor.claims.adjudicate";
    std::string queue_result = ".\\private$\\harbor.claims.result";
    std::string queue_error = ".\\private$\\harbor.claims.error";

    // [validator]
    int timely_filing_days = 365;
    std::int64_t max_billed_cents = 100000000;

    // [file_ingest] - ClaimFileIngestSvc (section 6.4)
    std::string ingest_inbox_dir = "C:\\ProgramData\\HarborClaims\\edi\\inbox";
    std::string ingest_processing_dir = "C:\\ProgramData\\HarborClaims\\edi\\processing";
    std::string ingest_archive_dir = "C:\\ProgramData\\HarborClaims\\edi\\archive";
    std::string ingest_rejected_dir = "C:\\ProgramData\\HarborClaims\\edi\\rejected";
    int ingest_poll_sec = 2;
    std::string ingest_file_patterns = "*.837;*.x12;*.edi";
    std::int64_t ingest_max_file_bytes = 10485760;
    int ingest_max_claims_per_file = 5000;

    // [defects] enabled = a,b - planted defects (defects.h); CLAIMSVC_DEFECTS wins when set
    Defects defects;

    // [test_hooks] - only honoured when enabled = true
    bool test_hooks_enabled = false;
    bool crash_after_db_commit_setting = false;
    bool crash_after_queue_commit_setting = false;
    // Fault injection for the message-loop services (Intake, Validator, Adjudicator):
    // fail_sends: those MSMQ sends (counted from start-up) throw, as if MSMQ refused them;
    // fail_commits: those message commits fail after the handler's SQLite commit, as if
    // the MSMQ commit failed; delay_before_commit_ms: wait between the SQLite commit and
    // the MSMQ commit of every message (widens race windows).
    OccurrenceRange fail_sends_setting;
    OccurrenceRange fail_commits_setting;
    int delay_before_commit_ms_setting = 0;

    bool CrashAfterDbCommit() const { return test_hooks_enabled && crash_after_db_commit_setting; }
    bool CrashAfterQueueCommit() const { return test_hooks_enabled && crash_after_queue_commit_setting; }
    OccurrenceRange FailSends() const { return test_hooks_enabled ? fail_sends_setting : OccurrenceRange{}; }
    OccurrenceRange FailCommits() const { return test_hooks_enabled ? fail_commits_setting : OccurrenceRange{}; }
    int DelayBeforeCommitMs() const { return test_hooks_enabled ? delay_before_commit_ms_setting : 0; }

    // Any key that is missing keeps its default. Throws ConfigError for values
    // that are present but invalid (e.g. heartbeat_sec = abc or 0).
    static Config FromIni(const IniFile& ini);
    static Config Parse(std::string_view text) { return FromIni(IniFile::Parse(text)); }

    // Throws ConfigError if the file cannot be read. The CLAIMSVC_DEFECTS environment
    // variable, when it is set, replaces [defects] enabled.
    static Config Load(const std::string& path);

    // Replaces the defects with the parsed list; throws ConfigError for an unknown name.
    void SetDefects(std::string_view list, const char* source);
};

}  // namespace hc
