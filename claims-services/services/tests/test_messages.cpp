// Unit tests for messages.h - the binary contracts of DESIGN.md section 4.
#include <gtest/gtest.h>

#include <cstddef>

#include "messages.h"

using namespace hc::msg;

namespace {

const char* kCorr = "3f2a1b4c-5d6e-4f70-8192-a3b4c5d6e7f8";

ClaimBody SampleBody() {
    ClaimBody c{};
    SetField(c.claim_id, "CLM-000123");
    SetField(c.patient_id, "P-1001");
    SetField(c.provider_npi, "1234567893");
    SetField(c.payer_code, "PAYER-A");
    SetField(c.service_date, "20261105");
    SetField(c.cpt_code, "99213");
    SetField(c.icd10_code, "J06.9");
    c.units = 1;
    c.billed_amount_cents = 15000;
    return c;
}

std::vector<std::uint8_t> SampleSubmit() { return Encode(MakeHeader(MsgType::ClaimSubmit, kCorr, 1000), SampleBody()); }

}  // namespace

// --- Sizes and offsets (also enforced by static_assert at compile time) -------------

TEST(MessageLayout, SizesMatchSpec) {
    EXPECT_EQ(sizeof(MsgHeader), 56u);
    EXPECT_EQ(sizeof(ClaimBody), 85u);
    EXPECT_EQ(sizeof(ClaimValidatedBody), 103u);
    EXPECT_EQ(sizeof(ClaimResultBody), 68u);
}

TEST(MessageLayout, HeaderOffsets) {
    EXPECT_EQ(offsetof(MsgHeader, magic), 0u);
    EXPECT_EQ(offsetof(MsgHeader, version), 4u);
    EXPECT_EQ(offsetof(MsgHeader, msg_type), 6u);
    EXPECT_EQ(offsetof(MsgHeader, body_length), 8u);
    EXPECT_EQ(offsetof(MsgHeader, correlation_id), 12u);
    EXPECT_EQ(offsetof(MsgHeader, created_utc), 48u);
}

TEST(MessageLayout, ClaimBodyOffsets) {
    EXPECT_EQ(offsetof(ClaimBody, claim_id), 0u);
    EXPECT_EQ(offsetof(ClaimBody, patient_id), 20u);
    EXPECT_EQ(offsetof(ClaimBody, provider_npi), 36u);
    EXPECT_EQ(offsetof(ClaimBody, payer_code), 46u);
    EXPECT_EQ(offsetof(ClaimBody, service_date), 54u);
    EXPECT_EQ(offsetof(ClaimBody, cpt_code), 62u);
    EXPECT_EQ(offsetof(ClaimBody, icd10_code), 67u);
    EXPECT_EQ(offsetof(ClaimBody, units), 75u);
    EXPECT_EQ(offsetof(ClaimBody, billed_amount_cents), 77u);
}

TEST(MessageLayout, ValidatedAndResultOffsets) {
    EXPECT_EQ(offsetof(ClaimValidatedBody, plan_code), 85u);
    EXPECT_EQ(offsetof(ClaimValidatedBody, coinsurance_bps), 93u);
    EXPECT_EQ(offsetof(ClaimValidatedBody, copay_cents), 95u);
    EXPECT_EQ(offsetof(ClaimResultBody, status), 20u);
    EXPECT_EQ(offsetof(ClaimResultBody, reject_code), 32u);
    EXPECT_EQ(offsetof(ClaimResultBody, allowed_cents), 36u);
    EXPECT_EQ(offsetof(ClaimResultBody, paid_cents), 44u);
    EXPECT_EQ(offsetof(ClaimResultBody, patient_resp_cents), 52u);
    EXPECT_EQ(offsetof(ClaimResultBody, processed_utc), 60u);
}

TEST(MessageLayout, BodySizePerType) {
    EXPECT_EQ(BodySize(MsgType::ClaimSubmit), 85u);
    EXPECT_EQ(BodySize(MsgType::ClaimReceived), 85u);
    EXPECT_EQ(BodySize(MsgType::ClaimValidated), 103u);
    EXPECT_EQ(BodySize(MsgType::ClaimResult), 68u);
    EXPECT_EQ(BodySize(std::uint16_t{0}), 0u);
    EXPECT_EQ(BodySize(std::uint16_t{5}), 0u);
}

// --- Golden bytes: the header must be byte-for-byte what section 4.1 says ----------

TEST(MessageEncoding, HeaderGoldenBytes) {
    const auto raw = SampleSubmit();
    ASSERT_EQ(raw.size(), 141u);
    // magic "HCCL", version 1, type 1, body_length 85 - all little-endian
    const std::uint8_t expected[12] = {'H', 'C', 'C', 'L', 1, 0, 1, 0, 85, 0, 0, 0};
    EXPECT_EQ(0, std::memcmp(raw.data(), expected, sizeof(expected)));
    EXPECT_EQ(0, std::memcmp(raw.data() + 12, kCorr, 36));
    // created_utc = 1000 at offset 48
    EXPECT_EQ(raw[48], 0xE8);
    EXPECT_EQ(raw[49], 0x03);
}

TEST(MessageEncoding, BodyGoldenBytes) {
    const auto raw = SampleSubmit();
    const std::uint8_t* body = raw.data() + 56;
    EXPECT_EQ(0, std::memcmp(body, "CLM-000123\0\0\0\0\0\0\0\0\0\0", 20));
    EXPECT_EQ(0, std::memcmp(body + 36, "1234567893", 10));  // exactly full: no terminator
    EXPECT_EQ(body[75], 1);                                   // units, little-endian
    EXPECT_EQ(body[76], 0);
    EXPECT_EQ(body[77], 0x98);  // 15000 = 0x3A98
    EXPECT_EQ(body[78], 0x3A);
}

TEST(MessageEncoding, RoundTrip) {
    const auto raw = SampleSubmit();
    const auto h = ReadHeader(raw);
    EXPECT_EQ(h.magic, kMagic);
    EXPECT_EQ(GetField(h.correlation_id), kCorr);
    const auto c = DecodeBody<ClaimBody>(raw);
    EXPECT_EQ(GetField(c.claim_id), "CLM-000123");
    EXPECT_EQ(GetField(c.provider_npi), "1234567893");
    EXPECT_EQ(GetField(c.icd10_code), "J06.9");
    EXPECT_EQ(c.units, 1);
    EXPECT_EQ(c.billed_amount_cents, 15000);
}

TEST(MessageEncoding, ValidatedRoundTrip) {
    ClaimValidatedBody v{};
    v.claim = SampleBody();
    SetField(v.plan_code, "PA-PPO");
    v.coinsurance_bps = 2000;
    v.copay_cents = 2500;
    const auto raw = Encode(MakeHeader(MsgType::ClaimValidated, kCorr, 1), v);
    ASSERT_EQ(raw.size(), 159u);
    EXPECT_EQ(CheckEnvelope(raw, MsgType::ClaimValidated), EnvelopeError::Ok);
    const auto out = DecodeBody<ClaimValidatedBody>(raw);
    EXPECT_EQ(GetField(out.plan_code), "PA-PPO");  // exactly full
    EXPECT_EQ(out.coinsurance_bps, 2000);
    EXPECT_EQ(out.copay_cents, 2500);
    EXPECT_EQ(GetField(out.claim.claim_id), "CLM-000123");
}

TEST(MessageEncoding, ResultRoundTrip) {
    ClaimResultBody r{};
    SetField(r.claim_id, "CLM-000123");
    SetField(r.status, "ADJUDICATED");
    r.allowed_cents = 12000;
    r.paid_cents = 3600;
    r.patient_resp_cents = 8400;
    const auto raw = Encode(MakeHeader(MsgType::ClaimResult, kCorr, 1), r);
    ASSERT_EQ(raw.size(), 124u);
    const auto out = DecodeBody<ClaimResultBody>(raw);
    EXPECT_EQ(GetField(out.status), "ADJUDICATED");
    EXPECT_EQ(GetField(out.reject_code), "");
    EXPECT_EQ(out.allowed_cents, out.paid_cents + out.patient_resp_cents);
}

TEST(MessageEncoding, DecodeBodyRejectsShortBuffer) {
    auto raw = SampleSubmit();
    raw.resize(100);
    EXPECT_THROW(DecodeBody<ClaimBody>(raw), std::invalid_argument);
}

// --- Fixed-width fields ---------------------------------------------------------------

TEST(Fields, NullPadsShortValues) {
    char f[8];
    std::memset(f, 'X', sizeof(f));
    SetField(f, "AB");
    EXPECT_EQ(f[0], 'A');
    for (int i = 2; i < 8; ++i) EXPECT_EQ(f[i], '\0');
}

TEST(Fields, FullWidthHasNoTerminator) {
    char f[5];
    SetField(f, "99213");
    EXPECT_EQ(GetField(f), "99213");
}

TEST(Fields, EmptyValue) {
    char f[4];
    SetField(f, "");
    EXPECT_EQ(GetField(f), "");
}

TEST(Fields, TooLongThrows) {
    char f[5];
    EXPECT_THROW(SetField(f, "123456"), std::length_error);
}

TEST(Fields, NonAsciiOrNulThrows) {
    char f[8];
    EXPECT_THROW(SetField(f, "caf\xC3\xA9"), std::invalid_argument);
    EXPECT_THROW(SetField(f, std::string_view("A\0B", 3)), std::invalid_argument);
}

TEST(Fields, GetStopsAtFirstNul) {
    const char f[6] = {'A', 'B', '\0', 'C', 'D', 'E'};
    EXPECT_EQ(GetField(f), "AB");
}

// --- Envelope check (section 6) ----------------------------------------------------

TEST(Envelope, ValidMessage) { EXPECT_EQ(CheckEnvelope(SampleSubmit(), MsgType::ClaimSubmit), EnvelopeError::Ok); }

TEST(Envelope, TooShort) {
    auto raw = SampleSubmit();
    raw.resize(55);
    EXPECT_EQ(CheckEnvelope(raw, MsgType::ClaimSubmit), EnvelopeError::TooShort);
    EXPECT_EQ(CheckEnvelope({}, MsgType::ClaimSubmit), EnvelopeError::TooShort);
}

TEST(Envelope, BadMagic) {
    auto raw = SampleSubmit();
    raw[0] = 'X';
    EXPECT_EQ(CheckEnvelope(raw, MsgType::ClaimSubmit), EnvelopeError::BadMagic);
}

TEST(Envelope, BadVersion) {
    auto raw = SampleSubmit();
    raw[4] = 2;
    EXPECT_EQ(CheckEnvelope(raw, MsgType::ClaimSubmit), EnvelopeError::BadVersion);
}

TEST(Envelope, WrongType) {
    EXPECT_EQ(CheckEnvelope(SampleSubmit(), MsgType::ClaimReceived), EnvelopeError::WrongType);
}

TEST(Envelope, TruncatedBody) {
    auto raw = SampleSubmit();
    raw.pop_back();
    EXPECT_EQ(CheckEnvelope(raw, MsgType::ClaimSubmit), EnvelopeError::LengthMismatch);
}

TEST(Envelope, ExtraBytes) {
    auto raw = SampleSubmit();
    raw.push_back(0);
    EXPECT_EQ(CheckEnvelope(raw, MsgType::ClaimSubmit), EnvelopeError::LengthMismatch);
}

TEST(Envelope, BodyLengthFieldLies) {
    auto raw = SampleSubmit();
    raw[8] = 84;  // header claims 84 bytes, 85 were sent
    EXPECT_EQ(CheckEnvelope(raw, MsgType::ClaimSubmit), EnvelopeError::LengthMismatch);
}

TEST(Envelope, ConsistentButWrongSizeForType) {
    // body_length matches the bytes, but a ClaimSubmit body must be 85 bytes.
    auto raw = SampleSubmit();
    raw.resize(56 + 10);
    raw[8] = 10;
    EXPECT_EQ(CheckEnvelope(raw, MsgType::ClaimSubmit), EnvelopeError::LengthMismatch);
}

TEST(Envelope, EveryErrorHasText) {
    for (auto e : {EnvelopeError::Ok, EnvelopeError::TooShort, EnvelopeError::BadMagic, EnvelopeError::BadVersion,
                   EnvelopeError::WrongType, EnvelopeError::LengthMismatch}) {
        EXPECT_STRNE(ToString(e), "");
    }
}

// --- Correlation ID for PROPID_M_CORRELATIONID (section 3) ----------------------------

TEST(CorrelationId, MatchesPythonBytesLe) {
    // uuid.UUID("00112233-4455-6677-8899-aabbccddeeff").bytes_le
    const auto id = CorrelationIdToMsmq("00112233-4455-6677-8899-aabbccddeeff");
    const std::uint8_t expected[20] = {0x33, 0x22, 0x11, 0x00, 0x55, 0x44, 0x77, 0x66, 0x88, 0x99,
                                       0xaa, 0xbb, 0xcc, 0xdd, 0xee, 0xff, 0, 0, 0, 0};
    EXPECT_EQ(0, std::memcmp(id.data(), expected, 20));
}

TEST(CorrelationId, RoundTripAndBraces) {
    EXPECT_EQ(CorrelationIdFromMsmq(CorrelationIdToMsmq(kCorr)), kCorr);
    EXPECT_EQ(CorrelationIdFromMsmq(CorrelationIdToMsmq("{3F2A1B4C-5D6E-4F70-8192-A3B4C5D6E7F8}")), kCorr);
}

TEST(CorrelationId, RejectsNonGuid) {
    EXPECT_THROW(CorrelationIdToMsmq(""), std::invalid_argument);
    EXPECT_THROW(CorrelationIdToMsmq("not-a-guid"), std::invalid_argument);
    EXPECT_THROW(CorrelationIdToMsmq("3f2a1b4c-5d6e-4f70-8192-a3b4c5d6e7fZ"), std::invalid_argument);
    EXPECT_THROW(CorrelationIdToMsmq("3f2a1b4c55d6e-4f70-8192-a3b4c5d6e7f8"), std::invalid_argument);
}
