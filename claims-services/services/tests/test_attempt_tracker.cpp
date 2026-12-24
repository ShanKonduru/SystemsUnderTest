// Unit tests for section 7 poison-message handling (AttemptTracker in message_loop.h) and
// ClaimIdOf: real schema and seed data in memory, a recording IOutput instead of MSMQ.
#include <gtest/gtest.h>

#include "claim_messages.h"
#include "message_loop.h"
#include "messages.h"
#include "test_support.h"

using namespace hc;
using hctest::RecordingOutput;

namespace {

constexpr const char* kQueue = ".\\private$\\harbor.claims.adjudicate";
constexpr std::int64_t kNow = 1'794'000'000'000;
const PayerPlan kPayerAPpo{"PA-PPO", "PAYER-A", 2000, 2500};

ReceivedMessage Received(std::vector<std::uint8_t> raw, const std::string& corr = "3f2a0000-0000-4000-8000-000000000001",
                         std::uint8_t id_tag = 0x44) {
    ReceivedMessage m;
    m.body = std::move(raw);
    m.label = "ClaimValidated";
    m.correlation_id = msg::CorrelationIdToMsmq(corr);
    m.app_specific = 3;
    m.id[0] = id_tag;
    return m;
}

std::vector<std::uint8_t> Garbage() { return {'X', 'X', 'X', 'X', 0, 1, 2}; }

class AttemptTrackerTest : public ::testing::Test {
protected:
    std::unique_ptr<SqliteClaimStore> store = hctest::MemoryStore();
    std::unique_ptr<Logger> log = hctest::QuietLogger("Adjudicator");
    AttemptTracker tracker{*store, "Adjudicator", kQueue, 3, *log, [] { return kNow; }};
    RecordingOutput out;

    // A VALIDATED claim and the ClaimValidated message about it.
    ReceivedMessage ValidatedClaim(const std::string& status_after = status::kValidated) {
        const auto c = hctest::SampleClaim();
        store->InsertClaim(c);
        store->MarkValidated(c.claim_id, kPayerAPpo.plan_code, 1);
        if (status_after == status::kAdjudicated) store->MarkAdjudicated(c.claim_id, 2);
        return Received(BuildClaimValidated(c, kPayerAPpo, 2), c.correlation_id);
    }

    void FailTimes(const ReceivedMessage& m, int n) {
        for (int i = 1; i <= n; ++i) ASSERT_EQ(tracker.RecordFailure(m, "boom " + std::to_string(i)), i);
    }

    std::vector<std::pair<std::string, std::string>> Events(const std::string& claim_id) {
        std::vector<std::pair<std::string, std::string>> events;
        auto s = store->db().Prepare("SELECT event_type, detail FROM claim_events WHERE claim_id = ? ORDER BY id");
        s.Bind(1, claim_id);
        while (s.Step()) events.emplace_back(s.Text(0), s.OptText(1).value_or(""));
        return events;
    }

    std::int64_t Count(const std::string& sql) {
        auto s = store->db().Prepare(sql);
        EXPECT_TRUE(s.Step());
        return s.Int64(0);
    }
};

}  // namespace

// --- Counting failures ---------------------------------------------------------------------

TEST_F(AttemptTrackerTest, FailuresAreCountedPerMessage) {
    const auto a = Received(Garbage(), "3f2a0000-0000-4000-8000-000000000001", 0x01);
    const auto b = Received(Garbage(), "3f2a0000-0000-4000-8000-000000000001", 0x02);
    EXPECT_EQ(tracker.PriorAttempts(a), 0);
    FailTimes(a, 2);
    EXPECT_EQ(tracker.RecordFailure(b, "other"), 1);
    EXPECT_EQ(tracker.PriorAttempts(a), 2);
    EXPECT_EQ(tracker.PriorAttempts(b), 1);

    const auto row = store->GetAttempts(a.IdText());
    ASSERT_TRUE(row);
    EXPECT_EQ(row->last_error, "boom 2");
}

TEST_F(AttemptTrackerTest, FailureOfAKnownClaimAddsARetryEvent) {
    const auto m = ValidatedClaim();
    FailTimes(m, 2);
    const auto events = Events("CLM-000123");
    ASSERT_EQ(events.size(), 2u);
    EXPECT_EQ(events[0], (std::pair<std::string, std::string>{"RETRY", "attempt 1 of 3 failed: boom 1"}));
    EXPECT_EQ(events[1].second, "attempt 2 of 3 failed: boom 2");
    EXPECT_EQ(store->GetClaim("CLM-000123")->status, status::kValidated) << "a retry does not change the status";
}

TEST_F(AttemptTrackerTest, FailureOfAnUnknownClaimOnlyCounts) {
    const auto c = hctest::SampleClaim("CLM-NOT-STORED");
    const auto m = Received(BuildClaimValidated(c, kPayerAPpo, 2), c.correlation_id);
    EXPECT_EQ(tracker.RecordFailure(m, "boom"), 1);
    EXPECT_EQ(Count("SELECT COUNT(*) FROM claim_events"), 0);
}

TEST_F(AttemptTrackerTest, RecordFailureNeverThrowsAndReportsZero) {
    const auto m = ValidatedClaim();
    store->Begin();  // an open transaction makes the tracker's own BEGIN fail, like a locked database
    EXPECT_EQ(tracker.RecordFailure(m, "boom"), 0);
    store->Rollback();
    EXPECT_EQ(tracker.PriorAttempts(m), 0);
}

TEST_F(AttemptTrackerTest, ClearRemovesTheRow) {
    const auto m = ValidatedClaim();
    FailTimes(m, 1);
    tracker.Clear(m);
    EXPECT_EQ(tracker.PriorAttempts(m), 0);
    EXPECT_EQ(Count("SELECT COUNT(*) FROM message_attempts"), 0);
    tracker.Clear(m);  // nothing to clear: fine
}

TEST_F(AttemptTrackerTest, MaxAttemptsMustBePositive) {
    EXPECT_THROW(AttemptTracker(*store, "X", kQueue, 0, *log), std::invalid_argument);
}

// --- Poison (section 7: after 3 attempts) ---------------------------------------------------

TEST_F(AttemptTrackerTest, PoisonGoesToTheErrorQueueUnchanged) {
    const auto m = ValidatedClaim();
    FailTimes(m, 3);
    tracker.RouteAsPoison(m, out);

    ASSERT_EQ(out.sent.size(), 1u);
    const auto& sent = out.sent[0];
    EXPECT_EQ(sent.route, Route::Error);
    EXPECT_EQ(sent.label, "ERR:MAX_RETRIES:Adjudicator");
    EXPECT_EQ(sent.body, m.body) << "the raw message, byte for byte";
    EXPECT_EQ(sent.correlation_id, m.correlation_id);
    EXPECT_EQ(sent.app_specific, m.app_specific);
}

TEST_F(AttemptTrackerTest, PoisonWritesErrorLogMarksTheClaimAndClearsTheCount) {
    const auto m = ValidatedClaim();
    FailTimes(m, 3);
    tracker.RouteAsPoison(m, out);

    auto s = store->db().Prepare(
        "SELECT service, queue, msmq_message_id, error_code, detail, raw_body, created_utc FROM error_log");
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Text(0), "Adjudicator");
    EXPECT_EQ(s.Text(1), kQueue);
    EXPECT_EQ(s.Text(2), m.IdText());
    EXPECT_EQ(s.Text(3), "MAX_RETRIES");
    EXPECT_EQ(s.Text(4), "failed 3 times; last error: boom 3");
    EXPECT_EQ(s.Blob(5), m.body);
    EXPECT_EQ(s.Int64(6), kNow);
    EXPECT_FALSE(s.Step()) << "one error_log row";

    const auto claim = store->GetClaim("CLM-000123");
    EXPECT_EQ(claim->status, status::kError);
    EXPECT_EQ(claim->updated_utc, kNow);
    const auto events = Events("CLM-000123");
    ASSERT_FALSE(events.empty());
    EXPECT_EQ(events.back(),
              (std::pair<std::string, std::string>{"ERROR", "MAX_RETRIES: failed 3 times; last error: boom 3"}));
    EXPECT_EQ(Count("SELECT COUNT(*) FROM message_attempts"), 1)
        << "the count is cleared by the loop only after the MSMQ commit";
}

// The poison delivery's MSMQ commit failed (its store transaction had committed): the count is
// now above max_attempts. The next delivery only re-sends the harbor.claims.error copy.
TEST_F(AttemptTrackerTest, PoisonAfterAFailedPoisonCommitOnlyResendsTheErrorCopy) {
    const auto m = ValidatedClaim(status::kValidated);
    FailTimes(m, 3);
    tracker.RouteAsPoison(m, out);
    tracker.RecordFailure(m, "commit failed");  // what the loop records after the failed commit
    const auto events_before = Events("CLM-000123").size();

    tracker.RouteAsPoison(m, out);

    EXPECT_EQ(out.To(Route::Error).size(), 2u) << "the error copy is sent again";
    EXPECT_EQ(Count("SELECT COUNT(*) FROM error_log WHERE error_code = 'MAX_RETRIES'"), 1) << "logged once";
    EXPECT_EQ(Events("CLM-000123").size(), events_before) << "no second ERROR event";
    EXPECT_EQ(store->GetClaim("CLM-000123")->status, status::kError);
}

TEST_F(AttemptTrackerTest, PoisonKeepsAPublishedFinalResult) {
    const auto m = ValidatedClaim(status::kAdjudicated);
    FailTimes(m, 3);
    tracker.RouteAsPoison(m, out);
    EXPECT_EQ(store->GetClaim("CLM-000123")->status, status::kAdjudicated)
        << "harbor.claims.result already says ADJUDICATED; the row must not contradict it";
    EXPECT_EQ(Events("CLM-000123").back().first, "ERROR") << "but the timeline shows what happened";
    EXPECT_EQ(Count("SELECT COUNT(*) FROM error_log WHERE error_code = 'MAX_RETRIES'"), 1);
}

TEST_F(AttemptTrackerTest, PoisonOfAnUnreadableMessageTouchesNoClaim) {
    const auto m = Received(Garbage());
    FailTimes(m, 3);
    tracker.RouteAsPoison(m, out);
    EXPECT_EQ(out.To(Route::Error).size(), 1u);
    EXPECT_EQ(Count("SELECT COUNT(*) FROM error_log"), 1);
    EXPECT_EQ(Count("SELECT COUNT(*) FROM claim_events"), 0);
}

TEST_F(AttemptTrackerTest, PoisonSendFailureRollsEverythingBack) {
    const auto m = ValidatedClaim();
    FailTimes(m, 3);
    const auto events_before = Events("CLM-000123").size();
    out.fail_on = Route::Error;
    EXPECT_THROW(tracker.RouteAsPoison(m, out), std::runtime_error);

    EXPECT_EQ(Count("SELECT COUNT(*) FROM error_log"), 0);
    EXPECT_EQ(store->GetClaim("CLM-000123")->status, status::kValidated);
    EXPECT_EQ(Events("CLM-000123").size(), events_before);
    EXPECT_EQ(tracker.PriorAttempts(m), 3) << "still poison: the next delivery tries again";
    EXPECT_FALSE(store->InTransaction());
}

// --- ClaimIdOf -------------------------------------------------------------------------------

TEST(ClaimIdOf, ReadsEveryClaimCarryingType) {
    auto c = hctest::SampleClaim();
    EXPECT_EQ(ClaimIdOf(BuildClaimReceived(c, 1)), "CLM-000123");
    EXPECT_EQ(ClaimIdOf(BuildClaimValidated(c, kPayerAPpo, 1)), "CLM-000123");

    c.claim_id = "  clm-000777";  // a raw ClaimSubmit, before Intake normalizes it
    const auto submit = msg::Encode(msg::MakeHeader(msg::MsgType::ClaimSubmit, c.correlation_id, 1), BodyFromClaim(c));
    EXPECT_EQ(ClaimIdOf(submit), "CLM-000777");
}

TEST(ClaimIdOf, NothingForOtherMessages) {
    const auto c = hctest::SampleClaim();
    EXPECT_EQ(ClaimIdOf(BuildRejectedResult(c, "V005", 1, 1)), std::nullopt) << "ClaimResult";
    EXPECT_EQ(ClaimIdOf(Garbage()), std::nullopt);
    EXPECT_EQ(ClaimIdOf({}), std::nullopt);

    auto blank = c;
    blank.claim_id = "   ";
    EXPECT_EQ(ClaimIdOf(BuildClaimReceived(blank, 1)), std::nullopt);

    auto truncated = BuildClaimReceived(c, 1);
    truncated.pop_back();
    EXPECT_EQ(ClaimIdOf(truncated), std::nullopt);
}
