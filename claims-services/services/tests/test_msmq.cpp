// Integration tests for msmq.h against the real local MSMQ service.
// Each test uses its own temporary private queue, so the claims.* queues are never touched.
#include <gtest/gtest.h>

#include <windows.h>
#include <transact.h>  // mq.h needs ITransaction; WIN32_LEAN_AND_MEAN leaves it out
#include <mq.h>

#include "messages.h"
#include "msmq.h"
#include "test_support.h"
#include "util.h"

using namespace hc;

namespace {

class MsmqTest : public ::testing::Test {
protected:
    void SetUp() override {
        if (!hctest::MsmqRunning()) GTEST_SKIP() << "MSMQ service is not running";
        path_ = ".\\private$\\hctest." + NewGuidString().substr(0, 8);
        MsmqQueue::Create(path_, true, "hctest");
    }
    void TearDown() override {
        if (!path_.empty() && MsmqQueue::Exists(path_)) MsmqQueue::Delete(path_);
    }

    MsmqQueue Sender() { return MsmqQueue::Open(path_, QueueAccess::Send); }
    MsmqQueue Receiver() { return MsmqQueue::Open(path_, QueueAccess::Receive); }

    static OutgoingMessage Msg(const std::vector<std::uint8_t>& body, const std::string& label = "ClaimSubmit") {
        return {body, label, msg::CorrelationIdToMsmq("00112233-4455-6677-8899-aabbccddeeff"), 1};
    }

    std::string path_;
};

}  // namespace

TEST_F(MsmqTest, CreateExistsDelete) {
    EXPECT_TRUE(MsmqQueue::Exists(path_));
    EXPECT_FALSE(MsmqQueue::Exists(".\\private$\\hctest.does-not-exist"));
    EXPECT_THROW(MsmqQueue::Create(path_, true), MsmqError);  // already exists
}

TEST_F(MsmqTest, OpenMissingQueueThrows) {
    EXPECT_THROW(MsmqQueue::Open(".\\private$\\hctest.does-not-exist", QueueAccess::Send), MsmqError);
}

TEST_F(MsmqTest, SendReceivePreservesEverySpecProperty) {
    // Section 3: raw bytes body, body type VT_ARRAY|VT_UI1, label, correlation ID, app-specific.
    std::vector<std::uint8_t> body(256);
    for (std::size_t i = 0; i < body.size(); ++i) body[i] = static_cast<std::uint8_t>(i);  // includes 0x00
    Sender().Send(Msg(body, "ClaimResult:REJECTED"));

    const auto m = Receiver().Receive(2000);
    ASSERT_TRUE(m);
    EXPECT_EQ(m->body, body);
    EXPECT_EQ(m->body_type, static_cast<std::uint32_t>(VT_ARRAY | VT_UI1));
    EXPECT_EQ(m->body_type, kBodyTypeBytes);
    EXPECT_EQ(m->label, "ClaimResult:REJECTED");
    EXPECT_EQ(msg::CorrelationIdFromMsmq(m->correlation_id), "00112233-4455-6677-8899-aabbccddeeff");
    EXPECT_EQ(m->app_specific, 1u);
    EXPECT_NE(m->IdText().find('\\'), std::string::npos);
}

TEST_F(MsmqTest, RealClaimMessageRoundTrip) {
    msg::ClaimBody c{};
    msg::SetField(c.claim_id, "CLM-000123");
    c.units = 1;
    c.billed_amount_cents = 15000;
    const auto raw = msg::Encode(msg::MakeHeader(msg::MsgType::ClaimSubmit, "00112233-4455-6677-8899-aabbccddeeff", 1), c);
    Sender().Send(Msg(raw));
    const auto m = Receiver().Receive(2000);
    ASSERT_TRUE(m);
    EXPECT_EQ(msg::CheckEnvelope(m->body, msg::MsgType::ClaimSubmit), msg::EnvelopeError::Ok);
    EXPECT_EQ(msg::GetField(msg::DecodeBody<msg::ClaimBody>(m->body).claim_id), "CLM-000123");
}

TEST_F(MsmqTest, ReceiveTimesOutOnEmptyQueue) {
    const auto start = GetTickCount64();
    EXPECT_FALSE(Receiver().Receive(200));
    EXPECT_GE(GetTickCount64() - start, 150u);
}

TEST_F(MsmqTest, PeekDoesNotRemove) {
    Sender().Send(Msg({1, 2, 3}));
    auto peeker = MsmqQueue::Open(path_, QueueAccess::Peek);
    EXPECT_TRUE(peeker.Peek(1000));
    EXPECT_TRUE(peeker.Peek(1000));
    EXPECT_TRUE(Receiver().Receive(1000));
    EXPECT_FALSE(peeker.Peek(0));
}

TEST_F(MsmqTest, FifoOrder) {
    auto s = Sender();
    for (std::uint8_t i = 1; i <= 5; ++i) s.Send(Msg({i}));
    auto r = Receiver();
    for (std::uint8_t i = 1; i <= 5; ++i) {
        const auto m = r.Receive(1000);
        ASSERT_TRUE(m);
        EXPECT_EQ(m->body, std::vector<std::uint8_t>{i});
    }
}

TEST_F(MsmqTest, AbortedReceiveReturnsMessageToQueue) {
    // Section 7: abort -> the message is redelivered.
    Sender().Send(Msg({42}));
    auto r = Receiver();
    {
        MsmqTransaction tx;
        ASSERT_TRUE(r.Receive(1000, &tx));
        tx.Abort();
    }
    const auto again = r.Receive(1000);
    ASSERT_TRUE(again);
    EXPECT_EQ(again->body, std::vector<std::uint8_t>{42});
}

TEST_F(MsmqTest, DestructorAbortsUncommittedTransaction) {
    Sender().Send(Msg({7}));
    auto r = Receiver();
    {
        MsmqTransaction tx;
        ASSERT_TRUE(r.Receive(1000, &tx));
        // no Commit: simulates an exception inside the handler
    }
    EXPECT_TRUE(r.Receive(1000));
}

TEST_F(MsmqTest, CommittedReceiveAndSendAreAtomic) {
    // One transaction: receive the input and send the output (section 7).
    const std::string out_path = ".\\private$\\hctest.out." + NewGuidString().substr(0, 8);
    MsmqQueue::Create(out_path, true);
    struct Cleanup {
        std::string p;
        ~Cleanup() { MsmqQueue::Delete(p); }
    } cleanup{out_path};

    Sender().Send(Msg({1}));
    auto in = Receiver();
    auto out = MsmqQueue::Open(out_path, QueueAccess::Send);
    auto out_reader = MsmqQueue::Open(out_path, QueueAccess::Receive);

    {   // aborted: input comes back, output never appears
        MsmqTransaction tx;
        ASSERT_TRUE(in.Receive(1000, &tx));
        out.Send(Msg({2}), &tx);
        tx.Abort();
    }
    EXPECT_FALSE(out_reader.Receive(200));

    {   // committed: input gone, output visible
        MsmqTransaction tx;
        ASSERT_TRUE(in.Receive(1000, &tx));
        out.Send(Msg({2}), &tx);
        tx.Commit();
    }
    EXPECT_FALSE(in.Receive(200));
    const auto m = out_reader.Receive(1000);
    ASSERT_TRUE(m);
    EXPECT_EQ(m->body, std::vector<std::uint8_t>{2});
}

TEST_F(MsmqTest, SentInsideUncommittedTransactionIsInvisible) {
    auto s = Sender();
    MsmqTransaction tx;
    s.Send(Msg({9}), &tx);
    EXPECT_FALSE(Receiver().Receive(200));
    tx.Commit();
    EXPECT_TRUE(Receiver().Receive(1000));
}

TEST_F(MsmqTest, FinishedTransactionCannotBeReused) {
    MsmqTransaction tx;
    tx.Commit();
    EXPECT_FALSE(tx.active());
    EXPECT_THROW(Sender().Send(Msg({1}), &tx), std::logic_error);
    EXPECT_THROW(Receiver().Receive(0, &tx), std::logic_error);
    EXPECT_THROW(tx.Commit(), std::logic_error);
}

TEST_F(MsmqTest, LargeBodyGrowsReceiveBuffer) {
    std::vector<std::uint8_t> big(100 * 1024);
    for (std::size_t i = 0; i < big.size(); ++i) big[i] = static_cast<std::uint8_t>(i * 31);
    Sender().Send(Msg(big));
    const auto m = Receiver().Receive(2000);
    ASSERT_TRUE(m);
    EXPECT_EQ(m->body, big);
}

TEST_F(MsmqTest, EmptyBodyAndLongLabel) {
    Sender().Send(Msg({}, std::string(400, 'L')));
    const auto m = Receiver().Receive(1000);
    ASSERT_TRUE(m);
    EXPECT_TRUE(m->body.empty());
    // Truncated to 249 (the limit includes the NUL), not rejected.
    EXPECT_EQ(m->label.size(), static_cast<std::size_t>(MQ_MAX_MSG_LABEL_LEN - 1));
}

TEST_F(MsmqTest, LabelAtExactLimit) {
    const std::string label(MQ_MAX_MSG_LABEL_LEN - 1, 'x');
    Sender().Send(Msg({1}, label));
    const auto m = Receiver().Receive(1000);
    ASSERT_TRUE(m);
    EXPECT_EQ(m->label, label);
}

TEST_F(MsmqTest, PurgeEmptiesQueue) {
    auto s = Sender();
    for (std::uint8_t i = 0; i < 3; ++i) s.Send(Msg({i}));
    EXPECT_EQ(MsmqQueue::Purge(path_), 3u);
    EXPECT_FALSE(Receiver().Receive(0));
}

TEST(MsmqMessageId, Format) {
    MsmqMessageId id{};
    const auto guid = msg::CorrelationIdToMsmq("00112233-4455-6677-8899-aabbccddeeff");
    std::memcpy(id.data(), guid.data(), 16);
    const std::uint32_t n = 12345;
    std::memcpy(id.data() + 16, &n, 4);
    EXPECT_EQ(FormatMessageId(id), "00112233-4455-6677-8899-aabbccddeeff\\12345");
}
