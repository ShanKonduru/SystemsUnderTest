// Unit tests for ClaimAdjudicatorSvc's handler (DESIGN.md sections 6.3, 10.1, 10.5):
// real schema and seed data in memory, a recording IOutput instead of MSMQ, a fixed clock.
#include <gtest/gtest.h>

#include "adjudicator_handler.h"
#include "claim_messages.h"
#include "messages.h"
#include "test_support.h"

using namespace hc;
using namespace hc::adjudicator;
using hctest::RecordingOutput;

namespace {

constexpr const char* kQueue = ".\\private$\\harbor.claims.adjudicate";
constexpr std::int64_t kNow = 1'794'000'000'000;
const PayerPlan kPayerAPpo{"PA-PPO", "PAYER-A", 2000, 2500};

ReceivedMessage Received(std::vector<std::uint8_t> raw, const std::string& corr) {
    ReceivedMessage m;
    m.body = std::move(raw);
    m.label = "ClaimValidated";
    m.correlation_id = msg::CorrelationIdToMsmq(corr);
    m.app_specific = 3;
    m.id[0] = 0x33;
    return m;
}

class AdjudicatorTest : public ::testing::Test {
protected:
    std::unique_ptr<SqliteClaimStore> store = hctest::MemoryStore();
    std::unique_ptr<Logger> log = hctest::QuietLogger("Adjudicator");
    std::int64_t now = kNow;
    AdjudicatorHandler handler{*store, kQueue, *log, [this] { return now; }};
    RecordingOutput out;

    // Stores the claim as VALIDATED (as Intake + Validator would) and returns its ClaimValidated.
    ReceivedMessage Validated(const ClaimRecord& c, const PayerPlan& plan = kPayerAPpo) {
        store->InsertClaim(c);
        store->MarkValidated(c.claim_id, plan.plan_code, 1);
        return Received(BuildClaimValidated(c, plan, 2), c.correlation_id);
    }

    std::int64_t Deductible(const std::string& patient) { return store->GetPatient(patient)->deductible_remaining_cents; }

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

// --- Section 10.1 ------------------------------------------------------------------------------

TEST_F(AdjudicatorTest, WorkedExampleIsAdjudicated) {
    const auto c = hctest::SampleClaim();
    ASSERT_EQ(Deductible("P-1001"), 5000);
    EXPECT_EQ(handler.Process(Validated(c), out), Outcome::Adjudicated);

    const auto a = store->GetAdjudication(c.claim_id);
    ASSERT_TRUE(a);
    EXPECT_EQ(a->allowed_cents, 12000);
    EXPECT_EQ(a->copay_cents, 2500);
    EXPECT_EQ(a->deductible_cents, 5000);
    EXPECT_EQ(a->coinsurance_cents, 900);
    EXPECT_EQ(a->paid_cents, 3600);
    EXPECT_EQ(a->patient_resp_cents, 8400);
    EXPECT_EQ(a->adjudicated_utc, kNow);

    const auto row = store->GetClaim(c.claim_id);
    EXPECT_EQ(row->status, "ADJUDICATED");
    EXPECT_EQ(row->adjudicated_utc, kNow);
    EXPECT_EQ(Deductible("P-1001"), 0) << "5000 -> 0";
    EXPECT_EQ(Events(c.claim_id), (std::vector<std::string>{"ADJUDICATED", "RESULT_PUBLISHED"}));
    EXPECT_FALSE(store->InTransaction());
}

TEST_F(AdjudicatorTest, ResultMessageMatchesTheDatabase) {
    const auto c = hctest::SampleClaim();
    handler.Process(Validated(c), out);

    ASSERT_EQ(out.sent.size(), 1u);
    const auto& m = out.sent[0];
    EXPECT_EQ(m.route, Route::Result);
    EXPECT_EQ(m.label, "ClaimResult:ADJUDICATED");
    EXPECT_EQ(m.app_specific, 4u);
    EXPECT_EQ(msg::CorrelationIdFromMsmq(m.correlation_id), c.correlation_id);
    ASSERT_EQ(msg::CheckEnvelope(m.body, msg::MsgType::ClaimResult), msg::EnvelopeError::Ok);
    EXPECT_EQ(msg::GetField(msg::ReadHeader(m.body).correlation_id), c.correlation_id);
    const auto r = msg::DecodeBody<msg::ClaimResultBody>(m.body);
    // Section 10.1: {CLM-000123, ADJUDICATED, "", 12000, 3600, 8400}
    EXPECT_EQ(msg::GetField(r.claim_id), "CLM-000123");
    EXPECT_EQ(msg::GetField(r.status), "ADJUDICATED");
    EXPECT_EQ(msg::GetField(r.reject_code), "");
    EXPECT_EQ(r.allowed_cents, 12000);
    EXPECT_EQ(r.paid_cents, 3600);
    EXPECT_EQ(r.patient_resp_cents, 8400);
    EXPECT_EQ(r.processed_utc, kNow);
}

TEST_F(AdjudicatorTest, EventDetailShowsTheBreakdown) {
    handler.Process(Validated(hctest::SampleClaim()), out);
    auto s = store->db().Prepare("SELECT service, detail FROM claim_events WHERE event_type = 'ADJUDICATED'");
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Text(0), "Adjudicator");
    EXPECT_EQ(s.Text(1), "allowed 12000, paid 3600, patient 8400 (copay 2500, deductible 5000, coinsurance 900)");
}

// --- Section 10.5: the deductible is applied exactly once ----------------------------------------

TEST_F(AdjudicatorTest, RedeliveryRepublishesWithoutApplyingTheDeductibleAgain) {
    const auto m = Validated(hctest::SampleClaim());
    handler.Process(m, out);
    now += 60'000;
    EXPECT_EQ(handler.Process(m, out), Outcome::Republished);

    EXPECT_EQ(Deductible("P-1001"), 0) << "not 5000 - 5000 - 5000";
    EXPECT_EQ(Count("SELECT COUNT(*) FROM adjudications"), 1);
    EXPECT_EQ(Events("CLM-000123"), (std::vector<std::string>{"ADJUDICATED", "RESULT_PUBLISHED"}));
    ASSERT_EQ(out.sent.size(), 2u);
    const auto r0 = msg::DecodeBody<msg::ClaimResultBody>(out.sent[0].body);
    const auto r1 = msg::DecodeBody<msg::ClaimResultBody>(out.sent[1].body);
    EXPECT_EQ(std::memcmp(&r0, &r1, sizeof r0), 0) << "the stored result, including processed_utc";
}

TEST_F(AdjudicatorTest, SecondClaimForThePatientSeesTheUsedDeductible) {
    handler.Process(Validated(hctest::SampleClaim("CLM-000001")), out);
    auto second = hctest::SampleClaim("CLM-000002");
    second.cpt_code = "99214";  // allowed 17500
    second.billed_amount_cents = 20000;
    handler.Process(Validated(second), out);

    const auto a = store->GetAdjudication("CLM-000002");
    EXPECT_EQ(a->deductible_cents, 0);
    EXPECT_EQ(a->allowed_cents, 17500);
    EXPECT_EQ(a->coinsurance_cents, 3000);  // 20% of 17500 - 2500
    EXPECT_EQ(a->paid_cents, 12000);
}

// --- Inputs --------------------------------------------------------------------------------------

TEST_F(AdjudicatorTest, CopayAndCoinsuranceComeFromTheMessage) {
    const PayerPlan generous{"PA-PPO", "PAYER-A", 0, 0};  // as if the plan said 0% and $0
    handler.Process(Validated(hctest::SampleClaim(), generous), out);
    const auto a = store->GetAdjudication("CLM-000123");
    EXPECT_EQ(a->copay_cents, 0);
    EXPECT_EQ(a->coinsurance_cents, 0);
    EXPECT_EQ(a->deductible_cents, 5000);
    EXPECT_EQ(a->paid_cents, 7000);
}

TEST_F(AdjudicatorTest, SelfPayPatientOwesEverythingAndKeepsTheDeductible) {
    auto c = hctest::SampleClaim();
    c.patient_id = "P-1005";
    c.payer_code = "SELF";
    c.cpt_code = "99999";
    store->db().Prepare("UPDATE patients SET deductible_remaining_cents = 7000 WHERE patient_id = 'P-1005'").Exec();
    handler.Process(Validated(c, PayerPlan{"SELF", "SELF", 10000, 0}), out);

    const auto a = store->GetAdjudication(c.claim_id);
    EXPECT_EQ(a->allowed_cents, 15000);
    EXPECT_EQ(a->paid_cents, 0);
    EXPECT_EQ(a->patient_resp_cents, 15000);
    EXPECT_EQ(a->deductible_cents, 0);
    EXPECT_EQ(Deductible("P-1005"), 7000);
}

TEST_F(AdjudicatorTest, UnitsMultiplyTheFee) {
    auto c = hctest::SampleClaim();
    c.units = 2;
    c.billed_amount_cents = 30000;
    handler.Process(Validated(c), out);
    EXPECT_EQ(store->GetAdjudication(c.claim_id)->allowed_cents, 24000);
}

// --- Bad input -------------------------------------------------------------------------------------

TEST_F(AdjudicatorTest, UnknownClaimGoesToTheErrorQueue) {
    const auto c = hctest::SampleClaim();
    const auto m = Received(BuildClaimValidated(c, kPayerAPpo, 1), c.correlation_id);
    EXPECT_EQ(handler.Process(m, out), Outcome::UnknownClaim);
    ASSERT_EQ(out.sent.size(), 1u);
    EXPECT_EQ(out.sent[0].route, Route::Error);
    EXPECT_EQ(out.sent[0].label, "ERR:UNKNOWN_CLAIM:Adjudicator");
    EXPECT_EQ(out.sent[0].body, m.body);
    EXPECT_EQ(Count("SELECT COUNT(*) FROM error_log WHERE service = 'Adjudicator' AND error_code = 'UNKNOWN_CLAIM'"), 1);
}

class AdjudicatorBadStateTest : public AdjudicatorTest, public ::testing::WithParamInterface<const char*> {};

TEST_P(AdjudicatorBadStateTest, OnlyValidatedClaimsAreAdjudicated) {
    const auto c = hctest::SampleClaim();
    const auto m = Validated(c);
    store->db().Prepare("UPDATE claims SET status = ? WHERE claim_id = 'CLM-000123'").Bind(1, GetParam()).Exec();

    EXPECT_EQ(handler.Process(m, out), Outcome::BadState);
    EXPECT_EQ(out.sent.at(0).label, "ERR:BAD_STATE:Adjudicator");
    EXPECT_EQ(store->GetClaim(c.claim_id)->status, GetParam());
    EXPECT_FALSE(store->GetAdjudication(c.claim_id));
    EXPECT_EQ(Deductible("P-1001"), 5000);
    auto s = store->db().Prepare("SELECT detail FROM error_log");
    ASSERT_TRUE(s.Step());
    EXPECT_NE(s.Text(0).find(std::string("is ") + GetParam()), std::string::npos);
    EXPECT_FALSE(store->InTransaction());
}

INSTANTIATE_TEST_SUITE_P(NotValidated, AdjudicatorBadStateTest,
                         ::testing::Values("RECEIVED", "REJECTED", "ERROR", "ADJUDICATED"));

TEST_F(AdjudicatorTest, ClaimReceivedOnTheAdjudicateQueueIsABadEnvelope) {
    const auto c = hctest::SampleClaim();
    Validated(c);
    EXPECT_EQ(handler.Process(Received(BuildClaimReceived(c, 1), c.correlation_id), out), Outcome::BadEnvelope);
    EXPECT_EQ(out.sent.at(0).label, "ERR:BAD_ENVELOPE:Adjudicator");
    EXPECT_EQ(store->GetClaim(c.claim_id)->status, "VALIDATED");
}

// --- Failures roll back everything, including the deductible (section 7) -----------------------------

TEST_F(AdjudicatorTest, SendFailureRollsBackTheWholeUnitOfWork) {
    const auto m = Validated(hctest::SampleClaim());
    out.fail_on = Route::Result;
    EXPECT_THROW(handler.Process(m, out), std::runtime_error);

    EXPECT_FALSE(store->GetAdjudication("CLM-000123"));
    EXPECT_EQ(store->GetClaim("CLM-000123")->status, "VALIDATED");
    EXPECT_EQ(Deductible("P-1001"), 5000) << "the deductible change is rolled back too";
    EXPECT_TRUE(Events("CLM-000123").empty());
    EXPECT_FALSE(store->InTransaction());

    out.fail_on.reset();
    EXPECT_EQ(handler.Process(m, out), Outcome::Adjudicated);
    EXPECT_EQ(Deductible("P-1001"), 0) << "applied once, by the successful attempt";
}

TEST_F(AdjudicatorTest, MissingFeeIsATechnicalFailure) {
    const auto m = Validated(hctest::SampleClaim());
    store->db().ExecScript("DELETE FROM fee_schedule WHERE payer_code = 'PAYER-A' AND cpt_code = '99213';");
    EXPECT_THROW(handler.Process(m, out), StoreError) << "retried, not rejected";
    EXPECT_EQ(store->GetClaim("CLM-000123")->status, "VALIDATED");
    EXPECT_TRUE(out.sent.empty());
}

TEST(AdjudicatorOutcome, Names) {
    EXPECT_STREQ(ToString(Outcome::Adjudicated), "ADJUDICATED");
    EXPECT_STREQ(ToString(Outcome::Republished), "REPUBLISHED");
    EXPECT_STREQ(ToString(Outcome::BadEnvelope), "BAD_ENVELOPE");
    EXPECT_STREQ(ToString(Outcome::UnknownClaim), "UNKNOWN_CLAIM");
    EXPECT_STREQ(ToString(Outcome::BadState), "BAD_STATE");
}
