// Unit tests for util.h
#include <gtest/gtest.h>

#include <set>

#include "util.h"

using namespace hc;

TEST(Util, TrimUpperLower) {
    EXPECT_EQ(Trim("  a b \t\r\n"), "a b");
    EXPECT_EQ(Trim(""), "");
    EXPECT_EQ(Trim("   "), "");
    EXPECT_EQ(ToUpperAscii("clm-000123 payer-a"), "CLM-000123 PAYER-A");
    EXPECT_EQ(ToLowerAscii("ABC-1"), "abc-1");
}

TEST(Util, ValidDates) {
    EXPECT_TRUE(IsValidYyyymmdd("20261105"));
    EXPECT_TRUE(IsValidYyyymmdd("20240229"));  // leap year
    EXPECT_TRUE(IsValidYyyymmdd("20001231"));
}

TEST(Util, EpochDays) {
    EXPECT_EQ(EpochDayFromYyyymmdd("19700101"), 0);
    EXPECT_EQ(EpochDayFromYyyymmdd("19700102"), 1);
    EXPECT_EQ(EpochDayFromYyyymmdd("19691231"), -1);
    EXPECT_EQ(EpochDayFromYyyymmdd("20261105"), 20762);
    EXPECT_EQ(EpochDayFromYyyymmdd("20250301") - EpochDayFromYyyymmdd("20250228"), 1);
    EXPECT_EQ(EpochDayFromYyyymmdd("20240301") - EpochDayFromYyyymmdd("20240228"), 2);  // leap day between
    EXPECT_THROW(EpochDayFromYyyymmdd("20250229"), std::invalid_argument);
    EXPECT_THROW(EpochDayFromYyyymmdd("2026-1-5"), std::invalid_argument);
}

TEST(Util, EpochDayFromUtcMsUsesTheUtcCalendarDay) {
    EXPECT_EQ(EpochDayFromUtcMs(0), 0);
    EXPECT_EQ(EpochDayFromUtcMs(86'400'000 - 1), 0);  // 23:59:59.999 UTC
    EXPECT_EQ(EpochDayFromUtcMs(86'400'000), 1);
    EXPECT_EQ(EpochDayFromUtcMs(-1), -1);
    EXPECT_EQ(EpochDayFromUtcMs(1'762'300'000'000), EpochDayFromYyyymmdd("20251104"));
}

TEST(Util, YyyymmddRoundTrip) {
    EXPECT_EQ(YyyymmddFromEpochDay(0), "19700101");
    for (const char* d : {"20240229", "20261105", "20271231", "19991231", "21000301"}) {
        EXPECT_EQ(YyyymmddFromEpochDay(EpochDayFromYyyymmdd(d)), d);
    }
}

TEST(Util, InvalidDates) {
    EXPECT_FALSE(IsValidYyyymmdd("20250229"));  // not a leap year
    EXPECT_FALSE(IsValidYyyymmdd("19000229"));
    EXPECT_FALSE(IsValidYyyymmdd("20261301"));
    EXPECT_FALSE(IsValidYyyymmdd("20261100"));
    EXPECT_FALSE(IsValidYyyymmdd("20261131"));
    EXPECT_FALSE(IsValidYyyymmdd("2026115"));
    EXPECT_FALSE(IsValidYyyymmdd("2026-1-5"));
    EXPECT_FALSE(IsValidYyyymmdd("abcdefgh"));
    EXPECT_FALSE(IsValidYyyymmdd(""));
    EXPECT_FALSE(IsValidYyyymmdd("18991231"));
}

TEST(Util, FormatUtc) {
    EXPECT_EQ(FormatUtcMs(0), "1970-01-01T00:00:00.000Z");
    EXPECT_EQ(FormatUtcMs(1'794'447'886'648), "2026-11-12T01:44:46.648Z");
}

TEST(Util, NowIsRecentEpochMs) {
    const auto now = NowUtcMs();
    EXPECT_GT(now, 1'750'000'000'000);  // after mid-2025
    EXPECT_LT(now, 4'102'444'800'000);  // before 2100
}

TEST(Util, WideRoundTrip) {
    const std::string s = "claims \xC3\xA9 \xE2\x9C\x93";
    EXPECT_EQ(WideToUtf8(Utf8ToWide(s)), s);
    EXPECT_EQ(Utf8ToWide(""), L"");
}

TEST(Util, GuidsAreUniqueAndWellFormed) {
    std::set<std::string> seen;
    for (int i = 0; i < 100; ++i) {
        const auto g = NewGuidString();
        ASSERT_EQ(g.size(), 36u);
        EXPECT_EQ(g[8], '-');
        EXPECT_EQ(g[14], '4');  // version-4 random GUID
        EXPECT_EQ(g, ToLowerAscii(g));
        seen.insert(g);
    }
    EXPECT_EQ(seen.size(), 100u);
}

TEST(Util, HexBytes) {
    const std::uint8_t b[] = {0x49, 0x4D, 0x00, 0xff};
    EXPECT_EQ(HexBytes(b), "49 4d 00 ff");
    EXPECT_EQ(HexBytes(b, 2), "49 4d ...");
    EXPECT_EQ(HexBytes({}), "");
}

TEST(Util, Win32ErrorText) {
    const auto t = Win32ErrorText(5);
    EXPECT_NE(t.find("0x00000005"), std::string::npos);
    EXPECT_GT(t.size(), 12u);
}
