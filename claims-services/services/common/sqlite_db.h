// Thin RAII wrapper over the SQLite C API (DESIGN.md section 5).
#pragma once

#include <cstdint>
#include <optional>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

struct sqlite3;
struct sqlite3_stmt;

namespace hc {

class SqliteError : public std::runtime_error {
public:
    SqliteError(int code, const std::string& message);
    int code() const noexcept { return code_; }          // primary result code
    int extended_code() const noexcept { return extended_; }
    bool IsBusy() const noexcept;                         // SQLITE_BUSY / SQLITE_LOCKED: retry later
    bool IsConstraint() const noexcept;                   // CHECK / UNIQUE / FK / NOT NULL
    void set_extended(int e) noexcept { extended_ = e; }

private:
    int code_;
    int extended_;
};

class Statement {
public:
    Statement(sqlite3* db, std::string_view sql);
    ~Statement();
    Statement(Statement&& other) noexcept;
    Statement& operator=(Statement&&) = delete;
    Statement(const Statement&) = delete;
    Statement& operator=(const Statement&) = delete;

    // Parameters are 1-based, as in SQLite.
    Statement& Bind(int index, std::int64_t value);
    Statement& Bind(int index, int value) { return Bind(index, static_cast<std::int64_t>(value)); }
    Statement& Bind(int index, std::string_view value);
    Statement& Bind(int index, const char* value) { return Bind(index, std::string_view(value)); }
    Statement& Bind(int index, const std::string& value) { return Bind(index, std::string_view(value)); }
    Statement& Bind(int index, std::span<const std::uint8_t> blob);
    Statement& Bind(int index, std::nullptr_t);
    template <class T>
    Statement& Bind(int index, const std::optional<T>& value) {
        return value ? Bind(index, *value) : Bind(index, nullptr);
    }

    // Binds every argument in order, starting at parameter 1.
    template <class... Args>
    Statement& BindAll(const Args&... args) {
        int i = 0;
        (Bind(++i, args), ...);
        return *this;
    }

    // Returns true while a row is available; false when done.
    bool Step();
    // Runs a statement that returns no rows.
    void Exec();
    void Reset();

    bool IsNull(int col) const;
    std::int64_t Int64(int col) const;
    std::string Text(int col) const;
    std::vector<std::uint8_t> Blob(int col) const;
    std::optional<std::int64_t> OptInt64(int col) const;
    std::optional<std::string> OptText(int col) const;

private:
    sqlite3* db_;
    sqlite3_stmt* stmt_;
};

enum class OpenMode { ReadWrite, ReadOnly };

class Database {
public:
    // Opens (or, for ReadWrite, creates) the database and applies the section 5
    // settings: busy_timeout = 5000, foreign_keys = ON, and journal_mode = WAL for files.
    static Database Open(const std::string& path, OpenMode mode = OpenMode::ReadWrite,
                         int busy_timeout_ms = 5000);

    ~Database();
    Database(Database&& other) noexcept;
    Database& operator=(Database&& other) noexcept;
    Database(const Database&) = delete;
    Database& operator=(const Database&) = delete;

    // Runs one or more statements with no results (e.g. a whole .sql file).
    void ExecScript(std::string_view sql);
    Statement Prepare(std::string_view sql);
    int Changes() const;
    std::int64_t LastInsertRowId() const;
    bool InTransaction() const;
    std::string JournalMode();
    sqlite3* handle() const { return db_; }

private:
    explicit Database(sqlite3* db) : db_(db) {}
    sqlite3* db_ = nullptr;
};

// BEGIN IMMEDIATE on construction; ROLLBACK in the destructor unless Commit() ran.
class Transaction {
public:
    explicit Transaction(Database& db);
    ~Transaction();
    Transaction(const Transaction&) = delete;
    Transaction& operator=(const Transaction&) = delete;

    void Commit();
    void Rollback();

private:
    Database& db_;
    bool active_ = true;
};

}  // namespace hc
