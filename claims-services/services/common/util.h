// Small helpers shared by all services.
#pragma once

#include <cstdint>
#include <span>
#include <string>
#include <string_view>

namespace hc {

// Current time, epoch milliseconds UTC.
std::int64_t NowUtcMs();

// "2026-11-12T01:02:03.456Z"
std::string FormatUtcMs(std::int64_t epoch_ms);

std::string Trim(std::string_view s);
std::string ToUpperAscii(std::string_view s);
std::string ToLowerAscii(std::string_view s);

// True for a real calendar date in YYYYMMDD form (leap years included).
bool IsValidYyyymmdd(std::string_view s);

// Days since 1970-01-01 for a YYYYMMDD date. Throws std::invalid_argument if the
// date is not valid (see IsValidYyyymmdd).
std::int64_t EpochDayFromYyyymmdd(std::string_view s);

// The UTC calendar day (days since 1970-01-01) that an epoch-milliseconds time falls on.
std::int64_t EpochDayFromUtcMs(std::int64_t epoch_ms);

// Days since 1970-01-01 -> "YYYYMMDD".
std::string YyyymmddFromEpochDay(std::int64_t epoch_day);

std::wstring Utf8ToWide(std::string_view s);
std::string WideToUtf8(std::wstring_view s);

// New random GUID as lower-case text without braces.
std::string NewGuidString();

// "49 4d 43 4c ..." (lower-case, space separated); used in logs and error details.
std::string HexBytes(std::span<const std::uint8_t> bytes, std::size_t max_bytes = SIZE_MAX);

// Text for a Win32 / HRESULT error code, e.g. "Access is denied. (0x80070005)".
std::string Win32ErrorText(unsigned long code);

}  // namespace hc
