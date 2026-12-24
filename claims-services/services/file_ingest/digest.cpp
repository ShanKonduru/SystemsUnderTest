#include "digest.h"

#include <windows.h>
#include <bcrypt.h>

#include <array>
#include <cstdio>
#include <fstream>
#include <stdexcept>
#include <vector>

namespace hc::digest {

namespace {

class Hasher {
public:
    explicit Hasher(BCRYPT_ALG_HANDLE alg) {
        const NTSTATUS st = BCryptCreateHash(alg, &hash_, nullptr, 0, nullptr, 0, 0);
        if (st < 0) throw std::runtime_error("BCryptCreateHash failed");
        DWORD len = 0;
        ULONG got = 0;
        if (BCryptGetProperty(hash_, BCRYPT_HASH_LENGTH, reinterpret_cast<PUCHAR>(&len), sizeof len, &got, 0) < 0) {
            throw std::runtime_error("BCryptGetProperty(BCRYPT_HASH_LENGTH) failed");
        }
        size_ = len;
    }
    ~Hasher() {
        if (hash_) BCryptDestroyHash(hash_);
    }
    Hasher(const Hasher&) = delete;
    Hasher& operator=(const Hasher&) = delete;

    void Update(const void* data, std::size_t size) {
        if (size == 0) return;
        if (BCryptHashData(hash_, static_cast<PUCHAR>(const_cast<void*>(data)), static_cast<ULONG>(size), 0) < 0) {
            throw std::runtime_error("BCryptHashData failed");
        }
    }
    std::vector<std::uint8_t> Finish() {
        std::vector<std::uint8_t> out(size_);
        if (BCryptFinishHash(hash_, out.data(), static_cast<ULONG>(out.size()), 0) < 0) {
            throw std::runtime_error("BCryptFinishHash failed");
        }
        return out;
    }

private:
    BCRYPT_HASH_HANDLE hash_ = nullptr;
    std::size_t size_ = 0;
};

std::string Hex(const std::vector<std::uint8_t>& bytes) {
    static const char* digits = "0123456789abcdef";
    std::string s;
    s.reserve(bytes.size() * 2);
    for (auto b : bytes) {
        s += digits[b >> 4];
        s += digits[b & 0x0F];
    }
    return s;
}

int HexValue(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

// GUID text -> 16 bytes in RFC 4122 (network, big-endian) order.
std::array<std::uint8_t, 16> GuidBytes(std::string_view text) {
    std::array<std::uint8_t, 16> out{};
    std::size_t n = 0;
    int hi = -1;
    for (char c : text) {
        if (c == '-' || c == '{' || c == '}') continue;
        const int v = HexValue(c);
        if (v < 0 || n >= 16) throw std::invalid_argument("not a GUID: " + std::string(text));
        if (hi < 0) {
            hi = v;
        } else {
            out[n++] = static_cast<std::uint8_t>(hi << 4 | v);
            hi = -1;
        }
    }
    if (n != 16 || hi >= 0) throw std::invalid_argument("not a GUID: " + std::string(text));
    return out;
}

}  // namespace

std::string Sha256Hex(std::span<const std::uint8_t> data) {
    Hasher h(BCRYPT_SHA256_ALG_HANDLE);
    h.Update(data.data(), data.size());
    return Hex(h.Finish());
}

std::string Sha256HexOfFile(const std::filesystem::path& path) {
    std::ifstream in(path, std::ios::binary);
    if (!in) throw std::runtime_error("cannot read " + path.string());
    Hasher h(BCRYPT_SHA256_ALG_HANDLE);
    std::vector<char> buf(64 * 1024);
    while (in) {
        in.read(buf.data(), static_cast<std::streamsize>(buf.size()));
        h.Update(buf.data(), static_cast<std::size_t>(in.gcount()));
    }
    if (in.bad()) throw std::runtime_error("error reading " + path.string());
    return Hex(h.Finish());
}

std::string UuidV5(std::string_view namespace_guid, std::string_view name) {
    const auto ns = GuidBytes(namespace_guid);
    Hasher h(BCRYPT_SHA1_ALG_HANDLE);
    h.Update(ns.data(), ns.size());
    h.Update(name.data(), name.size());
    auto b = h.Finish();
    b[6] = static_cast<std::uint8_t>((b[6] & 0x0F) | 0x50);  // version 5
    b[8] = static_cast<std::uint8_t>((b[8] & 0x3F) | 0x80);  // RFC 4122 variant
    char buf[37];
    std::snprintf(buf, sizeof buf, "%02x%02x%02x%02x-%02x%02x-%02x%02x-%02x%02x-%02x%02x%02x%02x%02x%02x", b[0], b[1],
                  b[2], b[3], b[4], b[5], b[6], b[7], b[8], b[9], b[10], b[11], b[12], b[13], b[14], b[15]);
    return buf;
}

std::string ClaimCorrelationId(const std::string& file_sha256_hex, int seq) {
    return UuidV5(kNamespaceUrl, "hcedi:" + file_sha256_hex + ":" + std::to_string(seq));
}

}  // namespace hc::digest
