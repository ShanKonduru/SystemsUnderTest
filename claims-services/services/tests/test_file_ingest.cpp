// Unit tests for ClaimFileIngestSvc's work (DESIGN.md section 6.4): digests, names, the ack,
// and FileIngestor against real temporary folders, an in-memory database with the real schema,
// and a recording sink instead of MSMQ.
#include <gtest/gtest.h>

#include <windows.h>

#include <algorithm>
#include <cstring>
#include <filesystem>
#include <fstream>

#include "ack.h"
#include "digest.h"
#include "edi_test_files.h"
#include "ingestor.h"
#include "messages.h"
#include "test_support.h"

using namespace hc;
using namespace hc::ingest;
namespace fs = std::filesystem;
namespace tf = hctest::edi;

// --- digest ----------------------------------------------------------------------------------

TEST(Digest, Sha256KnownVectors) {
    const std::string abc = "abc";
    EXPECT_EQ(digest::Sha256Hex({reinterpret_cast<const std::uint8_t*>(abc.data()), abc.size()}),
              "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
    EXPECT_EQ(digest::Sha256Hex({}), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
}

TEST(Digest, Sha256OfAFileMatchesTheBytes) {
    hctest::TempDir dir;
    std::string big(200'000, 'x');  // more than one 64 KB read
    big[123'456] = 'y';
    std::ofstream(dir.path() / "f.bin", std::ios::binary) << big;
    EXPECT_EQ(digest::Sha256HexOfFile(dir.path() / "f.bin"),
              digest::Sha256Hex({reinterpret_cast<const std::uint8_t*>(big.data()), big.size()}));
    EXPECT_THROW(digest::Sha256HexOfFile(dir.path() / "missing.bin"), std::runtime_error);
}

TEST(Digest, UuidV5MatchesPythonUuid5) {
    // Expected values from Python: uuid.uuid5(uuid.NAMESPACE_URL / NAMESPACE_DNS, name)
    EXPECT_EQ(digest::UuidV5(digest::kNamespaceUrl, "https://example.com"), "4fd35a71-71ef-5a55-a9d9-aa75c889a6d0");
    EXPECT_EQ(digest::UuidV5("6ba7b810-9dad-11d1-80b4-00c04fd430c8", "python.org"),
              "886313e1-3b8a-5372-9b90-0c9aee199e5d");
    EXPECT_THROW(digest::UuidV5("not-a-guid", "x"), std::invalid_argument);
}

TEST(Digest, ClaimCorrelationIdIsTheSection641Name) {
    std::string sha;
    for (int i = 0; i < 32; ++i) sha += "ab";
    EXPECT_EQ(digest::ClaimCorrelationId(sha, 1), "d206535a-5e54-5016-a1ef-16c39a10281f");
    EXPECT_NE(digest::ClaimCorrelationId(sha, 2), digest::ClaimCorrelationId(sha, 1));
    EXPECT_NO_THROW(msg::CorrelationIdToMsmq(digest::ClaimCorrelationId(sha, 7))) << "a valid GUID for MSMQ";
}

// --- names and patterns ----------------------------------------------------------------------------

TEST(IngestNames, StoredNameHasAUtcStamp) {
    // 2026-11-13 10:15:00.123 UTC
    EXPECT_EQ(StoredName(1'794'564'900'123, "batch1.837"), "20261113T101500123_batch1.837");
    EXPECT_EQ(StoredName(1'794'564'900'007, "a.837"), "20261113T101500007_a.837");
    EXPECT_EQ(OriginalName("20261113T101500123_batch1.837"), "batch1.837");
    EXPECT_EQ(OriginalName("20261113T101500123_with_underscores.837"), "with_underscores.837");
    EXPECT_EQ(OriginalName("plain.837"), "plain.837");
}

TEST(IngestNames, Patterns) {
    EXPECT_EQ(SplitPatterns("*.837;*.x12; *.edi ;;"), (std::vector<std::string>{"*.837", "*.x12", "*.edi"}));
    EXPECT_TRUE(WildcardMatch("*.837", "batch.837"));
    EXPECT_TRUE(WildcardMatch("*.837", "BATCH.837"));
    EXPECT_TRUE(WildcardMatch("*.X12", "b.x12"));
    EXPECT_TRUE(WildcardMatch("claims_??.edi", "claims_01.edi"));
    EXPECT_FALSE(WildcardMatch("claims_??.edi", "claims_1.edi"));
    EXPECT_FALSE(WildcardMatch("*.837", "batch.837.tmp"));
    EXPECT_FALSE(WildcardMatch("*.837", "batch.8370"));
    EXPECT_TRUE(WildcardMatch("*", "anything"));
    EXPECT_TRUE(MatchesAny({"*.837", "*.edi"}, "x.edi"));
    EXPECT_FALSE(MatchesAny({"*.837", "*.edi"}, "notes.txt"));
}

// --- ack -------------------------------------------------------------------------------------------

TEST(Ack, JsonStringEscapes) {
    EXPECT_EQ(ack::JsonString("a\"b\\c\n\x01"), "\"a\\\"b\\\\c\\n\\u0001\"");
}

TEST(Ack, ListsSentAndRejectedClaims) {
    IngestFile f;
    f.stored_name = "20261113T101500123_b.837";
    f.original_name = "b.837";
    f.sha256 = "ab";
    f.status = "PARTIAL";
    f.interchange_control = "000000001";
    f.claims_total = 2;
    f.claims_sent = 1;
    f.claims_rejected = 1;
    f.received_utc = 1;
    f.completed_utc = 2;
    IngestClaim sent{0, 1, "CLM-000123", "3f2a0000-0000-4000-8000-000000000001", "SENT", {}, {}, 11};
    IngestClaim bad{0, 2, "CLM-000125", {}, "REJECTED", "C004", "CLM02 150 <> SV102 140", 41};
    const std::string j = ack::BuildJson(f, {sent, bad});
    EXPECT_NE(j.find("\"status\": \"PARTIAL\""), std::string::npos) << j;
    EXPECT_NE(j.find("\"file_errors\": []"), std::string::npos) << j;
    EXPECT_NE(j.find("{\"seq\": 1, \"claim_id\": \"CLM-000123\", \"correlation_id\": "
                     "\"3f2a0000-0000-4000-8000-000000000001\"}"),
              std::string::npos)
        << j;
    EXPECT_NE(j.find("{\"seq\": 2, \"claim_id\": \"CLM-000125\", \"code\": \"C004\", \"detail\": "
                     "\"CLM02 150 <> SV102 140\", \"segment\": 41}"),
              std::string::npos)
        << j;
}

TEST(Ack, FileErrorIsListed) {
    IngestFile f;
    f.stored_name = "x";
    f.status = "REJECTED";
    f.error_code = "F004";
    f.detail = "segment 17: SE01 says 99 segments";
    f.completed_utc = 5;
    const std::string j = ack::BuildJson(f, {});
    EXPECT_NE(j.find("{\"code\": \"F004\", \"detail\": \"segment 17: SE01 says 99 segments\"}"), std::string::npos) << j;
    EXPECT_NE(j.find("\"interchange_control\": null"), std::string::npos) << j;
    EXPECT_NE(j.find("\"sent\": []"), std::string::npos) << j;
}

// --- FileIngestor -----------------------------------------------------------------------------------

namespace {

class RecordingSink final : public IClaimSink {
public:
    void SendAll(const std::vector<ClaimMessage>& messages) override {
        attempts.push_back(messages);
        if (fail) throw std::runtime_error("simulated MSMQ failure");
        batches.push_back(messages);
    }
    std::vector<std::vector<ClaimMessage>> attempts;  // every call
    std::vector<std::vector<ClaimMessage>> batches;   // the committed ones
    bool fail = false;
};

std::string Slurp(const fs::path& p) { return hctest::ReadTextFile(p); }

std::vector<std::string> Names(const fs::path& dir) {
    std::vector<std::string> out;
    for (const auto& e : fs::directory_iterator(dir)) out.push_back(WideToUtf8(e.path().filename().wstring()));
    std::sort(out.begin(), out.end());
    return out;
}

class FileIngestorTest : public ::testing::Test {
protected:
    hctest::TempDir root;
    std::unique_ptr<SqliteClaimStore> store = hctest::MemoryStore(false);
    std::unique_ptr<Logger> log = hctest::QuietLogger("FileIngest");
    RecordingSink sink;
    std::int64_t now = 1'794'564'900'123;  // 2026-11-13 10:15:00.123 UTC
    Settings settings = MakeSettings();
    FileIngestor ingestor{*store, sink, *log, settings, [this] { return now++; }};

    Settings MakeSettings() {
        Settings s;
        s.inbox = root.path() / "inbox";
        s.processing = root.path() / "processing";
        s.archive = root.path() / "archive";
        s.rejected = root.path() / "rejected";
        return s;
    }
    void SetUp() override { ingestor.EnsureFolders(); }

    void Drop(const std::string& name, const std::string& content) {
        std::ofstream(settings.inbox / Utf8ToWide(name), std::ios::binary) << content;
    }

    // First poll sees the file, the second takes it (size and time unchanged).
    std::vector<FileResult> DropAndIngest(const std::string& name, const std::string& content) {
        Drop(name, content);
        auto first = ingestor.Poll();
        EXPECT_TRUE(first.empty()) << "a new file is never taken on the poll that first sees it";
        return ingestor.Poll();
    }

    std::int64_t Count(const std::string& sql) {
        auto s = store->db().Prepare(sql);
        EXPECT_TRUE(s.Step());
        return s.Int64(0);
    }
};

}  // namespace

TEST_F(FileIngestorTest, EnsureFoldersCreatesAllFour) {
    for (const auto* d : {&settings.inbox, &settings.processing, &settings.archive, &settings.rejected}) {
        EXPECT_TRUE(fs::is_directory(*d));
    }
}

TEST_F(FileIngestorTest, AcceptedFileGoesToArchiveWithItsAck) {
    const auto results = DropAndIngest("batch1.837", tf::kDesignExample);
    ASSERT_EQ(results.size(), 1u);
    const auto& r = results[0];
    EXPECT_EQ(r.status, "ACCEPTED");
    EXPECT_EQ(r.claims_sent, 1);
    EXPECT_EQ(r.stored_name.substr(19), "batch1.837");

    // Folders: only archive holds the file and its ack.
    EXPECT_TRUE(Names(settings.inbox).empty());
    EXPECT_TRUE(Names(settings.processing).empty());
    EXPECT_TRUE(Names(settings.rejected).empty());
    EXPECT_EQ(Names(settings.archive), (std::vector<std::string>{r.stored_name, r.stored_name + ".ack.json"}));
    EXPECT_EQ(Slurp(settings.archive / r.stored_name), tf::kDesignExample) << "the file is moved unchanged";

    // MSMQ: one transaction with one ClaimSubmit, built per the section 6.4.1 mapping.
    ASSERT_EQ(sink.batches.size(), 1u);
    ASSERT_EQ(sink.batches[0].size(), 1u);
    const auto& m = sink.batches[0][0];
    const std::string sha = digest::Sha256Hex(
        {reinterpret_cast<const std::uint8_t*>(tf::kDesignExample), std::strlen(tf::kDesignExample)});
    EXPECT_EQ(m.correlation_id, digest::ClaimCorrelationId(sha, 1));
    ASSERT_EQ(msg::CheckEnvelope(m.body, msg::MsgType::ClaimSubmit), msg::EnvelopeError::Ok);
    const auto h = msg::ReadHeader(m.body);
    EXPECT_EQ(msg::GetField(h.correlation_id), m.correlation_id);
    const auto b = msg::DecodeBody<msg::ClaimBody>(m.body);
    EXPECT_EQ(msg::GetField(b.claim_id), "CLM-000123");
    EXPECT_EQ(msg::GetField(b.patient_id), "P-1001");
    EXPECT_EQ(msg::GetField(b.provider_npi), "1234567893");
    EXPECT_EQ(msg::GetField(b.payer_code), "PAYER-A");
    EXPECT_EQ(msg::GetField(b.service_date), "20261105");
    EXPECT_EQ(msg::GetField(b.cpt_code), "99213");
    EXPECT_EQ(msg::GetField(b.icd10_code), "J06.9");
    EXPECT_EQ(b.units, 1);
    EXPECT_EQ(b.billed_amount_cents, 15000);

    // Database.
    const auto f = store->GetIngestFileByStoredName(r.stored_name);
    ASSERT_TRUE(f);
    EXPECT_EQ(f->status, "ACCEPTED");
    EXPECT_EQ(f->original_name, "batch1.837");
    EXPECT_EQ(f->sha256, sha);
    EXPECT_EQ(f->size_bytes, static_cast<std::int64_t>(std::strlen(tf::kDesignExample)));
    EXPECT_EQ(f->interchange_control, "000000001");
    EXPECT_EQ(f->claims_total, 1);
    EXPECT_FALSE(f->error_code);
    EXPECT_TRUE(f->completed_utc);
    const auto claims = store->GetIngestClaims(f->file_id);
    ASSERT_EQ(claims.size(), 1u);
    EXPECT_EQ(claims[0].outcome, "SENT");
    EXPECT_EQ(claims[0].correlation_id, m.correlation_id);
    EXPECT_EQ(claims[0].segment_no, 11);

    // The ack.
    const std::string ackj = Slurp(settings.archive / (r.stored_name + ".ack.json"));
    EXPECT_EQ(ackj, ack::BuildJson(*f, claims));
    EXPECT_NE(ackj.find("\"status\": \"ACCEPTED\""), std::string::npos);
}

TEST_F(FileIngestorTest, PartialFileSendsOnlyTheGoodClaims) {
    const auto text = tf::File({tf::Claim{.id = "CLM-000001"}, tf::Claim{.id = "CLM-000002", .units = "0"},
                                tf::Claim{.id = "CLM-000003"}});
    const auto results = DropAndIngest("mixed.837", text);
    ASSERT_EQ(results.size(), 1u);
    EXPECT_EQ(results[0].status, "PARTIAL");
    EXPECT_EQ(results[0].claims_sent, 2);
    EXPECT_EQ(results[0].claims_rejected, 1);
    ASSERT_EQ(sink.batches.size(), 1u);
    ASSERT_EQ(sink.batches[0].size(), 2u);
    EXPECT_EQ(msg::GetField(msg::DecodeBody<msg::ClaimBody>(sink.batches[0][1].body).claim_id), "CLM-000003");

    const auto f = store->GetIngestFileByStoredName(results[0].stored_name);
    const auto claims = store->GetIngestClaims(f->file_id);
    ASSERT_EQ(claims.size(), 3u);
    EXPECT_EQ(claims[1].outcome, "REJECTED");
    EXPECT_EQ(claims[1].error_code, "C003");
    EXPECT_FALSE(claims[1].correlation_id);
    EXPECT_EQ(claims[2].correlation_id, sink.batches[0][1].correlation_id) << "seq 3 keeps its own ID";
    EXPECT_EQ(Names(settings.archive).size(), 2u);
}

TEST_F(FileIngestorTest, FileLevelErrorRejectsTheWholeFile) {
    const auto results = DropAndIngest("broken.837", tf::File(std::vector<tf::Claim>{tf::Claim{}}, tf::Envelope{.se01 = "99"}));
    ASSERT_EQ(results.size(), 1u);
    EXPECT_EQ(results[0].status, "REJECTED");
    EXPECT_EQ(results[0].error_code, "F004");
    EXPECT_TRUE(sink.attempts.empty()) << "nothing reaches the queue";
    EXPECT_TRUE(Names(settings.archive).empty());
    EXPECT_EQ(Names(settings.rejected).size(), 2u);

    const auto f = store->GetIngestFileByStoredName(results[0].stored_name);
    EXPECT_EQ(f->error_code, "F004");
    EXPECT_NE(f->detail->find("segment "), std::string::npos) << *f->detail;
    EXPECT_EQ(f->claims_total, 0);
    EXPECT_TRUE(store->GetIngestClaims(f->file_id).empty());
    const std::string ackj = Slurp(settings.rejected / (results[0].stored_name + ".ack.json"));
    EXPECT_NE(ackj.find("\"code\": \"F004\""), std::string::npos) << ackj;
}

TEST_F(FileIngestorTest, FileWhoseClaimsAllFailIsRejectedWithoutAFileError) {
    const auto results = DropAndIngest("allbad.837", tf::File(std::vector<tf::Claim>{tf::Claim{.lines = 2}}));
    ASSERT_EQ(results.size(), 1u);
    EXPECT_EQ(results[0].status, "REJECTED");
    EXPECT_EQ(results[0].error_code, "");
    EXPECT_TRUE(sink.attempts.empty());
    const auto f = store->GetIngestFileByStoredName(results[0].stored_name);
    EXPECT_EQ(f->detail, "every claim in the file was rejected");
    EXPECT_EQ(f->claims_rejected, 1);
    EXPECT_EQ(Names(settings.rejected).size(), 2u);
}

TEST_F(FileIngestorTest, FileWithoutClaimsIsRejected) {
    const auto results = DropAndIngest("empty.837", tf::File(std::vector<std::string>{"HL*1**20*1"}));
    ASSERT_EQ(results.size(), 1u);
    EXPECT_EQ(results[0].status, "REJECTED");
    EXPECT_EQ(store->GetIngestFileByStoredName(results[0].stored_name)->detail, "the file has no claims");
}

TEST_F(FileIngestorTest, F009SameContentTwiceIsADuplicate) {
    ASSERT_EQ(DropAndIngest("first.837", tf::kDesignExample).at(0).status, "ACCEPTED");
    const auto second = DropAndIngest("second.837", tf::kDesignExample);
    ASSERT_EQ(second.size(), 1u);
    EXPECT_EQ(second[0].status, "REJECTED");
    EXPECT_EQ(second[0].error_code, "F009");
    EXPECT_EQ(sink.batches.size(), 1u) << "the claims are not sent again";
    const auto f = store->GetIngestFileByStoredName(second[0].stored_name);
    EXPECT_NE(f->detail->find("first.837"), std::string::npos) << *f->detail;
}

// --- F010 and C009: resends that are not byte-identical -----------------------------------------

namespace {
std::string Ctl(const std::string& isa13, std::vector<tf::Claim> claims) {
    return tf::File(std::move(claims), tf::Envelope{.isa13 = isa13});
}
}  // namespace

TEST_F(FileIngestorTest, F010SameControlNumberWithSmallChangesIsRejected) {
    ASSERT_EQ(DropAndIngest("monday.837", Ctl("000000777", {tf::Claim{}})).at(0).status, "ACCEPTED");
    const auto second = DropAndIngest("monday-fixed.837", Ctl("000000777", {tf::Claim{.amount = "151"}}));
    ASSERT_EQ(second.size(), 1u);
    EXPECT_EQ(second[0].status, "REJECTED");
    EXPECT_EQ(second[0].error_code, "F010") << "different bytes (not F009), same interchange";
    EXPECT_EQ(sink.batches.size(), 1u) << "nothing of the second file is sent";
    const auto f = store->GetIngestFileByStoredName(second[0].stored_name);
    EXPECT_NE(f->detail->find("000000777"), std::string::npos) << *f->detail;
    EXPECT_NE(f->detail->find("monday.837"), std::string::npos) << *f->detail;
}

TEST_F(FileIngestorTest, F010OnlyCountsFilesThatWereTakenIn) {
    const auto bad = tf::File(std::vector<tf::Claim>{tf::Claim{}}, tf::Envelope{.isa13 = "000000888", .ge02 = "9"});
    EXPECT_EQ(DropAndIngest("bad.837", bad).at(0).error_code, "F003");
    EXPECT_EQ(DropAndIngest("fixed.837", Ctl("000000888", {tf::Claim{}})).at(0).status, "ACCEPTED")
        << "a rejected file's control number can be used again once the file is fixed";
}

TEST_F(FileIngestorTest, C009RegeneratedResendIsStoppedClaimByClaim) {
    ASSERT_EQ(DropAndIngest("first.837", Ctl("000000001", {tf::Claim{.id = "CLM-000201"}, tf::Claim{.id = "CLM-000202"}}))
                  .at(0).status, "ACCEPTED");
    // A new envelope (so neither F009 nor F010) carrying the same claims, one amount changed.
    const auto again = DropAndIngest(
        "regenerated.837", Ctl("000000002", {tf::Claim{.id = "CLM-000201"}, tf::Claim{.id = "CLM-000202", .amount = "151"}}));
    ASSERT_EQ(again.size(), 1u);
    EXPECT_EQ(again[0].status, "REJECTED");
    EXPECT_EQ(again[0].error_code, "") << "a claim-level verdict, not a file error";
    EXPECT_EQ(again[0].claims_sent, 0);
    EXPECT_EQ(sink.batches.size(), 1u) << "no claim reaches Intake a second time";
    const auto f = store->GetIngestFileByStoredName(again[0].stored_name);
    EXPECT_EQ(f->detail, "every claim in the file was rejected");
    const auto rows = store->GetIngestClaims(f->file_id);
    ASSERT_EQ(rows.size(), 2u);
    for (const auto& r : rows) {
        EXPECT_EQ(r.outcome, "REJECTED");
        EXPECT_EQ(r.error_code, "C009") << r.claim_id;
        EXPECT_NE(r.detail->find("first.837"), std::string::npos) << *r.detail;
    }
    EXPECT_NE(rows[1].detail->find("claim 2"), std::string::npos) << *rows[1].detail;
}

TEST_F(FileIngestorTest, C009LetsTheNewClaimsOfAFileThrough) {
    ASSERT_EQ(DropAndIngest("first.837", Ctl("000000001", {tf::Claim{.id = "CLM-000301"}})).at(0).status, "ACCEPTED");
    const auto mixed =
        DropAndIngest("mixed.837", Ctl("000000002", {tf::Claim{.id = "clm-000301 "}, tf::Claim{.id = "CLM-000302"}}));
    EXPECT_EQ(mixed.at(0).status, "PARTIAL");
    EXPECT_EQ(mixed.at(0).claims_sent, 1);
    const auto rows = store->GetIngestClaims(store->GetIngestFileByStoredName(mixed[0].stored_name)->file_id);
    EXPECT_EQ(rows.at(0).error_code, "C009") << "compared trimmed and upper-cased, as Intake stores it";
    EXPECT_EQ(rows.at(1).outcome, "SENT");
}

TEST_F(FileIngestorTest, C009IgnoresAClaimThatWasNeverSent) {
    // The first time the claim failed the gate (two lines), so it never reached the pipeline.
    EXPECT_EQ(DropAndIngest("bad.837", Ctl("000000001", {tf::Claim{.id = "CLM-000401", .lines = 2}})).at(0).status,
              "REJECTED");
    EXPECT_EQ(DropAndIngest("good.837", Ctl("000000002", {tf::Claim{.id = "CLM-000401"}})).at(0).status, "ACCEPTED");
}

TEST_F(FileIngestorTest, ARejectedFileCanBeDroppedAgain) {
    const auto bad = tf::File(std::vector<tf::Claim>{tf::Claim{}}, tf::Envelope{.ge02 = "9"});
    EXPECT_EQ(DropAndIngest("a.837", bad).at(0).error_code, "F003");
    EXPECT_EQ(DropAndIngest("a.837", bad).at(0).error_code, "F003") << "not F009: nothing of it was ingested";
}

TEST_F(FileIngestorTest, F007FileTooLargeIsNotRead) {
    settings.max_file_bytes = 100;
    FileIngestor small{*store, sink, *log, settings, [this] { return now++; }};
    Drop("big.837", tf::kDesignExample);
    small.Poll();
    const auto results = small.Poll();
    ASSERT_EQ(results.size(), 1u);
    EXPECT_EQ(results[0].error_code, "F007");
}

TEST_F(FileIngestorTest, F007TooManyClaims) {
    settings.max_claims_per_file = 1;
    FileIngestor small{*store, sink, *log, settings, [this] { return now++; }};
    Drop("two.837", tf::File({tf::Claim{.id = "CLM-000001"}, tf::Claim{.id = "CLM-000002"}}));
    small.Poll();
    EXPECT_EQ(small.Poll().at(0).error_code, "F007");
}

TEST_F(FileIngestorTest, AGrowingFileIsNotTakenUntilItStopsChanging) {
    const std::string text = tf::kDesignExample;
    Drop("slow.837", text.substr(0, 200));
    EXPECT_TRUE(ingestor.Poll().empty());
    std::ofstream(settings.inbox / "slow.837", std::ios::binary | std::ios::app) << text.substr(200);
    EXPECT_TRUE(ingestor.Poll().empty()) << "changed since the last poll";
    EXPECT_EQ(Names(settings.inbox), (std::vector<std::string>{"slow.837"}));
    const auto results = ingestor.Poll();
    ASSERT_EQ(results.size(), 1u);
    EXPECT_EQ(results[0].status, "ACCEPTED") << "read whole, not half-way";
}

TEST_F(FileIngestorTest, AFileSomeoneHasOpenIsNotTaken) {
    Drop("open.837", tf::kDesignExample);
    const fs::path p = settings.inbox / "open.837";
    HANDLE h = CreateFileW(p.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr, OPEN_EXISTING,
                           FILE_ATTRIBUTE_NORMAL, nullptr);
    ASSERT_NE(h, INVALID_HANDLE_VALUE);
    EXPECT_TRUE(ingestor.Poll().empty());
    EXPECT_TRUE(ingestor.Poll().empty()) << "unchanged, but still open";
    CloseHandle(h);
    EXPECT_EQ(ingestor.Poll().size(), 1u);
}

TEST_F(FileIngestorTest, FilesMatchingNoPatternAreLeftAlone) {
    Drop("notes.txt", "hello");
    Drop("batch.837.tmp", tf::kDesignExample);
    ingestor.Poll();
    ingestor.Poll();
    EXPECT_EQ(Names(settings.inbox), (std::vector<std::string>{"batch.837.tmp", "notes.txt"}));
    EXPECT_EQ(Count("SELECT COUNT(*) FROM ingest_files"), 0);
}

TEST_F(FileIngestorTest, SeveralFilesInOnePollAreTakenInNameOrder) {
    Drop("b.837", tf::File(std::vector<tf::Claim>{tf::Claim{.id = "CLM-000002"}}));
    Drop("a.837", tf::File(std::vector<tf::Claim>{tf::Claim{.id = "CLM-000001"}}));
    ingestor.Poll();
    const auto results = ingestor.Poll();
    ASSERT_EQ(results.size(), 2u);
    EXPECT_EQ(results[0].stored_name.substr(19), "a.837");
    EXPECT_EQ(results[1].stored_name.substr(19), "b.837");
    EXPECT_NE(results[0].stored_name, results[1].stored_name);
}

TEST_F(FileIngestorTest, NonAsciiFileNamesWork) {
    const auto results = DropAndIngest("caf\xC3\xA9 batch.837", tf::kDesignExample);  // "café batch.837"
    ASSERT_EQ(results.size(), 1u);
    EXPECT_EQ(results[0].status, "ACCEPTED");
    EXPECT_EQ(store->GetIngestFileByStoredName(results[0].stored_name)->original_name, "caf\xC3\xA9 batch.837");
    EXPECT_TRUE(fs::exists(settings.archive / Utf8ToWide(results[0].stored_name)));
}

TEST_F(FileIngestorTest, StopRequestLeavesInboxFilesForLater) {
    Drop("a.837", tf::kDesignExample);
    ingestor.Poll();
    EXPECT_TRUE(ingestor.Poll([] { return true; }).empty());
    EXPECT_EQ(Names(settings.inbox).size(), 1u);
    EXPECT_EQ(ingestor.Poll().size(), 1u);
}

// --- failures and crash recovery (section 6.4.3) -------------------------------------------------------

TEST_F(FileIngestorTest, MsmqFailureKeepsTheFileInProcessingAndTheNextPollRetries) {
    sink.fail = true;
    EXPECT_TRUE(DropAndIngest("a.837", tf::kDesignExample).empty());
    const auto stuck = Names(settings.processing);
    ASSERT_EQ(stuck.size(), 1u);
    EXPECT_EQ(store->GetIngestFileByStoredName(stuck[0])->status, "PROCESSING");
    EXPECT_TRUE(Names(settings.archive).empty());

    sink.fail = false;
    const auto results = ingestor.Poll();
    ASSERT_EQ(results.size(), 1u);
    EXPECT_EQ(results[0].stored_name, stuck[0]);
    EXPECT_EQ(results[0].status, "ACCEPTED");
    ASSERT_EQ(sink.attempts.size(), 2u);
    EXPECT_EQ(sink.attempts[0][0].correlation_id, sink.attempts[1][0].correlation_id) << "same IDs on the retry";
    EXPECT_EQ(Count("SELECT COUNT(*) FROM ingest_files"), 1) << "the retry reuses the row";
}

TEST_F(FileIngestorTest, CrashAfterQueueCommitResendsWithTheSameCorrelationIds) {
    ingestor.SetAfterQueueCommit([](const std::string&) { throw std::runtime_error("simulated crash"); });
    EXPECT_TRUE(DropAndIngest("a.837", tf::kDesignExample).empty());
    ASSERT_EQ(sink.batches.size(), 1u) << "the claims were committed to MSMQ";
    const auto stuck = Names(settings.processing);
    ASSERT_EQ(stuck.size(), 1u);
    EXPECT_EQ(store->GetIngestFileByStoredName(stuck[0])->status, "PROCESSING") << "SQLite never committed";

    // "Restart": a new ingestor (fresh in-memory state), no hook.
    FileIngestor restarted{*store, sink, *log, settings, [this] { return now++; }};
    const auto results = restarted.Poll();
    ASSERT_EQ(results.size(), 1u);
    EXPECT_EQ(results[0].status, "ACCEPTED");
    ASSERT_EQ(sink.batches.size(), 2u) << "sent again; Intake's idempotency check stops a second claim row";
    EXPECT_EQ(sink.batches[0][0].correlation_id, sink.batches[1][0].correlation_id);
}

TEST_F(FileIngestorTest, CrashAfterTheDatabaseCommitOnlyFinishesTheMove) {
    const auto first = DropAndIngest("a.837", tf::kDesignExample);
    ASSERT_EQ(first.size(), 1u);
    const std::string stored = first[0].stored_name;
    const std::string ack_before = Slurp(settings.archive / (stored + ".ack.json"));

    // Put the state back to "committed in SQLite, still in processing, no ack".
    fs::rename(settings.archive / stored, settings.processing / stored);
    fs::remove(settings.archive / (stored + ".ack.json"));

    FileIngestor restarted{*store, sink, *log, settings, [this] { return now++; }};
    const auto results = restarted.Poll();
    ASSERT_EQ(results.size(), 1u);
    EXPECT_EQ(results[0].status, "ACCEPTED");
    EXPECT_EQ(sink.batches.size(), 1u) << "nothing sent again";
    EXPECT_EQ(Slurp(settings.archive / (stored + ".ack.json")), ack_before) << "the ack comes from the database";
    EXPECT_TRUE(Names(settings.processing).empty());
}

TEST_F(FileIngestorTest, AFileInProcessingWithoutARowIsProcessed) {
    // Crash between the move to processing\ and the INSERT.
    std::ofstream(settings.processing / "20261113T090000000_lost.837", std::ios::binary) << tf::kDesignExample;
    const auto results = ingestor.Poll();
    ASSERT_EQ(results.size(), 1u);
    EXPECT_EQ(results[0].status, "ACCEPTED");
    EXPECT_EQ(store->GetIngestFileByStoredName("20261113T090000000_lost.837")->original_name, "lost.837");
}

// --- schema safety nets ------------------------------------------------------------------------------

TEST_F(FileIngestorTest, SchemaRefusesInconsistentRows) {
    IngestFile f;
    f.original_name = "x.837";
    f.stored_name = "s1";
    f.sha256 = "ab";
    f.received_utc = 1;
    const auto id = store->InsertIngestFile(f);
    f.file_id = id;
    f.status = "ACCEPTED";  // ACCEPTED with no claims sent and no completed_utc
    EXPECT_THROW(store->UpdateIngestFile(f), SqliteError);
    f.completed_utc = 2;
    f.claims_total = 2;
    f.claims_sent = 1;  // total != sent + rejected
    EXPECT_THROW(store->UpdateIngestFile(f), SqliteError);

    IngestClaim c{id, 1, "CLM-1", {}, "SENT", {}, {}, 1};  // SENT without a correlation ID
    EXPECT_THROW(store->ReplaceIngestClaims(id, {c}), SqliteError);
    c = IngestClaim{id, 1, "CLM-1", {}, "REJECTED", {}, {}, 1};  // REJECTED without a code
    EXPECT_THROW(store->ReplaceIngestClaims(id, {c}), SqliteError);

    IngestFile dup = f;
    dup.status = "PROCESSING";
    dup.completed_utc.reset();
    dup.claims_total = dup.claims_sent = 0;
    EXPECT_THROW(store->InsertIngestFile(dup), SqliteError) << "stored_name is unique";
}

TEST_F(FileIngestorTest, StoreUpdateOfAMissingRowThrows) {
    IngestFile f;
    f.file_id = 999;
    f.status = "REJECTED";
    f.completed_utc = 1;
    EXPECT_THROW(store->UpdateIngestFile(f), StoreError);
}
