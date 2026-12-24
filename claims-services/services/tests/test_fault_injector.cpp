// Unit tests for the fault-injection test hooks (DESIGN.md section 11 [test_hooks]):
// OccurrenceRange parsing, FaultInjector counting, and the config keys.
#include <gtest/gtest.h>

#include <vector>

#include "config.h"
#include "message_loop.h"
#include "test_support.h"

using namespace hc;

TEST(OccurrenceRange, Parse) {
    EXPECT_TRUE(ParseOccurrenceRange("").empty());
    EXPECT_TRUE(ParseOccurrenceRange("  ").empty());
    EXPECT_EQ(ParseOccurrenceRange("3"), (OccurrenceRange{3, 3}));
    EXPECT_EQ(ParseOccurrenceRange(" 1 - 3 "), (OccurrenceRange{1, 3}));
    for (const char* bad : {"0", "-1", "3-1", "a", "1-", "-", "1-2-3", "1.5", "1234567890"}) {
        EXPECT_THROW(ParseOccurrenceRange(bad), std::invalid_argument) << "'" << bad << "'";
    }
}

TEST(OccurrenceRange, Contains) {
    const OccurrenceRange r{2, 4};
    EXPECT_FALSE(r.Contains(1));
    EXPECT_TRUE(r.Contains(2));
    EXPECT_TRUE(r.Contains(4));
    EXPECT_FALSE(r.Contains(5));
    EXPECT_FALSE(OccurrenceRange{}.Contains(1));
    EXPECT_EQ(r.ToString(), "2-4");
    EXPECT_EQ((OccurrenceRange{7, 7}).ToString(), "7");
    EXPECT_EQ(OccurrenceRange{}.ToString(), "never");
}

TEST(FaultHooksConfig, ReadAndOnlyActiveWhenEnabled) {
    const auto off = Config::Parse("[test_hooks]\nfail_sends = 1-3\nfail_commits = 2\ndelay_before_commit_ms = 250\n");
    EXPECT_EQ(off.fail_sends_setting, (OccurrenceRange{1, 3}));
    EXPECT_TRUE(off.FailSends().empty()) << "ignored unless enabled = true";
    EXPECT_TRUE(off.FailCommits().empty());
    EXPECT_EQ(off.DelayBeforeCommitMs(), 0);

    const auto on = Config::Parse(
        "[test_hooks]\nenabled = true\nfail_sends = 1-3\nfail_commits = 2\ndelay_before_commit_ms = 250\n");
    EXPECT_EQ(on.FailSends(), (OccurrenceRange{1, 3}));
    EXPECT_EQ(on.FailCommits(), (OccurrenceRange{2, 2}));
    EXPECT_EQ(on.DelayBeforeCommitMs(), 250);
    EXPECT_TRUE(Config::Parse("").FailSends().empty()) << "off by default";
}

TEST(FaultHooksConfig, BadValuesNameTheKey) {
    try {
        (void)Config::Parse("[test_hooks]\nfail_commits = 3-1\n");
        FAIL() << "expected ConfigError";
    } catch (const ConfigError& e) {
        EXPECT_NE(std::string(e.what()).find("fail_commits"), std::string::npos) << e.what();
    }
    EXPECT_THROW((void)Config::Parse("[test_hooks]\ndelay_before_commit_ms = -5\n"), ConfigError);
}

namespace {

ReceivedMessage Message() {
    ReceivedMessage m;
    m.body = {1, 2, 3};
    m.label = "x";
    return m;
}

}  // namespace

TEST(FaultInjector, FailsExactlyTheConfiguredSends) {
    auto log = hctest::QuietLogger("Faults");
    FaultInjector f({2, 3}, {}, 0, *log);
    EXPECT_TRUE(f.active());
    EXPECT_NO_THROW(f.BeforeSend(Route::Validate));
    EXPECT_THROW(f.BeforeSend(Route::Validate), FaultInjected);
    EXPECT_THROW(f.BeforeSend(Route::Error), FaultInjected);
    EXPECT_NO_THROW(f.BeforeSend(Route::Error));
    EXPECT_EQ(f.sends(), 4);
}

TEST(FaultInjector, FailsExactlyTheConfiguredCommitsAfterTheDelay) {
    auto log = hctest::QuietLogger("Faults");
    std::vector<std::uint32_t> slept;
    FaultInjector f({}, {1, 1}, 40, *log, [&slept](std::uint32_t ms) { slept.push_back(ms); });
    const auto m = Message();
    EXPECT_THROW(f.BeforeCommit(m), FaultInjected);
    EXPECT_NO_THROW(f.BeforeCommit(m));
    EXPECT_EQ(slept, (std::vector<std::uint32_t>{40, 40})) << "every commit waits, failing or not";
    EXPECT_EQ(f.commits(), 2);
}

TEST(FaultInjector, InactiveByDefault) {
    auto log = hctest::QuietLogger("Faults");
    FaultInjector f({}, {}, 0, *log, [](std::uint32_t) { FAIL() << "no delay configured"; });
    EXPECT_FALSE(f.active());
    f.BeforeSend(Route::Result);
    f.BeforeCommit(Message());
    EXPECT_EQ(f.Describe(), "fail_sends never, fail_commits never, delay_before_commit_ms 0");
}
