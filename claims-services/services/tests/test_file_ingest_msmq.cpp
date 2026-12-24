// Integration tests for ClaimFileIngestSvc's MSMQ side (DESIGN.md sections 3 and 6.4.3),
// against a temporary private queue standing in for harbor.claims.intake.
#include <gtest/gtest.h>

#include <filesystem>
#include <fstream>

#include "digest.h"
#include "edi_test_files.h"
#include "ingestor.h"
#include "messages.h"
#include "msmq.h"
#include "test_support.h"
#include "util.h"

using namespace hc;
using namespace hc::ingest;
namespace tf = hctest::edi;

namespace {

class FileIngestMsmqTest : public ::testing::Test {
protected:
    void SetUp() override {
        if (!hctest::MsmqRunning()) GTEST_SKIP() << "MSMQ service is not running";
        path_ = ".\\private$\\hctest.ingest." + NewGuidString().substr(0, 8);
        MsmqQueue::Create(path_, true, "hctest");
    }
    void TearDown() override {
        if (!path_.empty() && MsmqQueue::Exists(path_)) MsmqQueue::Delete(path_);
    }

    std::vector<ReceivedMessage> ReceiveAll() {
        auto q = MsmqQueue::Open(path_, QueueAccess::Receive);
        std::vector<ReceivedMessage> out;
        while (auto m = q.Receive(500)) out.push_back(std::move(*m));
        return out;
    }

    static ClaimMessage Claim(const std::string& claim_id, const std::string& corr) {
        msg::ClaimBody b{};
        msg::SetField(b.claim_id, claim_id);
        b.units = 1;
        return {msg::Encode(msg::MakeHeader(msg::MsgType::ClaimSubmit, corr, 1), b), corr};
    }

    std::string path_;
};

}  // namespace

TEST_F(FileIngestMsmqTest, SinkSendsEveryClaimWithTheSection3Properties) {
    MsmqClaimSink sink(MsmqQueue::Open(path_, QueueAccess::Send));
    const std::string c1 = "3f2a0000-0000-4000-8000-000000000001";
    const std::string c2 = "3f2a0000-0000-4000-8000-000000000002";
    sink.SendAll({Claim("CLM-000001", c1), Claim("CLM-000002", c2)});

    const auto got = ReceiveAll();
    ASSERT_EQ(got.size(), 2u);
    for (std::size_t i = 0; i < got.size(); ++i) {
        EXPECT_EQ(got[i].label, "ClaimSubmit");
        EXPECT_EQ(got[i].app_specific, 1u);
        EXPECT_EQ(msg::CheckEnvelope(got[i].body, msg::MsgType::ClaimSubmit), msg::EnvelopeError::Ok);
    }
    EXPECT_EQ(got[0].correlation_id, msg::CorrelationIdToMsmq(c1));
    EXPECT_EQ(got[1].correlation_id, msg::CorrelationIdToMsmq(c2));
    EXPECT_EQ(msg::GetField(msg::DecodeBody<msg::ClaimBody>(got[1].body).claim_id), "CLM-000002");
}

TEST_F(FileIngestMsmqTest, ABadMessageInTheBatchSendsNothing) {
    MsmqClaimSink sink(MsmqQueue::Open(path_, QueueAccess::Send));
    // The second message has a correlation ID that is not a GUID: building it throws inside the
    // transaction, so the first one, already sent in that transaction, must not arrive either.
    EXPECT_ANY_THROW(sink.SendAll({Claim("CLM-000001", "3f2a0000-0000-4000-8000-000000000001"),
                                   ClaimMessage{{1, 2, 3}, "not-a-guid"}}));
    EXPECT_TRUE(ReceiveAll().empty()) << "all or none";
}

TEST_F(FileIngestMsmqTest, DroppedFileReachesTheQueue) {
    hctest::TempDir root;
    Settings s;
    s.inbox = root.path() / "inbox";
    s.processing = root.path() / "processing";
    s.archive = root.path() / "archive";
    s.rejected = root.path() / "rejected";
    auto store = hctest::MemoryStore(false);
    auto log = hctest::QuietLogger("FileIngest");
    MsmqClaimSink sink(MsmqQueue::Open(path_, QueueAccess::Send));
    FileIngestor ingestor(*store, sink, *log, s);
    ingestor.EnsureFolders();

    std::ofstream(s.inbox / "batch.837", std::ios::binary)
        << tf::File({tf::Claim{.id = "CLM-000001"}, tf::Claim{.id = "CLM-000002", .lines = 2},
                     tf::Claim{.id = "CLM-000003"}});
    ingestor.Poll();
    const auto results = ingestor.Poll();
    ASSERT_EQ(results.size(), 1u);
    EXPECT_EQ(results[0].status, "PARTIAL");

    const auto got = ReceiveAll();
    ASSERT_EQ(got.size(), 2u);
    EXPECT_EQ(msg::GetField(msg::DecodeBody<msg::ClaimBody>(got[0].body).claim_id), "CLM-000001");
    EXPECT_EQ(msg::GetField(msg::DecodeBody<msg::ClaimBody>(got[1].body).claim_id), "CLM-000003");
    const auto rows = store->GetIngestClaims(store->GetIngestFileByStoredName(results[0].stored_name)->file_id);
    EXPECT_EQ(msg::CorrelationIdToMsmq(*rows[2].correlation_id), got[1].correlation_id);
}
