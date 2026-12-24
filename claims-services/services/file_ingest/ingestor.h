// ClaimFileIngestSvc's work, without the service shell - DESIGN.md section 6.4.3.
//
//   inbox\  --(complete file)-->  processing\<stamp>_<name>  -->  archive\  (>= 1 claim sent)
//                                                            -->  rejected\ (none sent)
//   plus <stored name>.ack.json next to the file in its final folder.
//
// Sends go through IClaimSink, so the tests can run without MSMQ.
#pragma once

#include <cstdint>
#include <filesystem>
#include <functional>
#include <map>
#include <set>
#include <string>
#include <vector>

#include "claim_store.h"
#include "logger.h"
#include "msmq.h"

namespace hc::ingest {

struct Settings {
    std::filesystem::path inbox;
    std::filesystem::path processing;
    std::filesystem::path archive;
    std::filesystem::path rejected;
    std::vector<std::string> patterns = {"*.837", "*.x12", "*.edi"};
    std::int64_t max_file_bytes = 10485760;
    int max_claims_per_file = 5000;
};

// "*.837;*.x12;*.edi" -> {"*.837", "*.x12", "*.edi"} (blanks dropped, trimmed).
std::vector<std::string> SplitPatterns(const std::string& text);
// Case-insensitive match with * and ? (Windows file name rules, no path separators).
bool WildcardMatch(std::string_view pattern, std::string_view name);
bool MatchesAny(const std::vector<std::string>& patterns, const std::string& name);

// "20261113T101500123_" + original name, from an epoch-ms UTC time.
std::string StoredName(std::int64_t now_utc_ms, const std::string& original_name);
// The original name back from a stored name (the part after the first 19 characters),
// or the whole name if it has no stamp.
std::string OriginalName(const std::string& stored_name);

// One claim to send: a whole ClaimSubmit message and its correlation ID.
struct ClaimMessage {
    std::vector<std::uint8_t> body;
    std::string correlation_id;
};

// Sends all of a file's good claims to harbor.claims.intake, all or none (one MSMQ transaction).
class IClaimSink {
public:
    virtual ~IClaimSink() = default;
    virtual void SendAll(const std::vector<ClaimMessage>& messages) = 0;
};

class MsmqClaimSink final : public IClaimSink {
public:
    explicit MsmqClaimSink(MsmqQueue intake) : intake_(std::move(intake)) {}
    void SendAll(const std::vector<ClaimMessage>& messages) override;

private:
    MsmqQueue intake_;
};

// What happened to one file.
struct FileResult {
    std::string stored_name;
    std::string status;  // ACCEPTED / PARTIAL / REJECTED
    std::string error_code;
    int claims_sent = 0;
    int claims_rejected = 0;
};

class FileIngestor {
public:
    using Clock = std::function<std::int64_t()>;

    FileIngestor(IClaimStore& store, IClaimSink& sink, Logger& log, Settings settings, Clock clock = {});

    // Section 11 [test_hooks] crash_after_queue_commit: called after the MSMQ commit of a
    // file's claims and before its SQLite commit.
    void SetAfterQueueCommit(std::function<void(const std::string& stored_name)> hook) {
        after_queue_commit_ = std::move(hook);
    }

    // Creates the four folders if they are missing.
    void EnsureFolders();

    // One poll: first every file left in processing\ (a crash or a failed earlier attempt),
    // then every complete file in inbox\. A file is complete when its size and last-write
    // time have not changed since the previous poll and nobody else has it open.
    // Returns the files finished in this poll. A file that fails for a technical reason
    // (database, MSMQ, disk) stays in processing\ and is tried again on the next poll.
    std::vector<FileResult> Poll(const std::function<bool()>& stop_requested = {});

    // Processes one file that is already in processing\ (steps 3-9).
    FileResult ProcessStored(const std::filesystem::path& file);

private:
    struct Seen {
        std::uintmax_t size = 0;
        std::filesystem::file_time_type write_time;
    };

    std::vector<FileResult> TakeFromInbox(const std::function<bool()>& stop_requested);
    FileResult Complete(IngestFile file, const std::vector<IngestClaim>& claims, const std::filesystem::path& from);
    FileResult Publish(const IngestFile& file, const std::vector<IngestClaim>& claims,
                       const std::filesystem::path& from);
    std::int64_t Now() const { return clock_(); }

    IClaimStore& store_;
    IClaimSink& sink_;
    Logger& log_;
    Settings settings_;
    Clock clock_;
    std::function<void(const std::string&)> after_queue_commit_;
    std::map<std::string, Seen> seen_;       // inbox files waiting to be complete
    std::set<std::string> ignored_logged_;   // inbox files that match no pattern
};

}  // namespace hc::ingest
