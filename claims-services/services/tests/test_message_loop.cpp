// Integration tests for message_loop.h against the real local MSMQ service.
// Each test uses its own temporary private queues; the claims.* queues are never touched.
#include <gtest/gtest.h>

#include <atomic>
#include <chrono>
#include <thread>

#include "message_loop.h"
#include "messages.h"
#include "test_support.h"
#include "util.h"

using namespace hc;

namespace {

// Forwards every message's body to Route::Validate. Can be told to fail the first N times
// (after sending, so we can prove the aborted send never becomes visible).
class EchoHandler final : public IMessageHandler {
public:
    void Handle(const ReceivedMessage& m, IOutput& out) override {
        ++calls;
        OutgoingMessage o{m.body, "echo:" + m.label, m.correlation_id, m.app_specific};
        out.Send(Route::Validate, o);
        if (always_fail || fail_remaining > 0) {
            if (!always_fail) --fail_remaining;
            throw std::runtime_error("simulated handler failure");
        }
    }
    std::atomic<int> calls{0};
    std::atomic<int> fail_remaining{0};
    std::atomic<bool> always_fail{false};
};

class MessageLoopTest : public ::testing::Test {
protected:
    void SetUp() override {
        if (!hctest::MsmqRunning()) GTEST_SKIP() << "MSMQ service is not running";
        const auto id = NewGuidString().substr(0, 8);
        in_ = ".\\private$\\hctest.loop-in." + id;
        out_ = ".\\private$\\hctest.loop-out." + id;
        err_ = ".\\private$\\hctest.loop-err." + id;
        MsmqQueue::Create(in_, true);
        MsmqQueue::Create(out_, true);
        MsmqQueue::Create(err_, true);
    }
    void TearDown() override {
        Stop();
        for (const auto& q : {in_, out_, err_})
            if (!q.empty() && MsmqQueue::Exists(q)) MsmqQueue::Delete(q);
    }

    void Start(MessageLoopOptions options = {200, 50}) {
        input_ = std::make_unique<MsmqQueue>(MsmqQueue::Open(in_, QueueAccess::Receive));
        output_.AddRoute(Route::Validate, MsmqQueue::Open(out_, QueueAccess::Send));
        output_.AddRoute(Route::Error, MsmqQueue::Open(err_, QueueAccess::Send));
        thread_ = std::thread([this, options] {
            try {
                RunMessageLoop(*input_, output_, handler_, heartbeat_, *log_, stop_, options);
            } catch (const std::exception& e) {
                loop_error_ = e.what();
            }
        });
    }

    // Returns how long the loop took to exit after the stop request.
    std::chrono::milliseconds Stop() {
        const auto t0 = std::chrono::steady_clock::now();
        stop_.Request();
        if (thread_.joinable()) thread_.join();
        return std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - t0);
    }

    void SendInput(const std::string& label, std::uint8_t tag) {
        const std::vector<std::uint8_t> body{tag, 0x00, 0xFF};
        MsmqQueue::Open(in_, QueueAccess::Send)
            .Send({body, label, msg::CorrelationIdToMsmq("00112233-4455-6677-8899-aabbccddeeff"), 1});
    }

    std::optional<ReceivedMessage> ReceiveOutput(std::uint32_t timeout_ms = 5000) {
        return MsmqQueue::Open(out_, QueueAccess::Receive).Receive(timeout_ms);
    }

    std::optional<ReceivedMessage> ReceiveError(std::uint32_t timeout_ms = 5000) {
        return MsmqQueue::Open(err_, QueueAccess::Receive).Receive(timeout_ms);
    }

    std::int64_t AttemptRows() {
        auto s = store_->db().Prepare("SELECT COUNT(*) FROM message_attempts");
        s.Step();
        return s.Int64(0);
    }

    std::string in_, out_, err_;
    std::unique_ptr<SqliteClaimStore> store_ = hctest::MemoryStore();
    std::unique_ptr<Logger> log_ = hctest::QuietLogger("LoopTest");
    HeartbeatWriter heartbeat_{*store_, "LoopTest", "test", 100};
    EchoHandler handler_;
    AttemptTracker tracker_{*store_, "LoopTest", "in", 3, *log_};
    StopSignal stop_;
    std::unique_ptr<MsmqQueue> input_;
    MsmqOutput output_;
    std::thread thread_;
    std::string loop_error_;
};

}  // namespace

TEST_F(MessageLoopTest, ProcessesEveryMessageAndCommitsTheSends) {
    Start();
    for (std::uint8_t i = 1; i <= 3; ++i) SendInput("m" + std::to_string(i), i);

    for (std::uint8_t i = 1; i <= 3; ++i) {
        const auto m = ReceiveOutput();
        ASSERT_TRUE(m) << "message " << int(i) << " never reached the output queue";
        EXPECT_EQ(m->body, (std::vector<std::uint8_t>{i, 0x00, 0xFF}));
        EXPECT_EQ(m->label, "echo:m" + std::to_string(i));
        EXPECT_EQ(msg::CorrelationIdFromMsmq(m->correlation_id), "00112233-4455-6677-8899-aabbccddeeff");
    }
    Stop();
    EXPECT_EQ(loop_error_, "");
    EXPECT_EQ(heartbeat_.processed(), 3);
    EXPECT_EQ(heartbeat_.failed(), 0);
    EXPECT_FALSE(MsmqQueue::Open(in_, QueueAccess::Peek).Peek(0)) << "input drained";
}

TEST_F(MessageLoopTest, FailedMessageIsRedeliveredAndItsSendsDiscarded) {
    handler_.fail_remaining = 2;
    Start();
    SendInput("poison-ish", 7);

    const auto m = ReceiveOutput();
    ASSERT_TRUE(m);
    EXPECT_EQ(m->label, "echo:poison-ish");
    EXPECT_FALSE(ReceiveOutput(500)) << "sends made inside the two aborted transactions must never appear";
    Stop();
    EXPECT_EQ(handler_.calls, 3);
    EXPECT_EQ(heartbeat_.failed(), 2);
    EXPECT_EQ(heartbeat_.processed(), 1);
}

TEST_F(MessageLoopTest, StopsPromptlyWhenIdle) {
    Start({1000, 1000});
    std::this_thread::sleep_for(std::chrono::milliseconds(300));
    const auto took = Stop();
    EXPECT_LT(took.count(), 2000) << "section 6: graceful stop within 5 s; an idle loop needs at most one timeout";
    EXPECT_EQ(loop_error_, "");
}

TEST_F(MessageLoopTest, HeartbeatTicksWhileIdle) {
    heartbeat_.Start();
    Start({100, 50});
    std::this_thread::sleep_for(std::chrono::milliseconds(600));
    Stop();
    auto s = store_->db().Prepare(
        "SELECT last_heartbeat_utc - started_utc FROM service_heartbeats WHERE service_name = 'LoopTest'");
    ASSERT_TRUE(s.Step());
    EXPECT_GE(s.Int64(0), 100) << "heartbeat must advance while no messages arrive";
}

TEST_F(MessageLoopTest, DeletedInputQueueEndsTheLoopWithAnError) {
    Start({100, 50});
    std::this_thread::sleep_for(std::chrono::milliseconds(200));
    MsmqQueue::Delete(in_);
    for (int i = 0; i < 50 && loop_error_.empty(); ++i) std::this_thread::sleep_for(std::chrono::milliseconds(100));
    Stop();
    EXPECT_NE(loop_error_, "") << "a vanished input queue must not be silently ignored";
}

// --- Section 7: retries and poison messages -----------------------------------------------------

TEST_F(MessageLoopTest, PoisonMessageGoesToTheErrorQueueAfterMaxAttempts) {
    handler_.always_fail = true;
    MessageLoopOptions options{200, 50};
    options.attempts = &tracker_;
    Start(options);
    SendInput("never-works", 9);

    const auto err = ReceiveError();
    ASSERT_TRUE(err) << "the poison message never reached the error queue";
    EXPECT_EQ(err->label, "ERR:MAX_RETRIES:LoopTest");
    EXPECT_EQ(err->body, (std::vector<std::uint8_t>{9, 0x00, 0xFF}));
    EXPECT_EQ(msg::CorrelationIdFromMsmq(err->correlation_id), "00112233-4455-6677-8899-aabbccddeeff");
    std::this_thread::sleep_for(std::chrono::milliseconds(300));
    Stop();

    EXPECT_EQ(handler_.calls, 3) << "the handler sees a message at most max_attempts times";
    EXPECT_FALSE(ReceiveOutput(200)) << "sends from the failed attempts never appear";
    EXPECT_FALSE(MsmqQueue::Open(in_, QueueAccess::Peek).Peek(0)) << "the poison message was consumed";
    EXPECT_EQ(AttemptRows(), 0);
    EXPECT_EQ(heartbeat_.failed(), 3);
    EXPECT_EQ(loop_error_, "");
}

TEST_F(MessageLoopTest, SuccessAfterFailuresClearsTheAttempts) {
    handler_.fail_remaining = 2;
    MessageLoopOptions options{200, 50};
    options.attempts = &tracker_;
    Start(options);
    SendInput("flaky", 5);

    ASSERT_TRUE(ReceiveOutput());
    Stop();
    EXPECT_EQ(handler_.calls, 3);
    EXPECT_EQ(AttemptRows(), 0) << "message_attempts holds only messages still failing";
    EXPECT_FALSE(ReceiveError(200));
}

// The crash_after_db_commit hook runs after the handler and before the MSMQ commit. A hook
// that throws stands in for the crash: the message must come back and its sends vanish.
TEST_F(MessageLoopTest, AfterHandleRunsBeforeTheMsmqCommit) {
    std::atomic<int> hook_calls{0};
    MessageLoopOptions options{200, 50};
    options.after_handle = [&hook_calls](const ReceivedMessage&) {
        if (++hook_calls == 1) throw std::runtime_error("simulated crash after the database commit");
    };
    Start(options);
    SendInput("crash-once", 4);

    const auto m = ReceiveOutput();
    ASSERT_TRUE(m);
    EXPECT_FALSE(ReceiveOutput(300)) << "the send made before the 'crash' was rolled back with the transaction";
    Stop();
    EXPECT_EQ(handler_.calls, 2);
    EXPECT_EQ(hook_calls, 2);
}

TEST_F(MessageLoopTest, StopIsPromptDuringTheRetryBackoff) {
    handler_.always_fail = true;
    Start({200, 10000});
    SendInput("fails", 1);
    for (int i = 0; i < 50 && handler_.calls == 0; ++i) std::this_thread::sleep_for(std::chrono::milliseconds(50));
    ASSERT_GE(handler_.calls, 1);
    const auto took = Stop();
    EXPECT_LT(took.count(), 2000) << "section 6: graceful stop must not wait out a 10 s back-off";
}

// --- MsmqOutput safety nets (no loop needed)---------------------------------------------------

TEST_F(MessageLoopTest, OutputRefusesToSendOutsideATransaction) {
    MsmqOutput out;
    out.AddRoute(Route::Validate, MsmqQueue::Open(out_, QueueAccess::Send));
    const std::vector<std::uint8_t> body{1};
    EXPECT_THROW(out.Send(Route::Validate, {body, "x", {}, 0}), std::logic_error);

    MsmqTransaction tx;
    out.Bind(&tx);
    tx.Commit();
    EXPECT_THROW(out.Send(Route::Validate, {body, "x", {}, 0}), std::logic_error) << "finished transaction";
}

TEST_F(MessageLoopTest, OutputRefusesAnUnknownRoute) {
    MsmqOutput out;
    out.AddRoute(Route::Validate, MsmqQueue::Open(out_, QueueAccess::Send));
    EXPECT_TRUE(out.HasRoute(Route::Validate));
    EXPECT_FALSE(out.HasRoute(Route::Error));
    MsmqTransaction tx;
    out.Bind(&tx);
    const std::vector<std::uint8_t> body{1};
    EXPECT_THROW(out.Send(Route::Error, {body, "x", {}, 0}), std::logic_error);
}

TEST(RouteNames, AreStable) {
    EXPECT_STREQ(ToString(Route::Validate), "validate");
    EXPECT_STREQ(ToString(Route::Adjudicate), "adjudicate");
    EXPECT_STREQ(ToString(Route::Result), "result");
    EXPECT_STREQ(ToString(Route::Error), "error");
}

// --- Fault-injection hooks (section 11 [test_hooks]) in the real loop ------------------------

// fail_commits: the handler's work is done (its SQLite commit happened) but the MSMQ commit
// fails. The message must come back, its sends vanish, and the retry must succeed.
TEST_F(MessageLoopTest, FailedCommitAfterTheHandlerIsRedeliveredAndItsSendsDiscarded) {
    FaultInjector faults({}, {1, 1}, 0, *log_);
    MessageLoopOptions options{200, 50};
    options.attempts = &tracker_;
    options.before_commit = [&faults](const ReceivedMessage& m) { faults.BeforeCommit(m); };
    Start(options);
    SendInput("commit-fails-once", 7);

    ASSERT_TRUE(ReceiveOutput());
    EXPECT_FALSE(ReceiveOutput(500)) << "the send of the failed commit never appears";
    Stop();
    EXPECT_EQ(handler_.calls, 2) << "handled again after the failed commit";
    EXPECT_EQ(faults.commits(), 2);
    EXPECT_EQ(heartbeat_.failed(), 1);
    EXPECT_EQ(heartbeat_.processed(), 1);
    EXPECT_EQ(AttemptRows(), 0) << "the success cleared the attempt count";
}

// fail_sends: every send of the first three deliveries is refused, so the fourth delivery is
// poison. Its own send to harbor.claims.error (send #4) goes through.
TEST_F(MessageLoopTest, RefusedSendsMakeTheMessagePoison) {
    FaultInjector faults({1, 3}, {}, 0, *log_);
    output_.SetBeforeSend([&faults](Route r) { faults.BeforeSend(r); });
    MessageLoopOptions options{200, 50};
    options.attempts = &tracker_;
    Start(options);
    SendInput("never-sendable", 8);

    const auto err = ReceiveError();
    ASSERT_TRUE(err);
    EXPECT_EQ(err->label, "ERR:MAX_RETRIES:LoopTest");
    Stop();
    EXPECT_EQ(handler_.calls, 3) << "the handler sees a message at most max_attempts times";
    EXPECT_EQ(faults.sends(), 4);
    EXPECT_FALSE(ReceiveOutput(200));
    EXPECT_EQ(AttemptRows(), 0);
}

// A failed commit on the poison delivery: the harbor.claims.error copy is undone and sent again on the
// redelivery, without handing the message to the handler a fourth time (section 7).
TEST_F(MessageLoopTest, FailedCommitOfAPoisonMessageIsRetriedAsPoison) {
    handler_.always_fail = true;
    FaultInjector faults({}, {1, 1}, 0, *log_);  // the handler throws first, so the poison commit is #1
    MessageLoopOptions options{200, 50};
    options.attempts = &tracker_;
    options.before_commit = [&faults](const ReceivedMessage& m) { faults.BeforeCommit(m); };
    Start(options);
    SendInput("poison-commit-fails", 9);

    ASSERT_TRUE(ReceiveError());
    EXPECT_FALSE(ReceiveError(500)) << "exactly one poison copy";
    Stop();
    EXPECT_EQ(handler_.calls, 3) << "at most max_attempts, even after a failed commit";
    EXPECT_EQ(faults.commits(), 2);
    EXPECT_EQ(AttemptRows(), 0);
    auto s = store_->db().Prepare("SELECT COUNT(*) FROM error_log WHERE error_code = 'MAX_RETRIES'");
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Int64(0), 1) << "logged once";
}
