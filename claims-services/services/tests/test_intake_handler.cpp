// Unit tests for ClaimIntakeSvc's handler (DESIGN.md section 6.1): real schema in
// an in-memory SQLite database, a recording IOutput instead of MSMQ, a fixed clock.
#include <gtest/gtest.h>

#include "intake_handler.h"
#include "messages.h"
#include "test_support.h"

using namespace hc;
using namespace hc::intake;
using hctest::RecordingOutput;

namespace {

constexpr std::int64_t kNow = 1'762'300'000'000;
constexpr const char* kCorr = "3f2a0000-0000-4000-8000-000000000001";
constexpr const char* kQueue = ".\\private$\\harbor.claims.intake";

msg::ClaimBody SampleBody() {
    msg::ClaimBody b{};
    msg::SetField(b.claim_id, "CLM-000123");
    msg::SetField(b.patient_id, "P-1001");
    msg::SetField(b.provider_npi, "1234567893");
    msg::SetField(b.payer_code, "PAYER-A");
    msg::SetField(b.service_date, "20261105");
    msg::SetField(b.cpt_code, "99213");
    msg::SetField(b.icd10_code, "J06.9");
    b.units = 1;
    b.billed_amount_cents = 15000;
    return b;
}

ReceivedMessage Received(std::vector<std::uint8_t> raw, const std::string& corr = kCorr) {
    ReceivedMessage m;
    m.body = std::move(raw);
    m.label = "ClaimSubmit";
    m.correlation_id = msg::CorrelationIdToMsmq(corr);
    m.app_specific = 1;
    m.id[0] = 0x42;  // any non-zero id
    return m;
}

ReceivedMessage Submit(const msg::ClaimBody& b, const std::string& corr = kCorr) {
    return Received(msg::Encode(msg::MakeHeader(msg::MsgType::ClaimSubmit, corr, 1000), b), corr);
}

class IntakeTest : public ::testing::Test {
protected:
    std::unique_ptr<SqliteClaimStore> store = hctest::MemoryStore();
    std::unique_ptr<Logger> log = hctest::QuietLogger("Intake");
    std::int64_t now = kNow;
    IntakeHandler handler{*store, kQueue, *log, [this] { return now; }};
    RecordingOutput out;

    std::int64_t Count(const std::string& sql) {
        auto s = store->db().Prepare(sql);
        EXPECT_TRUE(s.Step());
        return s.Int64(0);
    }

    std::vector<std::string> Events(const std::string& claim_id) {
        std::vector<std::string> types;
        auto s = store->db().Prepare("SELECT event_type FROM claim_events WHERE claim_id = ? ORDER BY id");
        s.Bind(1, claim_id);
        while (s.Step()) types.push_back(s.Text(0));
        return types;
    }

    void ExpectRejected(const ReceivedMessage& m, Outcome outcome, const char* code, const std::string& detail_part) {
        EXPECT_EQ(handler.Process(m, out), outcome);
        ASSERT_EQ(out.sent.size(), 1u);
        const auto& e = out.sent[0];
        EXPECT_EQ(e.route, Route::Error);
        EXPECT_EQ(e.body, m.body) << "harbor.claims.error must get the original bytes unchanged";
        EXPECT_EQ(e.label, std::string("ERR:") + code + ":Intake");
        EXPECT_EQ(e.correlation_id, m.correlation_id);
        EXPECT_EQ(e.app_specific, m.app_specific);

        EXPECT_EQ(Count("SELECT COUNT(*) FROM claims"), 0) << "no claim row for an untrustworthy message";
        auto s = store->db().Prepare(
            "SELECT service, queue, msmq_message_id, error_code, detail, raw_body, created_utc FROM error_log");
        ASSERT_TRUE(s.Step());
        EXPECT_EQ(s.Text(0), "Intake");
        EXPECT_EQ(s.Text(1), kQueue);
        EXPECT_EQ(s.Text(2), m.IdText());
        EXPECT_EQ(s.Text(3), code);
        EXPECT_NE(s.Text(4).find(detail_part), std::string::npos) << s.Text(4);
        EXPECT_EQ(s.Blob(5), m.body);
        EXPECT_EQ(s.Int64(6), kNow);
        EXPECT_FALSE(s.Step());
        EXPECT_FALSE(store->InTransaction());
    }
};

}  // namespace

// --- Happy path ---------------------------------------------------------------------------

TEST_F(IntakeTest, NewClaimIsSavedAndForwarded) {
    EXPECT_EQ(handler.Process(Submit(SampleBody()), out), Outcome::Forwarded);

    const auto c = store->GetClaim("CLM-000123");
    ASSERT_TRUE(c);
    EXPECT_EQ(c->status, "RECEIVED");
    EXPECT_EQ(c->correlation_id, kCorr);
    EXPECT_EQ(c->patient_id, "P-1001");
    EXPECT_EQ(c->provider_npi, "1234567893");
    EXPECT_EQ(c->payer_code, "PAYER-A");
    EXPECT_EQ(c->service_date, "20261105");
    EXPECT_EQ(c->cpt_code, "99213");
    EXPECT_EQ(c->icd10_code, "J06.9");
    EXPECT_EQ(c->units, 1);
    EXPECT_EQ(c->billed_amount_cents, 15000);
    EXPECT_EQ(c->received_utc, kNow);
    EXPECT_EQ(c->updated_utc, kNow);
    EXPECT_FALSE(c->plan_code);

    EXPECT_EQ(Events("CLM-000123"), (std::vector<std::string>{"RECEIVED", "FORWARDED"}));
    EXPECT_FALSE(store->InTransaction()) << "the SQLite transaction must be committed before returning";
}

TEST_F(IntakeTest, ForwardedMessageIsClaimReceivedWithSection3Properties) {
    handler.Process(Submit(SampleBody()), out);

    ASSERT_EQ(out.sent.size(), 1u);
    const auto& f = out.sent[0];
    EXPECT_EQ(f.route, Route::Validate);
    EXPECT_EQ(f.label, "ClaimReceived");
    EXPECT_EQ(f.app_specific, 2u);
    EXPECT_EQ(msg::CorrelationIdFromMsmq(f.correlation_id), kCorr);

    ASSERT_EQ(msg::CheckEnvelope(f.body, msg::MsgType::ClaimReceived), msg::EnvelopeError::Ok);
    const auto h = msg::ReadHeader(f.body);
    EXPECT_EQ(msg::GetField(h.correlation_id), kCorr) << "correlation ID carried unchanged";
    EXPECT_EQ(h.created_utc, kNow);

    const auto expected = SampleBody();
    const auto got = msg::DecodeBody<msg::ClaimBody>(f.body);
    EXPECT_EQ(std::memcmp(&got, &expected, sizeof got), 0) << "an already-clean claim is forwarded byte for byte";
}

TEST_F(IntakeTest, FieldsAreTrimmedAndUpperCased) {
    msg::ClaimBody b{};
    msg::SetField(b.claim_id, "  clm-000777 ");
    msg::SetField(b.patient_id, " p-1001");
    msg::SetField(b.provider_npi, "1234567893");
    msg::SetField(b.payer_code, "payer-a ");
    msg::SetField(b.service_date, "20261105");
    msg::SetField(b.cpt_code, "99213");
    msg::SetField(b.icd10_code, " j06.9  ");
    b.units = 2;
    b.billed_amount_cents = 30000;

    EXPECT_EQ(handler.Process(Submit(b), out), Outcome::Forwarded);

    const auto c = store->GetClaim("CLM-000777");
    ASSERT_TRUE(c) << "stored under the normalized claim_id";
    EXPECT_EQ(c->patient_id, "P-1001");
    EXPECT_EQ(c->payer_code, "PAYER-A");
    EXPECT_EQ(c->icd10_code, "J06.9");
    EXPECT_EQ(c->units, 2);
    EXPECT_EQ(c->billed_amount_cents, 30000);

    const auto f = msg::DecodeBody<msg::ClaimBody>(out.sent.at(0).body);
    EXPECT_EQ(msg::GetField(f.claim_id), "CLM-000777");
    EXPECT_EQ(msg::GetField(f.patient_id), "P-1001");
    EXPECT_EQ(msg::GetField(f.payer_code), "PAYER-A");
    EXPECT_EQ(msg::GetField(f.icd10_code), "J06.9");
    EXPECT_EQ(f.claim_id[10], '\0') << "null-padded after normalizing";
}

TEST_F(IntakeTest, FullWidthFieldsSurvive) {
    auto b = SampleBody();
    msg::SetField(b.claim_id, "CLM-0000000000000001");  // exactly 20 chars, no terminator
    msg::SetField(b.patient_id, "P-12345678901234");     // exactly 16
    EXPECT_EQ(handler.Process(Submit(b), out), Outcome::Forwarded);
    EXPECT_TRUE(store->GetClaim("CLM-0000000000000001"));
    const auto f = msg::DecodeBody<msg::ClaimBody>(out.sent.at(0).body);
    EXPECT_EQ(msg::GetField(f.claim_id), "CLM-0000000000000001");
    EXPECT_EQ(msg::GetField(f.patient_id), "P-12345678901234");
}

TEST_F(IntakeTest, NoReferenceDataIsChecked) {
    // Section 6.1 "Does NOT apply business rules": unknown patient, provider, payer and
    // CPT all pass Intake (the Validator rejects them later).
    auto b = SampleBody();
    msg::SetField(b.patient_id, "P-NOBODY");
    msg::SetField(b.provider_npi, "0000000000");
    msg::SetField(b.payer_code, "ACME");
    msg::SetField(b.cpt_code, "99999");
    b.billed_amount_cents = -5;
    EXPECT_EQ(handler.Process(Submit(b), out), Outcome::Forwarded);
    EXPECT_EQ(store->GetClaim("CLM-000123")->status, "RECEIVED");
}

// --- Idempotency (step 5) ------------------------------------------------------------------

TEST_F(IntakeTest, RedeliveryWhileReceivedReforwardsWithoutSecondRow) {
    const auto m = Submit(SampleBody());
    EXPECT_EQ(handler.Process(m, out), Outcome::Forwarded);
    now += 5000;
    EXPECT_EQ(handler.Process(m, out), Outcome::Reforwarded);

    EXPECT_EQ(Count("SELECT COUNT(*) FROM claims"), 1);
    EXPECT_EQ(store->GetClaim("CLM-000123")->received_utc, kNow) << "the original row is untouched";
    EXPECT_EQ(Events("CLM-000123"), (std::vector<std::string>{"RECEIVED", "FORWARDED", "FORWARDED"}));
    const auto sent = out.To(Route::Validate);
    ASSERT_EQ(sent.size(), 2u);
    EXPECT_EQ(msg::CorrelationIdFromMsmq(sent[1].correlation_id), kCorr);
}

TEST_F(IntakeTest, ReforwardSendsTheStoredClaim) {
    handler.Process(Submit(SampleBody()), out);
    // Same claim_id, different data and correlation ID, while still RECEIVED.
    auto b = SampleBody();
    b.billed_amount_cents = 99999;
    const char* other = "aaaaaaaa-0000-4000-8000-000000000002";
    EXPECT_EQ(handler.Process(Submit(b, other), out), Outcome::Reforwarded);

    const auto f = out.To(Route::Validate).at(1);
    EXPECT_EQ(msg::DecodeBody<msg::ClaimBody>(f.body).billed_amount_cents, 15000);
    EXPECT_EQ(msg::CorrelationIdFromMsmq(f.correlation_id), kCorr);
    EXPECT_EQ(msg::GetField(msg::ReadHeader(f.body).correlation_id), kCorr);
}

class IntakeDuplicateTest : public IntakeTest, public ::testing::WithParamInterface<const char*> {};

TEST_P(IntakeDuplicateTest, ClaimPastReceivedIsNotForwarded) {
    handler.Process(Submit(SampleBody()), out);
    store->db().Prepare("UPDATE claims SET status = ? WHERE claim_id = 'CLM-000123'").Bind(1, GetParam()).Exec();
    out.sent.clear();

    const char* other = "bbbbbbbb-0000-4000-8000-000000000003";
    EXPECT_EQ(handler.Process(Submit(SampleBody(), other), out), Outcome::Duplicate);

    EXPECT_TRUE(out.sent.empty()) << "a duplicate must not be forwarded";
    EXPECT_EQ(store->GetClaim("CLM-000123")->status, GetParam()) << "status untouched";
    EXPECT_EQ(Events("CLM-000123"), (std::vector<std::string>{"RECEIVED", "FORWARDED", "DUPLICATE_SUBMISSION"}));
    auto s = store->db().Prepare(
        "SELECT correlation_id, service, detail FROM claim_events WHERE event_type = 'DUPLICATE_SUBMISSION'");
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Text(0), other) << "the event points at the duplicate submission";
    EXPECT_EQ(s.Text(1), "Intake");
    EXPECT_NE(s.Text(2).find(GetParam()), std::string::npos);
    EXPECT_EQ(Count("SELECT COUNT(*) FROM error_log"), 0);
    EXPECT_FALSE(store->InTransaction());
}

INSTANTIATE_TEST_SUITE_P(LaterStatuses, IntakeDuplicateTest,
                         ::testing::Values("VALIDATED", "REJECTED", "ADJUDICATED", "ERROR"));

// --- BAD_ENVELOPE (step 2) -------------------------------------------------------------------

TEST_F(IntakeTest, BadMagic) {
    auto raw = msg::Encode(msg::MakeHeader(msg::MsgType::ClaimSubmit, kCorr, 1), SampleBody());
    raw[0] = 'X';
    ExpectRejected(Received(raw), Outcome::BadEnvelope, "BAD_ENVELOPE", "bad magic");
}

TEST_F(IntakeTest, BadVersion) {
    auto raw = msg::Encode(msg::MakeHeader(msg::MsgType::ClaimSubmit, kCorr, 1), SampleBody());
    raw[4] = 2;
    ExpectRejected(Received(raw), Outcome::BadEnvelope, "BAD_ENVELOPE", "version");
}

TEST_F(IntakeTest, WrongMessageType) {
    // A perfectly valid ClaimReceived is still the wrong type for harbor.claims.intake.
    const auto raw = msg::Encode(msg::MakeHeader(msg::MsgType::ClaimReceived, kCorr, 1), SampleBody());
    ExpectRejected(Received(raw), Outcome::BadEnvelope, "BAD_ENVELOPE", "type");
}

TEST_F(IntakeTest, TruncatedBody) {
    auto raw = msg::Encode(msg::MakeHeader(msg::MsgType::ClaimSubmit, kCorr, 1), SampleBody());
    raw.resize(raw.size() - 10);
    ExpectRejected(Received(raw), Outcome::BadEnvelope, "BAD_ENVELOPE", "131 bytes");
}

TEST_F(IntakeTest, ShorterThanHeader) {
    ExpectRejected(Received({0x48, 0x43, 0x43}), Outcome::BadEnvelope, "BAD_ENVELOPE", "header");
}

TEST_F(IntakeTest, EmptyBody) {
    ExpectRejected(Received({}), Outcome::BadEnvelope, "BAD_ENVELOPE", "0 bytes");
}

// --- BAD_FIELDS (step 3) ---------------------------------------------------------------------

TEST_F(IntakeTest, BlankClaimId) {
    auto b = SampleBody();
    msg::SetField(b.claim_id, "");
    ExpectRejected(Submit(b), Outcome::BadFields, "BAD_FIELDS", "claim_id is blank");
}

TEST_F(IntakeTest, WhitespaceOnlyClaimId) {
    auto b = SampleBody();
    msg::SetField(b.claim_id, "    ");
    ExpectRejected(Submit(b), Outcome::BadFields, "BAD_FIELDS", "claim_id is blank");
}

TEST_F(IntakeTest, ZeroUnits) {
    auto b = SampleBody();
    b.units = 0;
    ExpectRejected(Submit(b), Outcome::BadFields, "BAD_FIELDS", "units must be >= 1 (got 0)");
}

TEST_F(IntakeTest, ImpossibleServiceDate) {
    auto b = SampleBody();
    msg::SetField(b.service_date, "20250229");  // 2025 is not a leap year
    ExpectRejected(Submit(b), Outcome::BadFields, "BAD_FIELDS", "service_date '20250229'");
}

TEST_F(IntakeTest, NonNumericServiceDate) {
    auto b = SampleBody();
    msg::SetField(b.service_date, "NOV-5-26");
    ExpectRejected(Submit(b), Outcome::BadFields, "BAD_FIELDS", "service_date");
}

TEST_F(IntakeTest, CorrelationIdThatIsNotAGuid) {
    // Header text is not a GUID; the MSMQ correlation property is whatever the sender set.
    const auto raw = msg::Encode(msg::MakeHeader(msg::MsgType::ClaimSubmit, "not-a-guid", 1), SampleBody());
    ExpectRejected(Received(raw), Outcome::BadFields, "BAD_FIELDS", "correlation_id 'not-a-guid' is not a GUID");
}

TEST_F(IntakeTest, NonAsciiByteInATextField) {
    auto b = SampleBody();
    b.patient_id[2] = static_cast<char>(0xE9);  // 'é' in Latin-1
    ExpectRejected(Submit(b), Outcome::BadFields, "BAD_FIELDS", "patient_id contains");
}

TEST_F(IntakeTest, ControlCharacterInClaimId) {
    auto b = SampleBody();
    b.claim_id[3] = '\t';
    ExpectRejected(Submit(b), Outcome::BadFields, "BAD_FIELDS", "claim_id contains");
}

TEST_F(IntakeTest, AllProblemsAreReportedTogether) {
    auto b = SampleBody();
    msg::SetField(b.claim_id, "");
    b.units = 0;
    msg::SetField(b.service_date, "20261340");
    ExpectRejected(Submit(b), Outcome::BadFields, "BAD_FIELDS", "claim_id is blank; units must be >= 1");
}

// --- Failures roll back (section 7) ----------------------------------------------------------

TEST_F(IntakeTest, SendFailureRollsBackTheClaim) {
    out.fail_on = Route::Validate;
    EXPECT_THROW(handler.Process(Submit(SampleBody()), out), std::runtime_error);
    EXPECT_EQ(Count("SELECT COUNT(*) FROM claims"), 0) << "the redelivery must start from scratch";
    EXPECT_EQ(Count("SELECT COUNT(*) FROM claim_events"), 0);
    EXPECT_FALSE(store->InTransaction());

    out.fail_on.reset();
    EXPECT_EQ(handler.Process(Submit(SampleBody()), out), Outcome::Forwarded) << "the redelivery succeeds";
}

TEST_F(IntakeTest, ErrorQueueFailureRollsBackTheErrorLog) {
    out.fail_on = Route::Error;
    EXPECT_THROW(handler.Process(Received({1, 2, 3}), out), std::runtime_error);
    EXPECT_EQ(Count("SELECT COUNT(*) FROM error_log"), 0);
    EXPECT_FALSE(store->InTransaction());
}

TEST_F(IntakeTest, HandleIsProcess) {
    IMessageHandler& h = handler;
    h.Handle(Submit(SampleBody()), out);
    EXPECT_EQ(out.To(Route::Validate).size(), 1u);
}

// --- Free functions --------------------------------------------------------------------------

TEST(IntakeFunctions, CheckFieldsAcceptsTheSampleClaim) {
    const auto h = msg::MakeHeader(msg::MsgType::ClaimSubmit, kCorr, 1);
    EXPECT_TRUE(CheckFields(h, SampleBody()).empty());
}

TEST(IntakeFunctions, BuildClaimReceivedRoundTrips) {
    const auto rec = ClaimFromBody(SampleBody(), kCorr, 77);
    const auto raw = BuildClaimReceived(rec, 88);
    ASSERT_EQ(msg::CheckEnvelope(raw, msg::MsgType::ClaimReceived), msg::EnvelopeError::Ok);
    EXPECT_EQ(msg::ReadHeader(raw).created_utc, 88);
    const auto back = ClaimFromBody(msg::DecodeBody<msg::ClaimBody>(raw), kCorr, 77);
    EXPECT_EQ(back.claim_id, rec.claim_id);
    EXPECT_EQ(back.icd10_code, rec.icd10_code);
    EXPECT_EQ(back.units, rec.units);
    EXPECT_EQ(back.billed_amount_cents, rec.billed_amount_cents);
}

TEST(IntakeFunctions, OutcomeNames) {
    EXPECT_STREQ(ToString(Outcome::Forwarded), "FORWARDED");
    EXPECT_STREQ(ToString(Outcome::Reforwarded), "REFORWARDED");
    EXPECT_STREQ(ToString(Outcome::Duplicate), "DUPLICATE");
    EXPECT_STREQ(ToString(Outcome::BadEnvelope), "BAD_ENVELOPE");
    EXPECT_STREQ(ToString(Outcome::BadFields), "BAD_FIELDS");
}
