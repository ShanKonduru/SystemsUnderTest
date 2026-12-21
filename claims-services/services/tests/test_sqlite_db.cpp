// Unit tests for sqlite_db.h
#include <gtest/gtest.h>

#include "sqlite_db.h"
#include "test_support.h"

using namespace hc;

namespace {

Database Scratch() {
    auto db = Database::Open(":memory:");
    db.ExecScript("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT, amount INTEGER, data BLOB, "
                  "CHECK (amount IS NULL OR amount >= 0));");
    return db;
}

}  // namespace

TEST(Sqlite, BindStepAndReadColumns) {
    auto db = Scratch();
    const std::vector<std::uint8_t> blob = {0x49, 0x4D, 0x00, 0xff};
    db.Prepare("INSERT INTO t (id, name, amount, data) VALUES (?, ?, ?, ?)")
        .BindAll(std::int64_t{1}, std::string("alpha"), 15000, std::span<const std::uint8_t>(blob))
        .Exec();
    EXPECT_EQ(db.Changes(), 1);
    EXPECT_EQ(db.LastInsertRowId(), 1);

    auto s = db.Prepare("SELECT id, name, amount, data FROM t");
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Int64(0), 1);
    EXPECT_EQ(s.Text(1), "alpha");
    EXPECT_EQ(s.Int64(2), 15000);
    EXPECT_EQ(s.Blob(3), blob);
    EXPECT_FALSE(s.Step());
}

TEST(Sqlite, NullsAndOptionals) {
    auto db = Scratch();
    db.Prepare("INSERT INTO t (id, name, amount) VALUES (?, ?, ?)")
        .BindAll(std::int64_t{1}, std::optional<std::string>(), std::optional<std::int64_t>())
        .Exec();
    auto s = db.Prepare("SELECT name, amount FROM t");
    ASSERT_TRUE(s.Step());
    EXPECT_TRUE(s.IsNull(0));
    EXPECT_FALSE(s.OptText(0).has_value());
    EXPECT_FALSE(s.OptInt64(1).has_value());
}

TEST(Sqlite, TextWithEmbeddedNulAndUtf8) {
    auto db = Scratch();
    const std::string name("a\0b \xC3\xA9", 6);
    db.Prepare("INSERT INTO t (id, name) VALUES (1, ?)").BindAll(name).Exec();
    auto s = db.Prepare("SELECT name FROM t");
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Text(0), name);
}

TEST(Sqlite, ResetAllowsReuse) {
    auto db = Scratch();
    auto ins = db.Prepare("INSERT INTO t (id) VALUES (?)");
    for (int i = 1; i <= 3; ++i) {
        ins.BindAll(i).Exec();
        ins.Reset();
    }
    auto s = db.Prepare("SELECT COUNT(*) FROM t");
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Int64(0), 3);
}

TEST(Sqlite, ConstraintViolationIsReported) {
    auto db = Scratch();
    db.ExecScript("INSERT INTO t (id) VALUES (1)");
    try {
        db.ExecScript("INSERT INTO t (id) VALUES (1)");
        FAIL() << "expected SqliteError";
    } catch (const SqliteError& e) {
        EXPECT_TRUE(e.IsConstraint());
        EXPECT_FALSE(e.IsBusy());
    }
    try {
        db.Prepare("INSERT INTO t (id, amount) VALUES (2, -1)").Exec();
        FAIL() << "expected SqliteError";
    } catch (const SqliteError& e) {
        EXPECT_TRUE(e.IsConstraint());
    }
}

TEST(Sqlite, BadSqlThrows) {
    auto db = Scratch();
    EXPECT_THROW(db.Prepare("SELEKT 1"), SqliteError);
    EXPECT_THROW(db.ExecScript("DROP TABLE nope"), SqliteError);
}

TEST(Sqlite, ForeignKeysAreOn) {
    auto db = Database::Open(":memory:");
    auto s = db.Prepare("PRAGMA foreign_keys");
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Int64(0), 1);
}

TEST(Sqlite, FileDatabaseUsesWal) {
    hctest::TempDir dir;
    auto db = Database::Open(dir.file("x.db"));
    EXPECT_EQ(db.JournalMode(), "wal");
}

TEST(Sqlite, ReadOnlyCannotWrite) {
    hctest::TempDir dir;
    { Database::Open(dir.file("x.db")).ExecScript("CREATE TABLE t (id INTEGER)"); }
    auto ro = Database::Open(dir.file("x.db"), OpenMode::ReadOnly);
    EXPECT_THROW(ro.ExecScript("INSERT INTO t VALUES (1)"), SqliteError);
}

TEST(Sqlite, OpenMissingReadOnlyThrows) {
    hctest::TempDir dir;
    EXPECT_THROW(Database::Open(dir.file("missing.db"), OpenMode::ReadOnly), SqliteError);
}

TEST(Sqlite, TransactionRollsBackWhenNotCommitted) {
    auto db = Scratch();
    {
        Transaction tx(db);
        EXPECT_TRUE(db.InTransaction());
        db.ExecScript("INSERT INTO t (id) VALUES (1)");
    }
    EXPECT_FALSE(db.InTransaction());
    auto s = db.Prepare("SELECT COUNT(*) FROM t");
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Int64(0), 0);
}

TEST(Sqlite, TransactionRollsBackOnException) {
    auto db = Scratch();
    try {
        Transaction tx(db);
        db.ExecScript("INSERT INTO t (id) VALUES (1)");
        throw std::runtime_error("handler failed");
    } catch (const std::runtime_error&) {
    }
    auto s = db.Prepare("SELECT COUNT(*) FROM t");
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Int64(0), 0);
}

TEST(Sqlite, TransactionCommit) {
    auto db = Scratch();
    {
        Transaction tx(db);
        db.ExecScript("INSERT INTO t (id) VALUES (1)");
        tx.Commit();
    }
    auto s = db.Prepare("SELECT COUNT(*) FROM t");
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Int64(0), 1);
}

TEST(Sqlite, SecondWriterGetsBusyAfterTimeout) {
    // Two connections to one file: the second writer must fail with BUSY (retryable),
    // not hang, while the first holds the write lock.
    hctest::TempDir dir;
    auto a = Database::Open(dir.file("x.db"));
    a.ExecScript("CREATE TABLE t (id INTEGER)");
    auto b = Database::Open(dir.file("x.db"), OpenMode::ReadWrite, 100);
    Transaction hold(a);
    try {
        Transaction tx(b);
        FAIL() << "expected SQLITE_BUSY";
    } catch (const SqliteError& e) {
        EXPECT_TRUE(e.IsBusy()) << e.what();
    }
}

TEST(Sqlite, ReaderSeesCommittedDataDuringWrite) {
    // WAL: the API's read-only connection is not blocked by a service's write.
    hctest::TempDir dir;
    auto w = Database::Open(dir.file("x.db"));
    w.ExecScript("CREATE TABLE t (id INTEGER); INSERT INTO t VALUES (1);");
    auto r = Database::Open(dir.file("x.db"), OpenMode::ReadOnly, 100);
    Transaction tx(w);
    w.ExecScript("INSERT INTO t VALUES (2)");
    auto s = r.Prepare("SELECT COUNT(*) FROM t");
    ASSERT_TRUE(s.Step());
    EXPECT_EQ(s.Int64(0), 1);
}

TEST(Sqlite, MoveTransfersOwnership) {
    auto a = Database::Open(":memory:");
    a.ExecScript("CREATE TABLE t (id INTEGER)");
    Database b = std::move(a);
    EXPECT_NO_THROW(b.ExecScript("INSERT INTO t VALUES (1)"));
}
