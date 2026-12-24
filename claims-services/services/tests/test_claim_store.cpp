// Unit tests for SqliteClaimStore, run against the real db/schema.sql and seed.sql.
#include <gtest/gtest.h>

#include "claim_store.h"
#include "test_support.h"

using namespace hc;
using hctest::SampleClaim;

class ClaimStoreTest : public ::testing::Test {
protected:
    std::unique_ptr<SqliteClaimStore> store = hctest::MemoryStore();

    std::int64_t Count(const std::string& sql) {
        auto s = store->db().Prepare(sql);
        EXPECT_TRUE(s.Step());
        return s.Int64(0);
    }
};

// --- claims ----------------------------------------------------------------------

TEST_F(ClaimStoreTest, InsertAndGetRoundTrip) {
    const auto c = SampleClaim();
    store->InsertClaim(c);
    const auto got = store->GetClaim("CLM-000123");
    ASSERT_TRUE(got);
    EXPECT_EQ(got->correlation_id, c.correlation_id);
    EXPECT_EQ(got->patient_id, "P-1001");
    EXPECT_EQ(got->service_date, "20261105");
    EXPECT_EQ(got->billed_amount_cents, 15000);
    EXPECT_EQ(got->status, "RECEIVED");
    EXPECT_FALSE(got->plan_code);
    EXPECT_FALSE(got->validated_utc);
}

TEST_F(ClaimStoreTest, GetMissingClaim) { EXPECT_FALSE(store->GetClaim("CLM-999999")); }

TEST_F(ClaimStoreTest, DuplicateInsertIsConstraintError) {
    store->InsertClaim(SampleClaim());
    try {
        store->InsertClaim(SampleClaim());
        FAIL();
    } catch (const SqliteError& e) {
        EXPECT_TRUE(e.IsConstraint());
    }
}

TEST_F(ClaimStoreTest, MarkValidated) {
    store->InsertClaim(SampleClaim());
    store->MarkValidated("CLM-000123", "PA-PPO", 5000);
    const auto c = store->GetClaim("CLM-000123");
    EXPECT_EQ(c->status, "VALIDATED");
    EXPECT_EQ(c->plan_code, "PA-PPO");
    EXPECT_EQ(c->validated_utc, 5000);
    EXPECT_EQ(c->updated_utc, 5000);
}

TEST_F(ClaimStoreTest, MarkRejected) {
    store->InsertClaim(SampleClaim());
    store->MarkRejected("CLM-000123", "V005", "CPT 99999 not covered by payer PAYER-A", 6000);
    const auto c = store->GetClaim("CLM-000123");
    EXPECT_EQ(c->status, "REJECTED");
    EXPECT_EQ(c->reject_code, "V005");
    EXPECT_EQ(c->reject_reason, "CPT 99999 not covered by payer PAYER-A");
}

TEST_F(ClaimStoreTest, MarkAdjudicatedAndError) {
    store->InsertClaim(SampleClaim("CLM-000001"));
    store->InsertClaim(SampleClaim("CLM-000002"));
    store->MarkAdjudicated("CLM-000001", 7000);
    store->MarkError("CLM-000002", 7100);
    EXPECT_EQ(store->GetClaim("CLM-000001")->status, "ADJUDICATED");
    EXPECT_EQ(store->GetClaim("CLM-000001")->adjudicated_utc, 7000);
    EXPECT_EQ(store->GetClaim("CLM-000002")->status, "ERROR");
}

TEST_F(ClaimStoreTest, UpdatesOnMissingClaimThrowStoreError) {
    EXPECT_THROW(store->MarkValidated("CLM-404404", "PA-PPO", 1), StoreError);
    EXPECT_THROW(store->MarkRejected("CLM-404404", "V001", "x", 1), StoreError);
    EXPECT_THROW(store->MarkAdjudicated("CLM-404404", 1), StoreError);
    EXPECT_THROW(store->MarkError("CLM-404404", 1), StoreError);
}

TEST_F(ClaimStoreTest, AdjudicatedDuplicateDetectionForV008) {
    store->InsertClaim(SampleClaim("CLM-000001"));
    const auto twin = SampleClaim("CLM-000002");
    store->InsertClaim(twin);
    EXPECT_FALSE(store->HasAdjudicatedDuplicate(twin));  // first one not adjudicated yet

    store->MarkAdjudicated("CLM-000001", 1);
    EXPECT_TRUE(store->HasAdjudicatedDuplicate(twin));

    // A claim is never its own duplicate.
    EXPECT_FALSE(store->HasAdjudicatedDuplicate(SampleClaim("CLM-000001")));

    auto other_day = twin;
    other_day.service_date = "20261106";
    EXPECT_FALSE(store->HasAdjudicatedDuplicate(other_day));
}

// --- events ----------------------------------------------------------------------

TEST_F(ClaimStoreTest, EventsKeepOrder) {
    store->AddEvent("CLM-000123", "corr", "Intake", event::kReceived, "", 1);
    store->AddEvent("CLM-000123", "corr", "Intake", event::kForwarded, "to harbor.claims.validate", 2);
    auto s = store->db().Prepare("SELECT event_type, detail FROM claim_events ORDER BY id");
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Text(0), "RECEIVED");
    EXPECT_TRUE(s.IsNull(1));  // empty detail stored as NULL
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Text(0), "FORWARDED");
    EXPECT_EQ(s.Text(1), "to harbor.claims.validate");
}

TEST_F(ClaimStoreTest, UnknownEventTypeRejectedBySchema) {
    EXPECT_THROW(store->AddEvent("CLM-000123", "c", "Intake", "SHIPPED", "", 1), SqliteError);
}

// --- reference data ----------------------------------------------------------------

TEST_F(ClaimStoreTest, ReferenceLookups) {
    const auto p = store->GetPatient("P-1001");
    ASSERT_TRUE(p);
    EXPECT_EQ(p->plan_code, "PA-PPO");
    EXPECT_EQ(p->coverage_start, "20260101");
    EXPECT_EQ(p->deductible_remaining_cents, 5000);

    EXPECT_TRUE(store->GetProvider("1234567893")->active);
    EXPECT_FALSE(store->GetProvider("1003000126")->active);

    const auto plan = store->GetPlan("PA-PPO");
    EXPECT_EQ(plan->coinsurance_bps, 2000);
    EXPECT_EQ(plan->copay_cents, 2500);

    EXPECT_EQ(store->GetFee("PAYER-A", "99213"), 12000);
    EXPECT_FALSE(store->GetFee("PAYER-A", "99999"));
    EXPECT_FALSE(store->GetPatient("P-0000"));
    EXPECT_FALSE(store->GetProvider("0000000000"));
    EXPECT_FALSE(store->GetPlan("NOPE"));
}

// --- adjudication --------------------------------------------------------------------

TEST_F(ClaimStoreTest, AdjudicationRoundTrip) {
    store->InsertClaim(SampleClaim());
    store->InsertAdjudication({"CLM-000123", 12000, 2500, 5000, 900, 3600, 8400, 9000});
    const auto a = store->GetAdjudication("CLM-000123");
    ASSERT_TRUE(a);
    EXPECT_EQ(a->paid_cents, 3600);
    EXPECT_EQ(a->patient_resp_cents, 8400);
    EXPECT_FALSE(store->GetAdjudication("CLM-000999"));
}

TEST_F(ClaimStoreTest, SecondAdjudicationRejected) {
    store->InsertClaim(SampleClaim());
    store->InsertAdjudication({"CLM-000123", 12000, 2500, 5000, 900, 3600, 8400, 9000});
    EXPECT_THROW(store->InsertAdjudication({"CLM-000123", 12000, 2500, 5000, 900, 3600, 8400, 9001}), SqliteError);
}

TEST_F(ClaimStoreTest, InconsistentAdjudicationRejected) {
    store->InsertClaim(SampleClaim());
    EXPECT_THROW(store->InsertAdjudication({"CLM-000123", 12000, 2500, 5000, 900, 3700, 8400, 9000}), SqliteError);
}

TEST_F(ClaimStoreTest, ApplyDeductible) {
    store->ApplyDeductible("P-1001", 5000);
    EXPECT_EQ(store->GetPatient("P-1001")->deductible_remaining_cents, 0);
    store->ApplyDeductible("P-1001", 0);  // nothing left to apply is fine
}

TEST_F(ClaimStoreTest, DeductibleNeverGoesNegative) {
    store->ApplyDeductible("P-1001", 5000);
    EXPECT_THROW(store->ApplyDeductible("P-1001", 1), SqliteError);  // applied twice = bug
    EXPECT_EQ(store->GetPatient("P-1001")->deductible_remaining_cents, 0);
    EXPECT_THROW(store->ApplyDeductible("P-1001", -5), StoreError);
    EXPECT_THROW(store->ApplyDeductible("P-0000", 1), StoreError);
}

// --- operations -----------------------------------------------------------------------

TEST_F(ClaimStoreTest, ErrorLogKeepsRawBytes) {
    ErrorLogEntry e{"Intake", ".\\private$\\harbor.claims.intake", "guid\\5", "BAD_ENVELOPE", "bad magic", {0x58, 0x00, 0xff}};
    store->LogError(e, 1234);
    auto s = store->db().Prepare("SELECT service, error_code, raw_body, created_utc, msmq_message_id FROM error_log");
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Text(1), "BAD_ENVELOPE");
    EXPECT_EQ(s.Blob(2), (std::vector<std::uint8_t>{0x58, 0x00, 0xff}));
    EXPECT_EQ(s.Int64(3), 1234);
    EXPECT_EQ(s.Text(4), "guid\\5");
}

TEST_F(ClaimStoreTest, AttemptsCountUpAndClear) {
    EXPECT_EQ(store->IncrementAttempts("m1", "Validator", "busy", 1), 1);
    EXPECT_EQ(store->IncrementAttempts("m1", "Validator", "busy again", 2), 2);
    EXPECT_EQ(store->IncrementAttempts("m2", "Validator", "x", 3), 1);
    EXPECT_EQ(store->IncrementAttempts("m1", "Validator", "third", 4), 3);
    auto s = store->db().Prepare("SELECT last_error FROM message_attempts WHERE msmq_message_id = 'm1'");
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Text(0), "third");

    store->ClearAttempts("m1");
    EXPECT_EQ(store->IncrementAttempts("m1", "Validator", "fresh", 5), 1);
}

TEST_F(ClaimStoreTest, HeartbeatUpsert) {
    Heartbeat h{"Intake", 100, "RUNNING", "0.2.0", 1000, 1000, 0, 0, std::nullopt};
    store->UpsertHeartbeat(h);
    h.last_heartbeat_utc = 6000;
    h.messages_processed = 7;
    h.last_message_utc = 5500;
    store->UpsertHeartbeat(h);
    EXPECT_EQ(Count("SELECT COUNT(*) FROM service_heartbeats"), 1);
    EXPECT_EQ(Count("SELECT messages_processed FROM service_heartbeats"), 7);
    EXPECT_EQ(Count("SELECT last_heartbeat_utc FROM service_heartbeats"), 6000);
}

// --- units of work ------------------------------------------------------------------------

TEST_F(ClaimStoreTest, StoreTransactionRollsBackOnScopeExit) {
    {
        StoreTransaction tx(*store);
        EXPECT_TRUE(store->InTransaction());
        store->InsertClaim(SampleClaim());
        store->AddEvent("CLM-000123", "c", "Intake", event::kReceived, "", 1);
    }
    EXPECT_FALSE(store->InTransaction());
    EXPECT_FALSE(store->GetClaim("CLM-000123"));
    EXPECT_EQ(Count("SELECT COUNT(*) FROM claim_events"), 0);
}

TEST_F(ClaimStoreTest, StoreTransactionCommit) {
    {
        StoreTransaction tx(*store);
        store->InsertClaim(SampleClaim());
        tx.Commit();
    }
    EXPECT_TRUE(store->GetClaim("CLM-000123"));
}

TEST_F(ClaimStoreTest, AdjudicationUnitOfWorkIsAllOrNothing) {
    // Section 6.3: adjudication row, claim update and deductible change commit together.
    store->InsertClaim(SampleClaim());
    store->ApplyDeductible("P-1001", 4999);  // leave 1 cent so the 5000 below fails
    try {
        StoreTransaction tx(*store);
        store->InsertAdjudication({"CLM-000123", 12000, 2500, 5000, 900, 3600, 8400, 9000});
        store->MarkAdjudicated("CLM-000123", 9000);
        store->ApplyDeductible("P-1001", 5000);  // throws: would go negative
        tx.Commit();
        FAIL() << "expected the deductible update to fail";
    } catch (const SqliteError&) {
    }
    EXPECT_FALSE(store->GetAdjudication("CLM-000123"));
    EXPECT_EQ(store->GetClaim("CLM-000123")->status, "RECEIVED");
    EXPECT_EQ(store->GetPatient("P-1001")->deductible_remaining_cents, 1);
}
