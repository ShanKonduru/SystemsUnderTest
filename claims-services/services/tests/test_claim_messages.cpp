// Unit tests for claim_messages.h: stored claims <-> section 4 messages.
#include <gtest/gtest.h>

#include "claim_messages.h"
#include "test_support.h"

using namespace hc;

TEST(ClaimMessages, BodyRoundTrip) {
    const auto c = hctest::SampleClaim();
    const auto back = ClaimFromBody(BodyFromClaim(c), c.correlation_id, 42);
    EXPECT_EQ(back.claim_id, c.claim_id);
    EXPECT_EQ(back.patient_id, c.patient_id);
    EXPECT_EQ(back.provider_npi, c.provider_npi);
    EXPECT_EQ(back.payer_code, c.payer_code);
    EXPECT_EQ(back.service_date, c.service_date);
    EXPECT_EQ(back.cpt_code, c.cpt_code);
    EXPECT_EQ(back.icd10_code, c.icd10_code);
    EXPECT_EQ(back.units, c.units);
    EXPECT_EQ(back.billed_amount_cents, c.billed_amount_cents);
    EXPECT_EQ(back.status, "RECEIVED");
    EXPECT_EQ(back.received_utc, 42);
}

TEST(ClaimMessages, FieldTooLongForTheMessageThrows) {
    auto c = hctest::SampleClaim();
    c.cpt_code = "992131";  // 6 chars, field is 5
    EXPECT_THROW(BodyFromClaim(c), std::length_error);
}

TEST(ClaimMessages, ClaimValidatedLayout) {
    const auto c = hctest::SampleClaim();
    const PayerPlan plan{"PA-PPO", "PAYER-A", 2000, 2500};
    const auto raw = BuildClaimValidated(c, plan, 77);
    ASSERT_EQ(raw.size(), 56u + 103u);
    ASSERT_EQ(msg::CheckEnvelope(raw, msg::MsgType::ClaimValidated), msg::EnvelopeError::Ok);
    EXPECT_EQ(msg::ReadHeader(raw).created_utc, 77);
    // Section 4.3 offsets, read straight from the bytes.
    EXPECT_EQ(std::string(reinterpret_cast<const char*>(&raw[56 + 85]), 8), std::string("PA-PPO\0\0", 8));
    EXPECT_EQ(raw[56 + 93] | (raw[56 + 94] << 8), 2000);
    EXPECT_EQ(raw[56 + 95] | (raw[56 + 96] << 8), 2500);
}

TEST(ClaimMessages, RejectedResultLayout) {
    const auto c = hctest::SampleClaim();
    const auto raw = BuildRejectedResult(c, "V005", 1234, 99);
    ASSERT_EQ(raw.size(), 56u + 68u);
    ASSERT_EQ(msg::CheckEnvelope(raw, msg::MsgType::ClaimResult), msg::EnvelopeError::Ok);
    const auto r = msg::DecodeBody<msg::ClaimResultBody>(raw);
    EXPECT_EQ(msg::GetField(r.claim_id), "CLM-000123");
    EXPECT_EQ(msg::GetField(r.status), "REJECTED");
    EXPECT_EQ(msg::GetField(r.reject_code), "V005");
    EXPECT_EQ(r.allowed_cents + r.paid_cents + r.patient_resp_cents, 0);
    EXPECT_EQ(r.processed_utc, 1234);
    EXPECT_EQ(msg::ReadHeader(raw).created_utc, 99);
    EXPECT_EQ(msg::GetField(msg::ReadHeader(raw).correlation_id), c.correlation_id);
}

TEST(ClaimMessages, OutgoingCarriesSection3Properties) {
    const auto c = hctest::SampleClaim();
    const auto raw = BuildClaimReceived(c, 1);
    const auto o = MakeOutgoing(raw, kLabelClaimReceived, c, msg::MsgType::ClaimReceived);
    EXPECT_EQ(o.body.data(), raw.data()) << "no copy";
    EXPECT_EQ(o.label, "ClaimReceived");
    EXPECT_EQ(o.app_specific, 2u);
    EXPECT_EQ(msg::CorrelationIdFromMsmq(o.correlation_id), c.correlation_id);
}
