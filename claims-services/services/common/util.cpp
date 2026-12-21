#include "util.h"

#include <windows.h>
#include <objbase.h>

#include <chrono>
#include <cstdio>
#include <stdexcept>

#include "messages.h"

namespace hc {

std::int64_t NowUtcMs() {
    using namespace std::chrono;
    return duration_cast<milliseconds>(system_clock::now().time_since_epoch()).count();
}

std::string FormatUtcMs(std::int64_t epoch_ms) {
    using namespace std::chrono;
    const sys_time<milliseconds> tp{milliseconds{epoch_ms}};
    const auto day = floor<days>(tp);
    const year_month_day ymd{day};
    const hh_mm_ss<milliseconds> tod{tp - day};
    char buf[32];
    std::snprintf(buf, sizeof(buf), "%04d-%02u-%02uT%02d:%02d:%02d.%03dZ",
                  static_cast<int>(ymd.year()), static_cast<unsigned>(ymd.month()),
                  static_cast<unsigned>(ymd.day()), static_cast<int>(tod.hours().count()),
                  static_cast<int>(tod.minutes().count()), static_cast<int>(tod.seconds().count()),
                  static_cast<int>(tod.subseconds().count()));
    return buf;
}

std::string Trim(std::string_view s) {
    const auto is_space = [](char c) { return c == ' ' || c == '\t' || c == '\r' || c == '\n'; };
    std::size_t b = 0;
    std::size_t e = s.size();
    while (b < e && is_space(s[b])) ++b;
    while (e > b && is_space(s[e - 1])) --e;
    return std::string(s.substr(b, e - b));
}

std::string ToUpperAscii(std::string_view s) {
    std::string out(s);
    for (char& c : out) {
        if (c >= 'a' && c <= 'z') c = static_cast<char>(c - 'a' + 'A');
    }
    return out;
}

std::string ToLowerAscii(std::string_view s) {
    std::string out(s);
    for (char& c : out) {
        if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    }
    return out;
}

bool IsValidYyyymmdd(std::string_view s) {
    if (s.size() != 8) return false;
    for (char c : s) {
        if (c < '0' || c > '9') return false;
    }
    const int y = std::stoi(std::string(s.substr(0, 4)));
    const unsigned m = static_cast<unsigned>(std::stoi(std::string(s.substr(4, 2))));
    const unsigned d = static_cast<unsigned>(std::stoi(std::string(s.substr(6, 2))));
    if (y < 1900) return false;
    const std::chrono::year_month_day ymd{std::chrono::year{y}, std::chrono::month{m}, std::chrono::day{d}};
    return ymd.ok();
}

std::int64_t EpochDayFromYyyymmdd(std::string_view s) {
    if (!IsValidYyyymmdd(s)) throw std::invalid_argument("not a valid YYYYMMDD date: '" + std::string(s) + "'");
    const int y = std::stoi(std::string(s.substr(0, 4)));
    const unsigned m = static_cast<unsigned>(std::stoi(std::string(s.substr(4, 2))));
    const unsigned d = static_cast<unsigned>(std::stoi(std::string(s.substr(6, 2))));
    const std::chrono::sys_days days{std::chrono::year_month_day{std::chrono::year{y}, std::chrono::month{m},
                                                                 std::chrono::day{d}}};
    return days.time_since_epoch().count();
}

std::int64_t EpochDayFromUtcMs(std::int64_t epoch_ms) {
    const auto days = std::chrono::floor<std::chrono::days>(std::chrono::milliseconds{epoch_ms});
    return days.count();
}

std::string YyyymmddFromEpochDay(std::int64_t epoch_day) {
    const std::chrono::year_month_day ymd{std::chrono::sys_days{std::chrono::days{epoch_day}}};
    char buf[16];
    std::snprintf(buf, sizeof buf, "%04d%02u%02u", static_cast<int>(ymd.year()), static_cast<unsigned>(ymd.month()),
                  static_cast<unsigned>(ymd.day()));
    return buf;
}

std::wstring Utf8ToWide(std::string_view s) {
    if (s.empty()) return {};
    const int n = MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), nullptr, 0);
    if (n <= 0) throw std::runtime_error("invalid UTF-8 text");
    std::wstring out(static_cast<std::size_t>(n), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), out.data(), n);
    return out;
}

std::string WideToUtf8(std::wstring_view s) {
    if (s.empty()) return {};
    const int n = WideCharToMultiByte(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), nullptr, 0,
                                      nullptr, nullptr);
    if (n <= 0) throw std::runtime_error("invalid UTF-16 text");
    std::string out(static_cast<std::size_t>(n), '\0');
    WideCharToMultiByte(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), out.data(), n, nullptr, nullptr);
    return out;
}

std::string NewGuidString() {
    GUID g;
    if (FAILED(CoCreateGuid(&g))) throw std::runtime_error("CoCreateGuid failed");
    msg::MsmqCorrelationId raw{};
    static_assert(sizeof(GUID) == 16);
    std::memcpy(raw.data(), &g, sizeof(g));
    return msg::CorrelationIdFromMsmq(raw);
}

std::string HexBytes(std::span<const std::uint8_t> bytes, std::size_t max_bytes) {
    static const char kHex[] = "0123456789abcdef";
    const std::size_t n = bytes.size() < max_bytes ? bytes.size() : max_bytes;
    std::string out;
    out.reserve(n * 3 + 8);
    for (std::size_t i = 0; i < n; ++i) {
        if (i) out.push_back(' ');
        out.push_back(kHex[bytes[i] >> 4]);
        out.push_back(kHex[bytes[i] & 0x0F]);
    }
    if (n < bytes.size()) out += " ...";
    return out;
}

std::string Win32ErrorText(unsigned long code) {
    wchar_t* buf = nullptr;
    const DWORD len = FormatMessageW(
        FORMAT_MESSAGE_ALLOCATE_BUFFER | FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS,
        nullptr, code, 0, reinterpret_cast<wchar_t*>(&buf), 0, nullptr);
    std::string text = len ? Trim(WideToUtf8(std::wstring_view(buf, len))) : std::string("Unknown error");
    if (buf) LocalFree(buf);
    char hex[16];
    std::snprintf(hex, sizeof(hex), "0x%08lX", code);
    return text + " (" + hex + ")";
}

}  // namespace hc
