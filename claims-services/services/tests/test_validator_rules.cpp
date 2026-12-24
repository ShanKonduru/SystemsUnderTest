// Unit tests for the Validator rules V001-V008 (DESIGN.md section 6.2), against the
// real schema and seed data in an in-memory database.
#include <gtest/gtest.h>

#include "rules.h"
#include "test_support.h"
#include "util.h"

using namespace hc;
using namespace hc::validator;

namespace {

const std::int64_t kToday = EpochDayFromYyyymmdd("20261112");

std::string Day(std::int64_t offset) { return YyyymmddFromEpochDay(kToday + offset); }

class RulesTest : public ::testing::Test {
protected:
    std::unique_ptr<SqliteClaimStore> store = hctest::MemoryStore();
    RuleSettings settings;

    // The section 10.1 claim, which passes every rule.
    ClaimRecord claim = hctest::SampleClaim();

    Verdict Run() { return Evaluate(claim, *store, settings, kToday); }

    void ExpectRejected(const char* code, const std::string& reason_part) {
        const auto v = Run();
        ASSERT_FALSE(v.passed()) << "expected " << code;
        EXPECT_EQ(v.rejection->code, code) << v.rejection->reason;
        EXPECT_NE(v.rejection->reason.find(reason_part), std::string::npos) << v.rejection->reason;
        EXPECT_FALSE(v.plan);
    }
    void ExpectPassed() {
        const auto v = Run();
        EXPECT_TRUE(v.passed()) << v.rejection->code << ": " << v.rejection->reason;
    }

    // P-1002: PA-HMO, covered 2025-01-01 .. 2027-12-31, so service dates a year either
    // side of "today" are inside coverage and only V007 decides.
    void UseLongCoveragePatient() { claim.patient_id = "P-1002"; }
};

}  // namespace

TEST_F(RulesTest, WorkedExamplePassesWithItsPlan) {
    const auto v = Run();
    ASSERT_TRUE(v.passed());
    ASSERT_TRUE(v.plan);
    EXPECT_EQ(v.plan->plan_code, "PA-PPO");
    EXPECT_EQ(v.plan->coinsurance_bps, 2000);
    EXPECT_EQ(v.plan->copay_cents, 2500);
}

// --- V001 ----------------------------------------------------------------------------------

TEST(ClaimIdFormat, Accepts) {
    EXPECT_TRUE(IsWellFormedClaimId("CLM-000123"));
    EXPECT_TRUE(IsWellFormedClaimId("CLM-999999"));
}

TEST(ClaimIdFormat, Rejects) {
    for (const char* id : {"CLM-12345", "CLM-1234567", "CLX-123456", "CLM-12A456", "clm-123456", "CLM 123456",
                           "", "CLM-", "CLM-ABCDEF1234"}) {
        EXPECT_FALSE(IsWellFormedClaimId(id)) << id;
    }
}

TEST_F(RulesTest, V001MalformedClaimId) {
    claim.claim_id = "CLM-12345";
    ExpectRejected("V001", "'CLM-12345' is not in the form CLM-nnnnnn");
}

// --- V002 ----------------------------------------------------------------------------------

TEST_F(RulesTest, V002UnknownPatient) {
    claim.patient_id = "P-9999";
    ExpectRejected("V002", "patient P-9999 not found");
}

// --- V003 ----------------------------------------------------------------------------------

TEST_F(RulesTest, V003PayerDiffersFromThePatients) {
    claim.payer_code = "PAYER-B";
    ExpectRejected("V003", "covered by PAYER-A, not PAYER-B");
}

TEST_F(RulesTest, V003CoverageEnded) {
    claim.patient_id = "P-1006";  // covered until 2025-12-31
    ExpectRejected("V003", "outside the coverage of patient P-1006 (20240101 to 20251231)");
}

TEST_F(RulesTest, V003CoverageNotStarted) {
    claim.patient_id = "P-1007";  // PAYER-B, from 2028-01-01
    claim.payer_code = "PAYER-B";
    ExpectRejected("V003", "outside the coverage");
}

TEST_F(RulesTest, V003CoverageBoundariesAreInclusive) {
    claim.service_date = "20260101";  // P-1001 coverage_start
    ExpectPassed();
    claim.service_date = "20251231";
    ExpectRejected("V003", "outside");
    // coverage_end (20271231) is in the future relative to "today", so check it with a later today.
    claim.service_date = "20271231";
    EXPECT_TRUE(Evaluate(claim, *store, settings, EpochDayFromYyyymmdd("20271231")).passed());
    claim.service_date = "20280101";
    const auto after = Evaluate(claim, *store, settings, EpochDayFromYyyymmdd("20280101"));
    ASSERT_FALSE(after.passed());
    EXPECT_EQ(after.rejection->code, "V003");
    EXPECT_NE(after.rejection->reason.find("(20260101 to 20271231)"), std::string::npos);
}

// --- V004 ----------------------------------------------------------------------------------

TEST_F(RulesTest, V004NpiNotTenDigits) {
    claim.provider_npi = "123456789";
    ExpectRejected("V004", "is not 10 digits");
    claim.provider_npi = "12345678AB";
    ExpectRejected("V004", "is not 10 digits");
}

TEST_F(RulesTest, V004UnknownProvider) {
    claim.provider_npi = "9999999999";
    ExpectRejected("V004", "provider 9999999999 not found");
}

TEST_F(RulesTest, V004InactiveProvider) {
    claim.provider_npi = "1003000126";
    ExpectRejected("V004", "is not active");
}

// --- V005 ----------------------------------------------------------------------------------

TEST_F(RulesTest, V005CptNotInFeeSchedule) {
    claim.cpt_code = "99999";
    ExpectRejected("V005", "CPT 99999 not covered by payer PAYER-A");  // section 10.2 wording
}

TEST_F(RulesTest, V005GapForOnePayerOnly) {
    claim.patient_id = "P-1003";  // PAYER-B
    claim.payer_code = "PAYER-B";
    claim.cpt_code = "93000";     // covered by PAYER-A and GOVT-B, not PAYER-B
    ExpectRejected("V005", "CPT 93000 not covered by payer PAYER-B");
}

TEST_F(RulesTest, V005IsSkippedForSelfPay) {
    claim.patient_id = "P-1005";
    claim.payer_code = "SELF";
    claim.cpt_code = "99999";
    const auto v = Run();
    ASSERT_TRUE(v.passed()) << v.rejection->reason;
    EXPECT_EQ(v.plan->plan_code, "SELF");
}

// --- V006 ----------------------------------------------------------------------------------

TEST_F(RulesTest, V006BilledAmountBounds) {
    for (const std::int64_t bad : {std::int64_t{0}, std::int64_t{-1}, std::int64_t{100000001}}) {
        claim.billed_amount_cents = bad;
        ExpectRejected("V006", std::to_string(bad) + " cents");
    }
    for (const std::int64_t ok : {std::int64_t{1}, std::int64_t{100000000}}) {
        claim.billed_amount_cents = ok;
        ExpectPassed();
    }
}

TEST_F(RulesTest, V006MaximumComesFromSettings) {
    settings.max_billed_cents = 10000;
    claim.billed_amount_cents = 10001;
    ExpectRejected("V006", "between 1 and 10000 cents");
}

// --- V007 ----------------------------------------------------------------------------------

TEST_F(RulesTest, V007FutureServiceDate) {
    UseLongCoveragePatient();
    claim.service_date = Day(+1);
    ExpectRejected("V007", "is in the future (today is 20261112)");
}

TEST_F(RulesTest, V007TodayAndTheOldestAllowedDayPass) {
    UseLongCoveragePatient();
    claim.service_date = Day(0);
    ExpectPassed();
    claim.service_date = Day(-365);
    ExpectPassed();
}

TEST_F(RulesTest, V007OneDayPastTheFilingLimit) {
    UseLongCoveragePatient();
    claim.service_date = Day(-366);
    ExpectRejected("V007", "is 366 days old; the filing limit is 365");
}

TEST_F(RulesTest, V007LimitComesFromSettings) {
    UseLongCoveragePatient();
    settings.timely_filing_days = 30;
    claim.service_date = Day(-30);
    ExpectPassed();
    claim.service_date = Day(-31);
    ExpectRejected("V007", "the filing limit is 30");
}

TEST_F(RulesTest, V007InvalidDate) {
    UseLongCoveragePatient();
    claim.service_date = "20260231";  // inside coverage as text, but not a real day
    ExpectRejected("V007", "not a valid date");
}

// --- V008 ----------------------------------------------------------------------------------

TEST_F(RulesTest, V008SameServiceAlreadyAdjudicated) {
    auto paid = hctest::SampleClaim("CLM-000001");
    store->InsertClaim(paid);
    store->MarkAdjudicated("CLM-000001", 1);
    ExpectRejected("V008", "CPT 99213 and service date 20261105");
}

TEST_F(RulesTest, V008IgnoresClaimsThatAreNotAdjudicated) {
    for (const char* id : {"CLM-000001", "CLM-000002", "CLM-000003"}) store->InsertClaim(hctest::SampleClaim(id));
    store->MarkValidated("CLM-000002", "PA-PPO", 1);
    store->MarkRejected("CLM-000003", "V005", "x", 1);
    ExpectPassed();
}

TEST_F(RulesTest, V008IgnoresTheClaimItself) {
    store->InsertClaim(claim);
    store->MarkAdjudicated(claim.claim_id, 1);
    ExpectPassed();
}

TEST_F(RulesTest, V008NeedsEveryFieldToMatch) {
    auto other = hctest::SampleClaim("CLM-000001");
    other.cpt_code = "99214";
    store->InsertClaim(other);
    store->MarkAdjudicated("CLM-000001", 1);
    ExpectPassed();
}

// --- Order: the first failure wins ------------------------------------------------------------

TEST_F(RulesTest, FirstFailingRuleWins) {
    claim.claim_id = "BAD";
    claim.patient_id = "P-9999";
    claim.cpt_code = "99999";
    ExpectRejected("V001", "");
    claim.claim_id = "CLM-000123";
    ExpectRejected("V002", "");
    claim.patient_id = "P-1001";
    claim.provider_npi = "1003000126";
    claim.billed_amount_cents = 0;
    ExpectRejected("V004", "");
    claim.provider_npi = "1234567893";
    ExpectRejected("V005", "");
    claim.cpt_code = "99213";
    ExpectRejected("V006", "");
}

// --- Reference-data fault ------------------------------------------------------------------------

TEST_F(RulesTest, MissingPlanIsAStoreErrorNotARejection) {
    store->db().ExecScript("PRAGMA foreign_keys = OFF; DELETE FROM payer_plans WHERE plan_code = 'PA-PPO';");
    EXPECT_THROW(Run(), StoreError);
}
