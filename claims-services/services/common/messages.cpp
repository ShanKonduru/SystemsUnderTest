#include "messages.h"

#include <cstdio>

namespace hc::msg {

std::size_t BodySize(MsgType type) noexcept {
    switch (type) {
        case MsgType::ClaimSubmit:
        case MsgType::ClaimReceived:
            return sizeof(ClaimBody);
        case MsgType::ClaimValidated:
            return sizeof(ClaimValidatedBody);
        case MsgType::ClaimResult:
            return sizeof(ClaimResultBody);
    }
    return 0;
}

std::size_t BodySize(std::uint16_t raw_type) noexcept {
    if (raw_type < 1 || raw_type > 4) return 0;
    return BodySize(static_cast<MsgType>(raw_type));
}

void SetField(char* dst, std::size_t width, std::string_view value) {
    if (value.size() > width) {
        throw std::length_error("value '" + std::string(value) + "' is longer than field width " +
                                std::to_string(width));
    }
    for (char c : value) {
        const auto u = static_cast<unsigned char>(c);
        if (u == 0 || u > 0x7F) {
            throw std::invalid_argument("field values must be ASCII without NUL bytes");
        }
    }
    std::memset(dst, 0, width);
    std::memcpy(dst, value.data(), value.size());
}

std::string GetField(const char* src, std::size_t width) {
    std::size_t len = 0;
    while (len < width && src[len] != '\0') ++len;
    return std::string(src, len);
}

const char* ToString(EnvelopeError e) noexcept {
    switch (e) {
        case EnvelopeError::Ok: return "OK";
        case EnvelopeError::TooShort: return "message shorter than the 56-byte header";
        case EnvelopeError::BadMagic: return "bad magic (expected HCCL)";
        case EnvelopeError::BadVersion: return "unsupported version";
        case EnvelopeError::WrongType: return "unexpected message type";
        case EnvelopeError::LengthMismatch: return "body_length does not match the body";
    }
    return "unknown envelope error";
}

MsgHeader ReadHeader(std::span<const std::uint8_t> raw) {
    if (raw.size() < sizeof(MsgHeader)) throw std::invalid_argument("message shorter than header");
    MsgHeader h;
    std::memcpy(&h, raw.data(), sizeof(h));
    return h;
}

EnvelopeError CheckEnvelope(std::span<const std::uint8_t> raw, MsgType expected) noexcept {
    if (raw.size() < sizeof(MsgHeader)) return EnvelopeError::TooShort;
    MsgHeader h;
    std::memcpy(&h, raw.data(), sizeof(h));
    if (h.magic != kMagic) return EnvelopeError::BadMagic;
    if (h.version != kVersion) return EnvelopeError::BadVersion;
    if (h.msg_type != static_cast<std::uint16_t>(expected)) return EnvelopeError::WrongType;
    const std::size_t actual_body = raw.size() - sizeof(MsgHeader);
    if (h.body_length != actual_body || actual_body != BodySize(expected)) {
        return EnvelopeError::LengthMismatch;
    }
    return EnvelopeError::Ok;
}

MsgHeader MakeHeader(MsgType type, std::string_view correlation_id, std::int64_t created_utc) {
    MsgHeader h{};
    h.magic = kMagic;
    h.version = kVersion;
    h.msg_type = static_cast<std::uint16_t>(type);
    h.body_length = static_cast<std::uint32_t>(BodySize(type));
    SetField(h.correlation_id, correlation_id);
    h.created_utc = created_utc;
    return h;
}

std::vector<std::uint8_t> EncodeRaw(const MsgHeader& header, const void* body, std::size_t body_size) {
    std::vector<std::uint8_t> out(sizeof(MsgHeader) + body_size);
    std::memcpy(out.data(), &header, sizeof(MsgHeader));
    std::memcpy(out.data() + sizeof(MsgHeader), body, body_size);
    return out;
}

namespace {

int HexValue(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

}  // namespace

MsmqCorrelationId CorrelationIdToMsmq(std::string_view text) {
    if (text.size() == 38 && text.front() == '{' && text.back() == '}') {
        text = text.substr(1, 36);
    }
    if (text.size() != 36 || text[8] != '-' || text[13] != '-' || text[18] != '-' || text[23] != '-') {
        throw std::invalid_argument("not a GUID: '" + std::string(text) + "'");
    }
    // Bytes in text order (big-endian, like uuid.bytes).
    std::array<std::uint8_t, 16> be{};
    std::size_t n = 0;
    for (std::size_t i = 0; i < text.size(); ++i) {
        if (i == 8 || i == 13 || i == 18 || i == 23) continue;
        const int hi = HexValue(text[i]);
        const int lo = HexValue(text[i + 1]);
        if (hi < 0 || lo < 0) throw std::invalid_argument("not a GUID: '" + std::string(text) + "'");
        be[n++] = static_cast<std::uint8_t>(hi * 16 + lo);
        ++i;
    }
    // Windows GUID memory order: Data1 (4), Data2 (2), Data3 (2) are little-endian.
    MsmqCorrelationId out{};
    const int order[16] = {3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15};
    for (int i = 0; i < 16; ++i) out[static_cast<std::size_t>(i)] = be[static_cast<std::size_t>(order[i])];
    return out;  // bytes 16..19 stay zero
}

std::string CorrelationIdFromMsmq(const MsmqCorrelationId& id) {
    const int order[16] = {3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15};
    std::uint8_t be[16];
    for (int i = 0; i < 16; ++i) be[order[i]] = id[static_cast<std::size_t>(i)];
    char buf[37];
    std::snprintf(buf, sizeof(buf),
                  "%02x%02x%02x%02x-%02x%02x-%02x%02x-%02x%02x-%02x%02x%02x%02x%02x%02x",
                  be[0], be[1], be[2], be[3], be[4], be[5], be[6], be[7],
                  be[8], be[9], be[10], be[11], be[12], be[13], be[14], be[15]);
    return std::string(buf, 36);
}

}  // namespace hc::msg
