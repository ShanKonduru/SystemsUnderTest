// Binary message contracts - DESIGN.md section 4.
//
// Encoding rules:
//   * Little-endian integers (x64 Windows, so the structs are copied as-is).
//   * Strings are fixed-width ASCII, null-padded. A full field has NO terminator.
//   * Money is int64 cents; percentages are uint16 basis points.
//   * Dates are char[8] YYYYMMDD; timestamps are int64 epoch milliseconds (UTC).
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

namespace hc::msg {

inline constexpr std::uint32_t kMagic = 0x4C434348;  // bytes 'F','T','C','L'
inline constexpr std::uint16_t kVersion = 1;

enum class MsgType : std::uint16_t {
    ClaimSubmit = 1,
    ClaimReceived = 2,
    ClaimValidated = 3,
    ClaimResult = 4,
};

#pragma pack(push, 1)

// 4.1 Common header (56 bytes)
struct MsgHeader {
    std::uint32_t magic;
    std::uint16_t version;
    std::uint16_t msg_type;
    std::uint32_t body_length;
    char correlation_id[36];
    std::int64_t created_utc;
};

// 4.2 ClaimSubmit (type 1) and ClaimReceived (type 2) body (85 bytes)
struct ClaimBody {
    char claim_id[20];
    char patient_id[16];
    char provider_npi[10];
    char payer_code[8];
    char service_date[8];
    char cpt_code[5];
    char icd10_code[8];
    std::uint16_t units;
    std::int64_t billed_amount_cents;
};

// 4.3 ClaimValidated (type 3) body (103 bytes)
struct ClaimValidatedBody {
    ClaimBody claim;
    char plan_code[8];
    std::uint16_t coinsurance_bps;
    std::int64_t copay_cents;
};

// 4.4 ClaimResult (type 4) body (68 bytes)
struct ClaimResultBody {
    char claim_id[20];
    char status[12];
    char reject_code[4];
    std::int64_t allowed_cents;
    std::int64_t paid_cents;
    std::int64_t patient_resp_cents;
    std::int64_t processed_utc;
};

#pragma pack(pop)

static_assert(sizeof(MsgHeader) == 56, "MsgHeader must be 56 bytes (section 4.1)");
static_assert(sizeof(ClaimBody) == 85, "ClaimSubmit/ClaimReceived body must be 85 bytes (section 4.2)");
static_assert(sizeof(ClaimValidatedBody) == 103, "ClaimValidated body must be 103 bytes (section 4.3)");
static_assert(sizeof(ClaimResultBody) == 68, "ClaimResult body must be 68 bytes (section 4.4)");

// Offsets that the spec tables pin down explicitly.
static_assert(offsetof(MsgHeader, correlation_id) == 12);
static_assert(offsetof(MsgHeader, created_utc) == 48);
static_assert(offsetof(ClaimBody, units) == 75);
static_assert(offsetof(ClaimBody, billed_amount_cents) == 77);
static_assert(offsetof(ClaimValidatedBody, plan_code) == 85);
static_assert(offsetof(ClaimValidatedBody, copay_cents) == 95);
static_assert(offsetof(ClaimResultBody, allowed_cents) == 36);
static_assert(offsetof(ClaimResultBody, processed_utc) == 60);

// Body size for a message type; 0 for an unknown type.
std::size_t BodySize(MsgType type) noexcept;
std::size_t BodySize(std::uint16_t raw_type) noexcept;

// --- Fixed-width string fields ----------------------------------------------

// Copies `value` into a fixed-width field and null-pads the rest.
// Throws std::length_error if the value does not fit, or std::invalid_argument
// if it contains non-ASCII bytes or an embedded NUL.
void SetField(char* dst, std::size_t width, std::string_view value);

template <std::size_t N>
void SetField(char (&dst)[N], std::string_view value) { SetField(dst, N, value); }

// Reads a fixed-width field up to the first NUL (or the full width).
std::string GetField(const char* src, std::size_t width);

template <std::size_t N>
std::string GetField(const char (&src)[N]) { return GetField(src, N); }

// --- Envelope -----------------------------------------------------------------

enum class EnvelopeError {
    Ok,
    TooShort,        // fewer bytes than a header
    BadMagic,
    BadVersion,
    WrongType,       // not the type this service expects
    LengthMismatch,  // body_length != actual body bytes, or != the size of the type
};

const char* ToString(EnvelopeError e) noexcept;

// Checks magic, version, the expected type, and that body_length matches both the
// bytes received and the fixed size of that message type (section 6, envelope check).
EnvelopeError CheckEnvelope(std::span<const std::uint8_t> raw, MsgType expected) noexcept;

// Reads the header without validating it. Requires raw.size() >= sizeof(MsgHeader).
MsgHeader ReadHeader(std::span<const std::uint8_t> raw);

MsgHeader MakeHeader(MsgType type, std::string_view correlation_id, std::int64_t created_utc);

// --- Encode / decode ------------------------------------------------------------

std::vector<std::uint8_t> EncodeRaw(const MsgHeader& header, const void* body, std::size_t body_size);

template <class Body>
std::vector<std::uint8_t> Encode(const MsgHeader& header, const Body& body) {
    return EncodeRaw(header, &body, sizeof(Body));
}

// Copies the body out of a message whose envelope has already been checked.
// Throws std::invalid_argument if the buffer is too small.
template <class Body>
Body DecodeBody(std::span<const std::uint8_t> raw) {
    if (raw.size() < sizeof(MsgHeader) + sizeof(Body)) {
        throw std::invalid_argument("message too short for body");
    }
    Body body;
    std::memcpy(&body, raw.data() + sizeof(MsgHeader), sizeof(Body));
    return body;
}

// --- Correlation ID <-> MSMQ PROPID_M_CORRELATIONID ---------------------------

using MsmqCorrelationId = std::array<std::uint8_t, 20>;

// "3f2a...-..." GUID text -> 16 GUID bytes in Windows memory order (same as
// Python uuid.UUID(text).bytes_le) followed by 4 zero bytes (section 3).
// Throws std::invalid_argument for text that is not a GUID.
MsmqCorrelationId CorrelationIdToMsmq(std::string_view guid_text);

// Inverse of CorrelationIdToMsmq; lower-case GUID text without braces.
std::string CorrelationIdFromMsmq(const MsmqCorrelationId& id);

}  // namespace hc::msg
