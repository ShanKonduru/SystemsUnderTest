// Unit tests for ClaimValidatorSvc's handler (DESIGN.md section 6.2): real schema and
// seed data in memory, a recording IOutput instead of MSMQ, a fixed clock.
#include <gtest/gtest.h>

#include <atomic>
#include <chrono>
#include <thread>

#include "claim_messages.h"
#include "messages.h"
#include "test_support.h"
#include "util.h"
#include "validator_handler.h"

using namespace hc;
using namespace hc::validator;
using hctest::RecordingOutput;

namespace {

constexpr const char* kQueue = ".\\private$\\harbor.claims.validate";
// 2026-11-12 12:00 UTC
const std::int64_t kNow = EpochDayFromYyyymmdd("20261112") * 86'400'000 + 43'200'000;

ReceivedMessage Received(std::vector<std::uint8_t> raw, const std::string& corr) {
    ReceivedMessage m;
    m.body = std::move(raw);
    m.label = "ClaimReceived";
    m.correlation_id = msg::CorrelationIdToMsmq(corr);
    m.app_specific = 2;
    m.id[0] = 0x24;
    return m;
}

class ValidatorTest : public ::testing::Test {
protected:
    std::unique_ptr<SqliteClaimStore> store = hctest::MemoryStore();
    std::unique_ptr<Logger> log = hctest::QuietLogger("Validator");
    std::int64_t now = kNow;
    ValidatorHandler handler{*store, kQueue, RuleSettings{}, *log, [this] { return now; }};
    RecordingOutput out;

    // Stores the claim as Intake would (RECEIVED) and returns the ClaimReceived for it.
    ReceivedMessage Stored(const ClaimRecord& c) {
        store->InsertClaim(c);
        return Received(BuildClaimReceived(c, 1000), c.correlation_id);
    }

    std::vector<std::string> Events(const std::string& claim_id) {
        std::vector<std::string> types;
        auto s = store->db().Prepare("SELECT event_type FROM claim_events WHERE claim_id = ? ORDER BY id");
        s.Bind(1, claim_id);
        while (s.Step()) types.push_back(s.Text(0));
        return types;
    }

    std::int64_t Count(const std::string& sql) {
        auto s = store->db().Prepare(sql);
        EXPECT_TRUE(s.Step());
        return s.Int64(0);
    }
};

}  // namespace

// --- Pass -------------------------------------------------------------------------------------

TEST_F(ValidatorTest, ValidClaimIsValidatedAndSentToAdjudication) {
    const auto c = hctest::SampleClaim();
    EXPECT_EQ(handler.Process(Stored(c), out), Outcome::Validated);

    const auto row = store->GetClaim(c.claim_id);
    EXPECT_EQ(row->status, "VALIDATED");
    EXPECT_EQ(row->plan_code, "PA-PPO");
    EXPECT_EQ(row->validated_utc, kNow);
    EXPECT_EQ(row->updated_utc, kNow);
    EXPECT_FALSE(row->reject_code);
    EXPECT_EQ(Events(c.claim_id), (std::vector<std::string>{"VALIDATED"}));
    EXPECT_FALSE(store->InTransaction());

    ASSERT_EQ(out.sent.size(), 1u);
    const auto& m = out.sent[0];
    EXPECT_EQ(m.route, Route::Adjudicate);
    EXPECT_EQ(m.label, "ClaimValidated");
    EXPECT_EQ(m.app_specific, 3u);
    EXPECT_EQ(msg::CorrelationIdFromMsmq(m.correlation_id), c.correlation_id);
    ASSERT_EQ(msg::CheckEnvelope(m.body, msg::MsgType::ClaimValidated), msg::EnvelopeError::Ok);
    const auto h = msg::ReadHeader(m.body);
    EXPECT_EQ(msg::GetField(h.correlation_id), c.correlation_id);
    EXPECT_EQ(h.created_utc, kNow);
    const auto b = msg::DecodeBody<msg::ClaimValidatedBody>(m.body);
    const auto expected_claim = BodyFromClaim(c);
    EXPECT_EQ(std::memcmp(&b.claim, &expected_claim, sizeof b.claim), 0) << "claim part carried unchanged";
    EXPECT_EQ(msg::GetField(b.plan_code), "PA-PPO");
    EXPECT_EQ(b.coinsurance_bps, 2000);
    EXPECT_EQ(b.copay_cents, 2500);
}

TEST_F(ValidatorTest, ValidatedEventNamesThePlan) {
    handler.Process(Stored(hctest::SampleClaim()), out);
    auto s = store->db().Prepare("SELECT service, correlation_id, detail FROM claim_events");
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Text(0), "Validator");
    EXPECT_EQ(s.Text(1), hctest::SampleClaim().correlation_id);
    EXPECT_EQ(s.Text(2), "plan PA-PPO (coinsurance 2000 bps, copay 2500 cents)");
}

// --- Reject -----------------------------------------------------------------------------------

TEST_F(ValidatorTest, RejectedClaimGoesToTheResultQueue) {
    auto c = hctest::SampleClaim();
    c.cpt_code = "99999";
    EXPECT_EQ(handler.Process(Stored(c), out), Outcome::Rejected);

    const auto row = store->GetClaim(c.claim_id);
    EXPECT_EQ(row->status, "REJECTED");
    EXPECT_EQ(row->reject_code, "V005");
    EXPECT_EQ(row->reject_reason, "CPT 99999 not covered by payer PAYER-A");
    EXPECT_EQ(row->validated_utc, kNow);
    EXPECT_FALSE(row->plan_code);
    EXPECT_EQ(Events(c.claim_id), (std::vector<std::string>{"REJECTED", "RESULT_PUBLISHED"}));

    ASSERT_EQ(out.sent.size(), 1u) << "nothing goes to harbor.claims.adjudicate";
    const auto& m = out.sent[0];
    EXPECT_EQ(m.route, Route::Result);
    EXPECT_EQ(m.label, "ClaimResult:REJECTED");
    EXPECT_EQ(m.app_specific, 4u);
    EXPECT_EQ(msg::CorrelationIdFromMsmq(m.correlation_id), c.correlation_id);
    ASSERT_EQ(msg::CheckEnvelope(m.body, msg::MsgType::ClaimResult), msg::EnvelopeError::Ok);
    const auto r = msg::DecodeBody<msg::ClaimResultBody>(m.body);
    EXPECT_EQ(msg::GetField(r.claim_id), c.claim_id);
    EXPECT_EQ(msg::GetField(r.status), "REJECTED");
    EXPECT_EQ(msg::GetField(r.reject_code), "V005");
    EXPECT_EQ(r.allowed_cents, 0);
    EXPECT_EQ(r.paid_cents, 0);
    EXPECT_EQ(r.patient_resp_cents, 0);
    EXPECT_EQ(r.processed_utc, kNow);
}

TEST_F(ValidatorTest, RejectedEventCarriesCodeAndReason) {
    auto c = hctest::SampleClaim();
    c.patient_id = "P-9999";
    handler.Process(Stored(c), out);
    auto s = store->db().Prepare("SELECT detail FROM claim_events WHERE event_type = 'REJECTED'");
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Text(0), "V002: patient P-9999 not found");
}

TEST_F(ValidatorTest, TodayComesFromTheClock) {
    now = EpochDayFromYyyymmdd("20271201") * 86'400'000LL;  // the 2026-11-05 service is now > 365 days old
    auto c = hctest::SampleClaim();
    c.patient_id = "P-1002";  // covered through 2027
    EXPECT_EQ(handler.Process(Stored(c), out), Outcome::Rejected);
    EXPECT_EQ(store->GetClaim(c.claim_id)->reject_code, "V007");
}

TEST_F(ValidatorTest, TheStoredClaimIsValidatedNotTheMessage) {
    // The message names the claim; its other fields are not trusted over the stored row.
    const auto c = hctest::SampleClaim();
    store->InsertClaim(c);
    auto tampered = c;
    tampered.cpt_code = "99999";
    EXPECT_EQ(handler.Process(Received(BuildClaimReceived(tampered, 1), c.correlation_id), out), Outcome::Validated);
    EXPECT_EQ(msg::GetField(msg::DecodeBody<msg::ClaimValidatedBody>(out.sent.at(0).body).claim.cpt_code), "99213");
}

// --- Idempotency (redelivery) ---------------------------------------------------------------------

TEST_F(ValidatorTest, RedeliveryOfAValidatedClaimResendsTheSameMessage) {
    const auto m = Stored(hctest::SampleClaim());
    handler.Process(m, out);
    now += 60'000;
    EXPECT_EQ(handler.Process(m, out), Outcome::ResentValidated);

    ASSERT_EQ(out.sent.size(), 2u);
    EXPECT_EQ(out.sent[1].route, Route::Adjudicate);
    EXPECT_EQ(std::vector<std::uint8_t>(out.sent[0].body.begin() + 56, out.sent[0].body.end()),
              std::vector<std::uint8_t>(out.sent[1].body.begin() + 56, out.sent[1].body.end()))
        << "same body";
    EXPECT_EQ(Events("CLM-000123"), (std::vector<std::string>{"VALIDATED"})) << "validated once";
    EXPECT_EQ(store->GetClaim("CLM-000123")->validated_utc, kNow) << "first decision kept";
}

TEST_F(ValidatorTest, RedeliveryOfARejectedClaimResendsTheSameResult) {
    auto c = hctest::SampleClaim();
    c.cpt_code = "99999";
    const auto m = Stored(c);
    handler.Process(m, out);
    now += 60'000;
    EXPECT_EQ(handler.Process(m, out), Outcome::ResentRejected);

    ASSERT_EQ(out.sent.size(), 2u);
    EXPECT_EQ(out.sent[1].route, Route::Result);
    EXPECT_EQ(out.sent[1].label, "ClaimResult:REJECTED");
    const auto r0 = msg::DecodeBody<msg::ClaimResultBody>(out.sent[0].body);
    const auto r1 = msg::DecodeBody<msg::ClaimResultBody>(out.sent[1].body);
    EXPECT_EQ(std::memcmp(&r0, &r1, sizeof r0), 0) << "same result, including processed_utc";
    EXPECT_EQ(Events(c.claim_id), (std::vector<std::string>{"REJECTED", "RESULT_PUBLISHED"}));
}

class ValidatorSkipTest : public ValidatorTest, public ::testing::WithParamInterface<const char*> {};

TEST_P(ValidatorSkipTest, LaterStatusesAreSkipped) {
    const auto m = Stored(hctest::SampleClaim());
    store->db().Prepare("UPDATE claims SET status = ? WHERE claim_id = 'CLM-000123'").Bind(1, GetParam()).Exec();
    EXPECT_EQ(handler.Process(m, out), Outcome::Skipped);
    EXPECT_TRUE(out.sent.empty());
    EXPECT_TRUE(Events("CLM-000123").empty());
    EXPECT_EQ(store->GetClaim("CLM-000123")->status, GetParam());
}

INSTANTIATE_TEST_SUITE_P(Terminal, ValidatorSkipTest, ::testing::Values("ADJUDICATED", "ERROR"));

// --- Bad input -------------------------------------------------------------------------------------

TEST_F(ValidatorTest, UnknownClaimGoesToTheErrorQueue) {
    const auto c = hctest::SampleClaim();
    const auto m = Received(BuildClaimReceived(c, 1), c.correlation_id);  // never stored
    EXPECT_EQ(handler.Process(m, out), Outcome::UnknownClaim);

    ASSERT_EQ(out.sent.size(), 1u);
    EXPECT_EQ(out.sent[0].route, Route::Error);
    EXPECT_EQ(out.sent[0].label, "ERR:UNKNOWN_CLAIM:Validator");
    EXPECT_EQ(out.sent[0].body, m.body);
    auto s = store->db().Prepare("SELECT service, queue, error_code, detail, raw_body FROM error_log");
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Text(0), "Validator");
    EXPECT_EQ(s.Text(1), kQueue);
    EXPECT_EQ(s.Text(2), "UNKNOWN_CLAIM");
    EXPECT_EQ(s.Text(3), "no claim 'CLM-000123' in the database");
    EXPECT_EQ(s.Blob(4), m.body);
    EXPECT_EQ(Count("SELECT COUNT(*) FROM claims"), 0);
}

TEST_F(ValidatorTest, ClaimSubmitOnTheValidateQueueIsABadEnvelope) {
    const auto c = hctest::SampleClaim();
    store->InsertClaim(c);
    const auto raw = msg::Encode(msg::MakeHeader(msg::MsgType::ClaimSubmit, c.correlation_id, 1), BodyFromClaim(c));
    EXPECT_EQ(handler.Process(Received(raw, c.correlation_id), out), Outcome::BadEnvelope);
    EXPECT_EQ(out.sent.at(0).label, "ERR:BAD_ENVELOPE:Validator");
    EXPECT_EQ(store->GetClaim(c.claim_id)->status, "RECEIVED") << "the claim is not touched";
}

TEST_F(ValidatorTest, GarbageIsABadEnvelope) {
    ReceivedMessage m = Received({1, 2, 3}, hctest::SampleClaim().correlation_id);
    EXPECT_EQ(handler.Process(m, out), Outcome::BadEnvelope);
    EXPECT_EQ(Count("SELECT COUNT(*) FROM error_log WHERE error_code = 'BAD_ENVELOPE'"), 1);
}

// --- Failures roll back (section 7) ---------------------------------------------------------------

TEST_F(ValidatorTest, SendFailureLeavesTheClaimReceived) {
    out.fail_on = Route::Adjudicate;
    const auto m = Stored(hctest::SampleClaim());
    EXPECT_THROW(handler.Process(m, out), std::runtime_error);
    EXPECT_EQ(store->GetClaim("CLM-000123")->status, "RECEIVED");
    EXPECT_TRUE(Events("CLM-000123").empty());
    EXPECT_FALSE(store->InTransaction());

    out.fail_on.reset();
    EXPECT_EQ(handler.Process(m, out), Outcome::Validated) << "the redelivery succeeds";
}

TEST_F(ValidatorTest, ResultSendFailureRollsBackTheRejection) {
    out.fail_on = Route::Result;
    auto c = hctest::SampleClaim();
    c.cpt_code = "99999";
    EXPECT_THROW(handler.Process(Stored(c), out), std::runtime_error);
    EXPECT_EQ(store->GetClaim(c.claim_id)->status, "RECEIVED");
    EXPECT_TRUE(Events(c.claim_id).empty());
}

TEST_F(ValidatorTest, MissingPlanIsATechnicalFailure) {
    const auto m = Stored(hctest::SampleClaim());
    store->db().ExecScript("PRAGMA foreign_keys = OFF; DELETE FROM payer_plans WHERE plan_code = 'PA-PPO';");
    EXPECT_THROW(handler.Process(m, out), StoreError) << "retried, not rejected";
    EXPECT_EQ(store->GetClaim("CLM-000123")->status, "RECEIVED");
    EXPECT_TRUE(out.sent.empty());
}

TEST(ValidatorOutcome, Names) {
    EXPECT_STREQ(ToString(Outcome::Validated), "VALIDATED");
    EXPECT_STREQ(ToString(Outcome::Rejected), "REJECTED");
    EXPECT_STREQ(ToString(Outcome::ResentValidated), "RESENT_VALIDATED");
    EXPECT_STREQ(ToString(Outcome::ResentRejected), "RESENT_REJECTED");
    EXPECT_STREQ(ToString(Outcome::Skipped), "SKIPPED");
    EXPECT_STREQ(ToString(Outcome::BadEnvelope), "BAD_ENVELOPE");
    EXPECT_STREQ(ToString(Outcome::UnknownClaim), "UNKNOWN_CLAIM");
}


// --- Two instances on one queue (section 7, "Concurrency") ------------------------------------

// Instance B validates the claim while instance A is between reading the claim and taking the
// write lock. A must decide on the row it finds under the lock: a re-send, not a second
// validation. Two connections to one database file stand in for the two processes.
TEST(ValidatorRace, ClaimValidatedByAnotherInstanceMeanwhileIsResentNotValidatedTwice) {
    hctest::TempDir dir;
    const auto path = dir.file("claims.db");
    {
        auto db = Database::Open(path);
        hctest::ApplySchema(db, true);
    }
    auto store_a = SqliteClaimStore::Open(path);
    auto store_b = SqliteClaimStore::Open(path);
    auto log = hctest::QuietLogger("Validator");
    ValidatorHandler handler_a{*store_a, kQueue, RuleSettings{}, *log, [] { return kNow; }};
    RecordingOutput out;

    const auto c = hctest::SampleClaim();
    store_a->InsertClaim(c);
    const auto message = Received(BuildClaimReceived(c, 1000), c.correlation_id);

    std::atomic<bool> locked{false};
    std::thread instance_b([&] {
        store_b->Begin();  // BEGIN IMMEDIATE: A can still read, but must wait to write
        locked = true;
        std::this_thread::sleep_for(std::chrono::milliseconds(500));
        store_b->MarkValidated(c.claim_id, "PA-PPO", kNow);
        store_b->AddEvent(c.claim_id, c.correlation_id, "Validator", "VALIDATED", "by instance B", kNow);
        store_b->Commit();
    });
    while (!locked) std::this_thread::yield();

    const auto outcome = handler_a.Process(message, out);  // reads RECEIVED, then waits for B's lock
    instance_b.join();

    EXPECT_EQ(outcome, Outcome::ResentValidated);
    auto s = store_a->db().Prepare(
        "SELECT COUNT(*) FROM claim_events WHERE claim_id = ? AND event_type = 'VALIDATED'");
    s.Bind(1, c.claim_id);
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Int64(0), 1) << "validated once, by instance B";
    EXPECT_EQ(out.To(Route::Adjudicate).size(), 1u) << "A re-sends the ClaimValidated";
}
