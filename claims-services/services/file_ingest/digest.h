// Hashes and name-based GUIDs for file ingestion - DESIGN.md section 6.4 (Windows CNG).
#pragma once

#include <cstdint>
#include <filesystem>
#include <span>
#include <string>
#include <string_view>

namespace hc::digest {

// Lower-case hex SHA-256 of bytes / of a whole file (read in chunks). Throws std::runtime_error.
std::string Sha256Hex(std::span<const std::uint8_t> data);
std::string Sha256HexOfFile(const std::filesystem::path& path);

// RFC 4122 version 5 (SHA-1, name-based) GUID text, lower-case, no braces.
// namespace_guid is GUID text, e.g. the URL namespace below.
std::string UuidV5(std::string_view namespace_guid, std::string_view name);

inline constexpr const char* kNamespaceUrl = "6ba7b811-9dad-11d1-80b4-00c04fd430c8";

// Section 6.4.1: the correlation ID of claim `seq` in a file, the same every time the
// file is processed: UuidV5(kNamespaceUrl, "hcedi:<sha256 hex>:<seq>").
std::string ClaimCorrelationId(const std::string& file_sha256_hex, int seq);

}  // namespace hc::digest
