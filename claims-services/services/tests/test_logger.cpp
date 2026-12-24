// Unit tests for logger.h
#include <gtest/gtest.h>

#include <windows.h>

#include <filesystem>
#include <fstream>

#include "logger.h"
#include "test_support.h"

using namespace hc;
namespace fs = std::filesystem;

namespace {

LoggerOptions FileOnly(const hctest::TempDir& dir) {
    LoggerOptions o;
    o.service = "Intake";
    o.log_dir = dir.str();
    o.event_log = false;  // unit tests must not write to the real Event Log
    o.clock = [] { return std::int64_t{1'794'447'886'648}; };
    return o;
}

}  // namespace

TEST(LogLevel, Parse) {
    EXPECT_EQ(ParseLogLevel("debug"), LogLevel::Debug);
    EXPECT_EQ(ParseLogLevel(" INFO "), LogLevel::Info);
    EXPECT_EQ(ParseLogLevel("Warning"), LogLevel::Warn);
    EXPECT_EQ(ParseLogLevel("WARN"), LogLevel::Warn);
    EXPECT_EQ(ParseLogLevel("error"), LogLevel::Error);
    EXPECT_THROW(ParseLogLevel("trace"), std::invalid_argument);
    EXPECT_STREQ(ToString(LogLevel::Warn), "WARN");
}

TEST(Logger, WritesFormattedLineToServiceFile) {
    hctest::TempDir dir;
    {
        Logger log(FileOnly(dir));
        EXPECT_EQ(log.FilePath(), dir.file("intake.log"));
        EXPECT_EQ(log.EventSource(), "HarborClaims.Intake");
        log.Info("claim CLM-000123 received");
    }
    const auto text = hctest::ReadTextFile(dir.file("intake.log"));
    EXPECT_EQ(text.rfind("2026-11-12T01:44:46.648Z INFO  [Intake] pid=", 0), 0u) << text;
    EXPECT_NE(text.find("claim CLM-000123 received\r\n"), std::string::npos);
}

TEST(Logger, FiltersBelowLevel) {
    hctest::TempDir dir;
    auto o = FileOnly(dir);
    o.level = LogLevel::Warn;
    {
        Logger log(o);
        log.Debug("debug-line");
        log.Info("info-line");
        log.Warn("warn-line");
        log.Error("error-line");
    }
    const auto text = hctest::ReadTextFile(dir.file("intake.log"));
    EXPECT_EQ(text.find("debug-line"), std::string::npos);
    EXPECT_EQ(text.find("info-line"), std::string::npos);
    EXPECT_NE(text.find("WARN  [Intake]"), std::string::npos);
    EXPECT_NE(text.find("ERROR [Intake]"), std::string::npos);
}

TEST(Logger, AppendsAcrossRestarts) {
    hctest::TempDir dir;
    { Logger(FileOnly(dir)).Info("first"); }
    { Logger(FileOnly(dir)).Info("second"); }
    const auto text = hctest::ReadTextFile(dir.file("intake.log"));
    EXPECT_LT(text.find("first"), text.find("second"));
}

TEST(Logger, CreatesMissingFolder) {
    hctest::TempDir dir;
    auto o = FileOnly(dir);
    o.log_dir = dir.file("logs");
    { Logger(o).Info("x"); }
    EXPECT_TRUE(fs::exists(dir.file("logs\\intake.log")));
}

TEST(Logger, RollsAndKeepsMaxFiles) {
    hctest::TempDir dir;
    auto o = FileOnly(dir);
    o.max_file_bytes = 200;
    o.max_files = 3;
    {
        Logger log(o);
        for (int i = 0; i < 20; ++i) log.Info("message number " + std::to_string(i));
    }
    EXPECT_TRUE(fs::exists(dir.file("intake.log")));
    EXPECT_TRUE(fs::exists(dir.file("intake.log.1")));
    EXPECT_TRUE(fs::exists(dir.file("intake.log.2")));
    EXPECT_FALSE(fs::exists(dir.file("intake.log.3")));
    for (const char* f : {"intake.log", "intake.log.1", "intake.log.2"}) {
        EXPECT_LE(fs::file_size(dir.file(f)), 200u) << f;
    }
    // Newest message is in the current file, older ones in .1
    EXPECT_NE(hctest::ReadTextFile(dir.file("intake.log")).find("message number 19"), std::string::npos);
    EXPECT_EQ(hctest::ReadTextFile(dir.file("intake.log.1")).find("message number 19"), std::string::npos);
}

TEST(Logger, NoFileWhenLogDirEmpty) {
    LoggerOptions o;
    o.service = "Intake";
    o.event_log = false;
    Logger log(o);
    EXPECT_EQ(log.FilePath(), "");
    log.Info("goes nowhere");  // must not crash
}

TEST(Logger, ServiceNameRequired) {
    LoggerOptions o;
    o.event_log = false;
    EXPECT_THROW(Logger{o}, std::invalid_argument);
}

TEST(Logger, InstanceHasItsOwnFileButTheSharedEventSource) {
    hctest::TempDir dir;
    auto o = FileOnly(dir);
    o.service = "Validator-2";
    o.event_source = "HarborClaims.Validator";
    Logger log(o);
    EXPECT_EQ(log.FilePath(), dir.file("validator-2.log"));
    EXPECT_EQ(log.EventSource(), "HarborClaims.Validator");
    log.Info("hello");
    EXPECT_NE(hctest::ReadTextFile(dir.file("validator-2.log")).find("[Validator-2]"), std::string::npos);
}

// A service whose log file cannot be opened fails at start-up with a clear reason (it exits
// with code 1 before touching a queue) instead of running without a log.
TEST(Logger, LogFolderThatIsAFileFailsClearly) {
    hctest::TempDir dir;
    {
        std::ofstream(dir.file("not-a-folder")) << "x";
    }
    auto o = FileOnly(dir);
    o.log_dir = dir.file("not-a-folder");
    try {
        Logger log(o);
        FAIL() << "expected an error";
    } catch (const std::runtime_error& e) {
        EXPECT_NE(std::string(e.what()).find("cannot open log file"), std::string::npos) << e.what();
    }
}

TEST(Logger, ReadOnlyLogFileFailsClearly) {
    hctest::TempDir dir;
    const auto path = dir.file("intake.log");
    {
        std::ofstream(path) << "old\r\n";
    }
    ASSERT_TRUE(SetFileAttributesA(path.c_str(), FILE_ATTRIBUTE_READONLY));
    try {
        Logger log(FileOnly(dir));
        FAIL() << "expected an error";
    } catch (const std::runtime_error& e) {
        EXPECT_NE(std::string(e.what()).find("cannot open log file"), std::string::npos) << e.what();
    }
    SetFileAttributesA(path.c_str(), FILE_ATTRIBUTE_NORMAL);  // so TempDir can delete it
}
