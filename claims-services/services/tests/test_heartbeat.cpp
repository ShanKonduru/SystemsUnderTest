// Unit tests for heartbeat.h, with a fake clock.
#include <gtest/gtest.h>

#include <windows.h>

#include "heartbeat.h"
#include "test_support.h"

using namespace hc;

class HeartbeatTest : public ::testing::Test {
protected:
    std::unique_ptr<SqliteClaimStore> store = hctest::MemoryStore(false);
    std::int64_t now = 1'000'000;
    HeartbeatWriter hb{*store, "Intake", "0.2.0", 5000, [this] { return now; }};

    struct Row {
        std::int64_t pid, started, last, processed, failed;
        std::string state, version;
        std::optional<std::int64_t> last_message;
    };
    std::optional<Row> Read() {
        auto s = store->db().Prepare(
            "SELECT pid, state, version, started_utc, last_heartbeat_utc, messages_processed, messages_failed, "
            "last_message_utc FROM service_heartbeats WHERE service_name = 'Intake'");
        if (!s.Step()) return std::nullopt;
        return Row{s.Int64(0), s.Int64(3), s.Int64(4), s.Int64(5), s.Int64(6), s.Text(1), s.Text(2), s.OptInt64(7)};
    }
};

TEST_F(HeartbeatTest, StartWritesRunningRow) {
    hb.Start();
    const auto r = Read();
    ASSERT_TRUE(r);
    EXPECT_EQ(r->state, "RUNNING");
    EXPECT_EQ(r->version, "0.2.0");
    EXPECT_EQ(r->pid, static_cast<std::int64_t>(GetCurrentProcessId()));
    EXPECT_EQ(r->started, 1'000'000);
    EXPECT_EQ(r->last, 1'000'000);
    EXPECT_FALSE(r->last_message);
}

TEST_F(HeartbeatTest, TickOnlyWhenIntervalPassed) {
    hb.Start();
    now += 4999;
    EXPECT_FALSE(hb.TickIfDue());
    EXPECT_EQ(Read()->last, 1'000'000);
    now += 1;
    EXPECT_TRUE(hb.TickIfDue());
    EXPECT_EQ(Read()->last, 1'005'000);
    EXPECT_FALSE(hb.TickIfDue());
}

TEST_F(HeartbeatTest, CountersReachTheDatabase) {
    hb.Start();
    now += 100;
    hb.RecordProcessed();
    hb.RecordProcessed();
    now += 200;
    hb.RecordFailed();
    now += 5000;
    hb.TickIfDue();
    const auto r = Read();
    EXPECT_EQ(r->processed, 2);
    EXPECT_EQ(r->failed, 1);
    EXPECT_EQ(r->last_message, 1'000'300);
    EXPECT_EQ(r->started, 1'000'000);  // unchanged by later writes
}

TEST_F(HeartbeatTest, WriteNowSetsState) {
    hb.Start();
    hb.WriteNow("STOPPED");
    EXPECT_EQ(Read()->state, "STOPPED");
    EXPECT_EQ(hb.state(), "STOPPED");
}

TEST_F(HeartbeatTest, RefusesToWriteInsideMessageTransaction) {
    // A heartbeat inside a message transaction would be rolled back with it.
    hb.Start();
    StoreTransaction tx(*store);
    now += 6000;
    EXPECT_THROW(hb.TickIfDue(), std::logic_error);
}

TEST_F(HeartbeatTest, IntervalMustBePositive) {
    EXPECT_THROW(HeartbeatWriter(*store, "X", "1", 0), std::invalid_argument);
}
