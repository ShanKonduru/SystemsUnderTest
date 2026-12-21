#include "ingestor.h"

#include <windows.h>

#include <algorithm>
#include <ctime>
#include <fstream>
#include <sstream>

#include "ack.h"
#include "digest.h"
#include "edi837.h"
#include "messages.h"
#include "util.h"

namespace fs = std::filesystem;

namespace hc::ingest {

// --- helpers -------------------------------------------------------------------------------

std::vector<std::string> SplitPatterns(const std::string& text) {
    std::vector<std::string> out;
    std::size_t start = 0;
    while (start <= text.size()) {
        std::size_t end = text.find(';', start);
        if (end == std::string::npos) end = text.size();
        std::string p = Trim(std::string_view(text).substr(start, end - start));
        if (!p.empty()) out.push_back(std::move(p));
        start = end + 1;
    }
    return out;
}

bool WildcardMatch(std::string_view pattern, std::string_view name) {
    // Iterative glob with backtracking on the last '*'.
    std::size_t p = 0, n = 0, star = std::string_view::npos, mark = 0;
    auto lower = [](char c) { return (c >= 'A' && c <= 'Z') ? static_cast<char>(c - 'A' + 'a') : c; };
    while (n < name.size()) {
        if (p < pattern.size() && (pattern[p] == '?' || lower(pattern[p]) == lower(name[n]))) {
            ++p;
            ++n;
        } else if (p < pattern.size() && pattern[p] == '*') {
            star = p++;
            mark = n;
        } else if (star != std::string_view::npos) {
            p = star + 1;
            n = ++mark;
        } else {
            return false;
        }
    }
    while (p < pattern.size() && pattern[p] == '*') ++p;
    return p == pattern.size();
}

bool MatchesAny(const std::vector<std::string>& patterns, const std::string& name) {
    return std::any_of(patterns.begin(), patterns.end(), [&](const std::string& p) { return WildcardMatch(p, name); });
}

std::string StoredName(std::int64_t now_utc_ms, const std::string& original_name) {
    const std::time_t secs = static_cast<std::time_t>(now_utc_ms / 1000);
    std::tm tm{};
    gmtime_s(&tm, &secs);
    char buf[32];
    std::snprintf(buf, sizeof buf, "%04d%02d%02dT%02d%02d%02d%03d_", tm.tm_year + 1900, tm.tm_mon + 1, tm.tm_mday,
                  tm.tm_hour, tm.tm_min, tm.tm_sec, static_cast<int>(now_utc_ms % 1000));
    return buf + original_name;
}

std::string OriginalName(const std::string& stored_name) {
    // yyyyMMddTHHmmssfff_ = 19 characters
    if (stored_name.size() > 19 && stored_name[8] == 'T' && stored_name[18] == '_') return stored_name.substr(19);
    return stored_name;
}

namespace {

std::string Utf8Name(const fs::path& p) { return WideToUtf8(p.filename().wstring()); }

std::string ReadAll(const fs::path& p) {
    std::ifstream in(p, std::ios::binary);
    if (!in) throw std::runtime_error("cannot read " + WideToUtf8(p.wstring()));
    std::ostringstream ss;
    ss << in.rdbuf();
    return ss.str();
}

void MoveReplacing(const fs::path& from, const fs::path& to) {
    if (!MoveFileExW(from.c_str(), to.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        throw std::runtime_error("cannot move " + WideToUtf8(from.wstring()) + " to " + WideToUtf8(to.wstring()) +
                                 ": " + Win32ErrorText(GetLastError()));
    }
}

std::vector<std::uint8_t> BuildSubmit(const edi::ClaimFields& f, const std::string& correlation_id,
                                      std::int64_t now) {
    msg::ClaimBody b{};
    msg::SetField(b.claim_id, f.claim_id);
    msg::SetField(b.patient_id, f.patient_id);
    msg::SetField(b.provider_npi, f.provider_npi);
    msg::SetField(b.payer_code, f.payer_code);
    msg::SetField(b.service_date, f.service_date);
    msg::SetField(b.cpt_code, f.cpt_code);
    msg::SetField(b.icd10_code, f.icd10_code);
    b.units = static_cast<std::uint16_t>(f.units);
    b.billed_amount_cents = f.billed_amount_cents;
    return msg::Encode(msg::MakeHeader(msg::MsgType::ClaimSubmit, correlation_id, now), b);
}

std::string WithSegment(const x12::Issue& issue) {
    return issue.segment > 0 ? "segment " + std::to_string(issue.segment) + ": " + issue.detail : issue.detail;
}

}  // namespace

// --- MsmqClaimSink ---------------------------------------------------------------------------

void MsmqClaimSink::SendAll(const std::vector<ClaimMessage>& messages) {
    MsmqTransaction tx;
    for (const auto& m : messages) {
        OutgoingMessage out;
        out.body = m.body;
        out.label = "ClaimSubmit";
        out.correlation_id = msg::CorrelationIdToMsmq(m.correlation_id);
        out.app_specific = static_cast<std::uint32_t>(msg::MsgType::ClaimSubmit);
        intake_.Send(out, &tx);
    }
    tx.Commit();
}

// --- FileIngestor ----------------------------------------------------------------------------

FileIngestor::FileIngestor(IClaimStore& store, IClaimSink& sink, Logger& log, Settings settings, Clock clock)
    : store_(store),
      sink_(sink),
      log_(log),
      settings_(std::move(settings)),
      clock_(clock ? std::move(clock) : Clock([] { return NowUtcMs(); })) {}

void FileIngestor::EnsureFolders() {
    for (const auto* dir : {&settings_.inbox, &settings_.processing, &settings_.archive, &settings_.rejected}) {
        fs::create_directories(*dir);
    }
}

std::vector<FileResult> FileIngestor::Poll(const std::function<bool()>& stop_requested) {
    auto stopping = [&] { return stop_requested && stop_requested(); };
    std::vector<FileResult> results;

    std::vector<fs::path> leftovers;
    for (const auto& e : fs::directory_iterator(settings_.processing)) {
        if (e.is_regular_file()) leftovers.push_back(e.path());
    }
    std::sort(leftovers.begin(), leftovers.end());
    for (const auto& p : leftovers) {
        if (stopping()) return results;
        try {
            results.push_back(ProcessStored(p));
        } catch (const std::exception& e) {
            log_.Error("file " + Utf8Name(p) + " failed and stays in processing for the next poll: " + e.what());
        }
    }

    auto taken = TakeFromInbox(stop_requested);
    results.insert(results.end(), taken.begin(), taken.end());
    return results;
}

std::vector<FileResult> FileIngestor::TakeFromInbox(const std::function<bool()>& stop_requested) {
    std::vector<FileResult> results;
    std::vector<fs::directory_entry> entries;
    for (const auto& e : fs::directory_iterator(settings_.inbox)) {
        if (e.is_regular_file()) entries.push_back(e);
    }
    std::sort(entries.begin(), entries.end(), [](const auto& a, const auto& b) { return a.path() < b.path(); });

    std::set<std::string> present;
    for (const auto& e : entries) {
        const std::string name = Utf8Name(e.path());
        present.insert(name);
        if (!MatchesAny(settings_.patterns, name)) {
            if (ignored_logged_.insert(name).second) {
                log_.Info("ignoring " + name + " in the inbox: it matches no file pattern");
            }
            continue;
        }

        std::error_code ec1, ec2;
        const auto size = fs::file_size(e.path(), ec1);
        const auto write_time = fs::last_write_time(e.path(), ec2);
        if (ec1 || ec2) continue;  // gone or locked: look again next poll
        const auto it = seen_.find(name);
        if (it == seen_.end() || it->second.size != size || it->second.write_time != write_time) {
            seen_[name] = Seen{size, write_time};
            continue;  // new or still growing
        }

        // Unchanged since the last poll; also nobody may still have it open.
        HANDLE h = CreateFileW(e.path().c_str(), GENERIC_READ, 0, nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
        if (h == INVALID_HANDLE_VALUE) continue;
        CloseHandle(h);

        if (stop_requested && stop_requested()) break;
        const std::string stored = StoredName(Now(), name);
        const fs::path dest = settings_.processing / Utf8ToWide(stored);
        if (!MoveFileExW(e.path().c_str(), dest.c_str(), MOVEFILE_WRITE_THROUGH)) {
            log_.Warn("cannot take " + name + " from the inbox: " + Win32ErrorText(GetLastError()));
            continue;
        }
        seen_.erase(name);
        log_.Info("took " + name + " (" + std::to_string(size) + " bytes) as " + stored);
        try {
            results.push_back(ProcessStored(dest));
        } catch (const std::exception& ex) {
            log_.Error("file " + stored + " failed and stays in processing for the next poll: " + ex.what());
        }
    }

    for (auto it = seen_.begin(); it != seen_.end();) {
        it = present.contains(it->first) ? std::next(it) : seen_.erase(it);
    }
    for (auto it = ignored_logged_.begin(); it != ignored_logged_.end();) {
        it = present.contains(*it) ? std::next(it) : ignored_logged_.erase(it);
    }
    return results;
}

FileResult FileIngestor::ProcessStored(const fs::path& file) {
    const std::string stored = Utf8Name(file);
    const auto existing = store_.GetIngestFileByStoredName(stored);
    if (existing && existing->status != ingest_status::kProcessing) {
        // Crash after the SQLite commit, before the move: only the ack and the move are left.
        log_.Warn("resuming " + stored + ": already " + existing->status + " in the database; writing the ack and moving it");
        return Publish(*existing, store_.GetIngestClaims(existing->file_id), file);
    }

    IngestFile f = existing.value_or(IngestFile{});
    f.stored_name = stored;
    f.original_name = OriginalName(stored);
    f.sha256 = digest::Sha256HexOfFile(file);
    f.size_bytes = static_cast<std::int64_t>(fs::file_size(file));
    if (existing) {
        log_.Warn("resuming " + stored + " (file " + std::to_string(f.file_id) + " was still PROCESSING)");
    } else {
        f.status = ingest_status::kProcessing;
        f.received_utc = Now();
        f.file_id = store_.InsertIngestFile(f);
    }

    auto reject_file = [&](const std::string& code, const std::string& detail) {
        f.status = ingest_status::kRejected;
        f.error_code = code;
        f.detail = detail;
        f.claims_total = f.claims_sent = f.claims_rejected = 0;
        return Complete(f, {}, file);
    };

    if (const auto dup = store_.FindIngestedSha256(f.sha256, f.file_id)) {
        return reject_file("F009", "same content as " + dup->stored_name + " (file " + std::to_string(dup->file_id) +
                                       ", " + dup->status + ")");
    }
    if (f.size_bytes > settings_.max_file_bytes) {
        return reject_file("F007", "the file has " + std::to_string(f.size_bytes) + " bytes; the limit is " +
                                       std::to_string(settings_.max_file_bytes));
    }

    const std::string text = ReadAll(file);
    const edi::ReadResult read = edi::Read837(text, edi::ReadOptions{settings_.max_claims_per_file});
    if (!read.interchange_control.empty()) f.interchange_control = read.interchange_control;
    if (read.file_error) return reject_file(read.file_error->code, WithSegment(*read.file_error));
    // F010: a new file under an interchange control number already used by a file that was taken in
    // (a resend with small changes keeps its envelope; a real clearinghouse refuses a reused ISA13).
    if (!read.interchange_control.empty()) {
        if (const auto dup = store_.FindIngestedInterchange(read.interchange_control, f.file_id)) {
            return reject_file("F010", "interchange control number " + read.interchange_control + " was already used by " +
                                           dup->stored_name + " (file " + std::to_string(dup->file_id) + ", " +
                                           dup->status + ")");
        }
    }

    std::vector<IngestClaim> rows;
    std::vector<ClaimMessage> messages;
    const std::int64_t now = Now();
    for (const auto& c : read.claims) {
        IngestClaim row;
        row.file_id = f.file_id;
        row.seq = c.seq;
        row.claim_id = c.claim_id;
        row.segment_no = c.segment;
        // C009: a claim an earlier file already sent into the pipeline (a regenerated resend: new
        // envelope, same claims). Stopped here, so it never reaches Intake a second time.
        std::optional<std::pair<IngestFile, int>> sent_before;
        if (c.ok()) sent_before = store_.FindFileThatSentClaim(ToUpperAscii(Trim(c.claim_id)), f.file_id);
        if (sent_before) {
            row.outcome = ingest_outcome::kRejected;
            row.error_code = "C009";
            row.detail = "claim " + Trim(c.claim_id) + " was already submitted in " + sent_before->first.stored_name +
                         " (file " + std::to_string(sent_before->first.file_id) + ", claim " +
                         std::to_string(sent_before->second) + ")";
        } else if (c.ok()) {
            const std::string corr = digest::ClaimCorrelationId(f.sha256, c.seq);
            row.outcome = ingest_outcome::kSent;
            row.correlation_id = corr;
            messages.push_back(ClaimMessage{BuildSubmit(*c.fields, corr, now), corr});
        } else {
            row.outcome = ingest_outcome::kRejected;
            row.error_code = c.error_code;
            row.detail = c.error_detail;
        }
        rows.push_back(std::move(row));
    }
    f.claims_total = static_cast<int>(rows.size());
    f.claims_sent = static_cast<int>(messages.size());
    f.claims_rejected = f.claims_total - f.claims_sent;
    f.error_code.reset();
    f.detail.reset();
    if (f.claims_sent == 0) {
        f.status = ingest_status::kRejected;
        f.detail = f.claims_total == 0 ? "the file has no claims" : "every claim in the file was rejected";
    } else {
        f.status = f.claims_rejected == 0 ? ingest_status::kAccepted : ingest_status::kPartial;
    }

    if (!messages.empty()) {
        sink_.SendAll(messages);  // step 7: one MSMQ transaction, committed here
        if (after_queue_commit_) after_queue_commit_(stored);
    }
    return Complete(f, rows, file);
}

FileResult FileIngestor::Complete(IngestFile f, const std::vector<IngestClaim>& claims, const fs::path& from) {
    f.completed_utc = Now();
    StoreTransaction tx(store_);  // step 8
    store_.UpdateIngestFile(f);
    store_.ReplaceIngestClaims(f.file_id, claims);
    tx.Commit();
    log_.Info("file " + f.stored_name + " " + f.status + (f.error_code ? " " + *f.error_code : std::string()) + ": " +
              std::to_string(f.claims_sent) + " of " + std::to_string(f.claims_total) + " claims sent" +
              (f.detail ? " (" + *f.detail + ")" : std::string()));
    return Publish(f, claims, from);
}

FileResult FileIngestor::Publish(const IngestFile& f, const std::vector<IngestClaim>& claims, const fs::path& from) {
    const fs::path& target = f.claims_sent > 0 ? settings_.archive : settings_.rejected;
    const fs::path name = Utf8ToWide(f.stored_name);
    const fs::path ack = target / (name.wstring() + L".ack.json");
    const fs::path tmp = target / (name.wstring() + L".ack.json.tmp");
    {
        std::ofstream out(tmp, std::ios::binary | std::ios::trunc);
        out << ack::BuildJson(f, claims);
        if (!out) throw std::runtime_error("cannot write " + WideToUtf8(tmp.wstring()));
    }
    MoveReplacing(tmp, ack);           // step 9: the ack first ...
    MoveReplacing(from, target / name);  // ... then the file, so a filed file always has its ack

    FileResult r;
    r.stored_name = f.stored_name;
    r.status = f.status;
    r.error_code = f.error_code.value_or("");
    r.claims_sent = f.claims_sent;
    r.claims_rejected = f.claims_rejected;
    return r;
}

}  // namespace hc::ingest
