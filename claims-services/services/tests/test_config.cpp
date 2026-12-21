// Unit tests for config.h - DESIGN.md section 11.
#include <gtest/gtest.h>

#include <filesystem>
#include <fstream>

#include "config.h"
#include "test_support.h"

using namespace hc;

TEST(IniFile, SectionsKeysAndComments) {
    const auto ini = IniFile::Parse(
        "; comment\n"
        "# another\n"
        "[Common]\n"
        "  DB_Path =  C:\\x\\claims.db  \r\n"
        "\n"
        "[queues]\n"
        "intake=.\\private$\\harbor.claims.intake\n");
    EXPECT_EQ(ini.Get("common", "db_path"), "C:\\x\\claims.db");
    EXPECT_EQ(ini.Get("COMMON", "DB_PATH"), "C:\\x\\claims.db");
    EXPECT_EQ(ini.Get("queues", "intake"), ".\\private$\\harbor.claims.intake");
    EXPECT_FALSE(ini.Get("queues", "missing").has_value());
    EXPECT_FALSE(ini.Get("nosection", "intake").has_value());
}

TEST(IniFile, ValueMayContainEquals) {
    const auto ini = IniFile::Parse("[a]\nk = x=y\n");
    EXPECT_EQ(ini.Get("a", "k"), "x=y");
}

TEST(IniFile, IgnoresUtf8Bom) {
    const auto ini = IniFile::Parse("\xEF\xBB\xBF[common]\nlog_level = DEBUG\n");
    EXPECT_EQ(ini.Get("common", "log_level"), "DEBUG");
}

TEST(IniFile, EmptyText) { EXPECT_FALSE(IniFile::Parse("").Get("a", "b").has_value()); }

TEST(IniFile, MalformedLinesThrow) {
    EXPECT_THROW(IniFile::Parse("[common\n"), ConfigError);
    EXPECT_THROW(IniFile::Parse("[common]\njust text\n"), ConfigError);
    EXPECT_THROW(IniFile::Parse("[common]\n = value\n"), ConfigError);
}

TEST(Config, DefaultsMatchSpec) {
    const Config c = Config::Parse("");
    EXPECT_EQ(c.db_path, "C:\\ProgramData\\HarborClaims\\claims.db");
    EXPECT_EQ(c.log_dir, "C:\\ProgramData\\HarborClaims\\logs");
    EXPECT_EQ(c.heartbeat_sec, 5);
    EXPECT_EQ(c.max_attempts, 3);
    EXPECT_EQ(c.queue_intake, ".\\private$\\harbor.claims.intake");
    EXPECT_EQ(c.queue_error, ".\\private$\\harbor.claims.error");
    EXPECT_EQ(c.timely_filing_days, 365);
    EXPECT_EQ(c.max_billed_cents, 100000000);
    EXPECT_FALSE(c.CrashAfterDbCommit());
}

TEST(Config, TemplateFileFromRepoLoads) {
    // config/config.ini - the file Setup-Db.ps1 copies to ProgramData.
    const std::filesystem::path tmpl = std::filesystem::path(HC_SCHEMA_SQL).parent_path().parent_path() / "config" / "config.ini";
    const Config c = Config::Load(tmpl.string());
    const Config defaults;
    EXPECT_EQ(c.db_path, defaults.db_path);
    EXPECT_EQ(c.queue_adjudicate, defaults.queue_adjudicate);
    EXPECT_EQ(c.max_billed_cents, defaults.max_billed_cents);
    EXPECT_FALSE(c.test_hooks_enabled);
}

TEST(Config, OverridesAreRead) {
    const Config c = Config::Parse(
        "[common]\nheartbeat_sec = 2\nmax_attempts=5\nlog_level=debug\n"
        "[queues]\nresult = .\\private$\\test.result\n"
        "[validator]\ntimely_filing_days = 90\nmax_billed_cents = 5000000000\n");
    EXPECT_EQ(c.heartbeat_sec, 2);
    EXPECT_EQ(c.max_attempts, 5);
    EXPECT_EQ(c.log_level, "debug");
    EXPECT_EQ(c.queue_result, ".\\private$\\test.result");
    EXPECT_EQ(c.timely_filing_days, 90);
    EXPECT_EQ(c.max_billed_cents, 5'000'000'000);
}

TEST(Config, TestHooksNeedEnabledFlag) {
    EXPECT_FALSE(Config::Parse("[test_hooks]\ncrash_after_db_commit = true\n").CrashAfterDbCommit());
    EXPECT_TRUE(Config::Parse("[test_hooks]\nenabled = true\ncrash_after_db_commit = true\n").CrashAfterDbCommit());
    EXPECT_FALSE(Config::Parse("[test_hooks]\nenabled = yes\ncrash_after_db_commit = off\n").CrashAfterDbCommit());
}

TEST(Config, InvalidValuesThrowWithKeyName) {
    try {
        Config::Parse("[common]\nheartbeat_sec = abc\n");
        FAIL() << "expected ConfigError";
    } catch (const ConfigError& e) {
        EXPECT_NE(std::string(e.what()).find("heartbeat_sec"), std::string::npos);
    }
    EXPECT_THROW(Config::Parse("[common]\nheartbeat_sec = 0\n"), ConfigError);
    EXPECT_THROW(Config::Parse("[common]\nmax_attempts = -1\n"), ConfigError);
    EXPECT_THROW(Config::Parse("[common]\nmax_attempts = 3x\n"), ConfigError);
    EXPECT_THROW(Config::Parse("[common]\nlog_level = LOUD\n"), ConfigError);
    EXPECT_THROW(Config::Parse("[common]\ndb_path =\n"), ConfigError);
    EXPECT_THROW(Config::Parse("[test_hooks]\nenabled = maybe\n"), ConfigError);
}

TEST(Config, LoadMissingFileThrows) {
    EXPECT_THROW(Config::Load("C:\\definitely\\not\\here\\config.ini"), ConfigError);
}

TEST(Config, LoadReportsPathOnError) {
    hctest::TempDir dir;
    const auto path = dir.file("config.ini");
    std::ofstream(path) << "[common]\nheartbeat_sec = x\n";
    try {
        Config::Load(path);
        FAIL() << "expected ConfigError";
    } catch (const ConfigError& e) {
        EXPECT_NE(std::string(e.what()).find(path), std::string::npos);
    }
}

// --- [file_ingest] (section 6.4, step 13) ---------------------------------------------------

TEST(Config, FileIngestDefaultsMatchSpec) {
    const Config c = Config::Parse("");
    EXPECT_EQ(c.ingest_inbox_dir, "C:\\ProgramData\\HarborClaims\\edi\\inbox");
    EXPECT_EQ(c.ingest_processing_dir, "C:\\ProgramData\\HarborClaims\\edi\\processing");
    EXPECT_EQ(c.ingest_archive_dir, "C:\\ProgramData\\HarborClaims\\edi\\archive");
    EXPECT_EQ(c.ingest_rejected_dir, "C:\\ProgramData\\HarborClaims\\edi\\rejected");
    EXPECT_EQ(c.ingest_poll_sec, 2);
    EXPECT_EQ(c.ingest_file_patterns, "*.837;*.x12;*.edi");
    EXPECT_EQ(c.ingest_max_file_bytes, 10485760);
    EXPECT_EQ(c.ingest_max_claims_per_file, 5000);
    EXPECT_FALSE(c.CrashAfterQueueCommit());
}

TEST(Config, TemplateFileHasTheFileIngestDefaults) {
    const std::filesystem::path tmpl = std::filesystem::path(HC_SCHEMA_SQL).parent_path().parent_path() / "config" / "config.ini";
    const Config c = Config::Load(tmpl.string());
    const Config d;
    EXPECT_EQ(c.ingest_inbox_dir, d.ingest_inbox_dir);
    EXPECT_EQ(c.ingest_processing_dir, d.ingest_processing_dir);
    EXPECT_EQ(c.ingest_archive_dir, d.ingest_archive_dir);
    EXPECT_EQ(c.ingest_rejected_dir, d.ingest_rejected_dir);
    EXPECT_EQ(c.ingest_poll_sec, d.ingest_poll_sec);
    EXPECT_EQ(c.ingest_file_patterns, d.ingest_file_patterns);
    EXPECT_EQ(c.ingest_max_file_bytes, d.ingest_max_file_bytes);
    EXPECT_EQ(c.ingest_max_claims_per_file, d.ingest_max_claims_per_file);
    EXPECT_FALSE(c.crash_after_queue_commit_setting);
}

TEST(Config, FileIngestOverridesAndBadValues) {
    const Config c = Config::Parse(
        "[file_ingest]\ninbox_dir = D:\\drop\\in\npoll_sec = 7\nfile_patterns = *.txt\n"
        "max_file_bytes = 99\nmax_claims_per_file = 3\n");
    EXPECT_EQ(c.ingest_inbox_dir, "D:\\drop\\in");
    EXPECT_EQ(c.ingest_poll_sec, 7);
    EXPECT_EQ(c.ingest_file_patterns, "*.txt");
    EXPECT_EQ(c.ingest_max_file_bytes, 99);
    EXPECT_EQ(c.ingest_max_claims_per_file, 3);
    EXPECT_THROW(Config::Parse("[file_ingest]\npoll_sec = 0\n"), ConfigError);
    EXPECT_THROW(Config::Parse("[file_ingest]\nmax_claims_per_file = none\n"), ConfigError);
    EXPECT_THROW(Config::Parse("[file_ingest]\ninbox_dir =\n"), ConfigError);
}

TEST(Config, CrashAfterQueueCommitNeedsEnabledFlag) {
    EXPECT_FALSE(Config::Parse("[test_hooks]\ncrash_after_queue_commit = true\n").CrashAfterQueueCommit());
    const Config on = Config::Parse("[test_hooks]\nenabled = true\ncrash_after_queue_commit = true\n");
    EXPECT_TRUE(on.CrashAfterQueueCommit());
    EXPECT_FALSE(on.CrashAfterDbCommit()) << "the two hooks are independent";
}
