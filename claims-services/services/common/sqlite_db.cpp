#include "sqlite_db.h"

#include <sqlite3.h>

#include "util.h"

namespace hc {

namespace {

[[noreturn]] void Throw(sqlite3* db, int rc, std::string_view context) {
    std::string msg(context);
    msg += ": ";
    msg += db ? sqlite3_errmsg(db) : sqlite3_errstr(rc);
    SqliteError err(rc & 0xFF, msg);
    err.set_extended(db ? sqlite3_extended_errcode(db) : rc);
    throw err;
}

void Check(sqlite3* db, int rc, std::string_view context) {
    if (rc != SQLITE_OK) Throw(db, rc, context);
}

}  // namespace

SqliteError::SqliteError(int code, const std::string& message)
    : std::runtime_error(message), code_(code), extended_(code) {}

bool SqliteError::IsBusy() const noexcept { return code_ == SQLITE_BUSY || code_ == SQLITE_LOCKED; }
bool SqliteError::IsConstraint() const noexcept { return code_ == SQLITE_CONSTRAINT; }

// --- Statement ---------------------------------------------------------------

Statement::Statement(sqlite3* db, std::string_view sql) : db_(db), stmt_(nullptr) {
    const int rc = sqlite3_prepare_v2(db, sql.data(), static_cast<int>(sql.size()), &stmt_, nullptr);
    if (rc != SQLITE_OK) Throw(db, rc, "prepare '" + std::string(sql.substr(0, 80)) + "'");
}

Statement::~Statement() {
    if (stmt_) sqlite3_finalize(stmt_);
}

Statement::Statement(Statement&& other) noexcept : db_(other.db_), stmt_(other.stmt_) {
    other.stmt_ = nullptr;
}

Statement& Statement::Bind(int index, std::int64_t value) {
    Check(db_, sqlite3_bind_int64(stmt_, index, value), "bind int64");
    return *this;
}

Statement& Statement::Bind(int index, std::string_view value) {
    Check(db_, sqlite3_bind_text(stmt_, index, value.data(), static_cast<int>(value.size()), SQLITE_TRANSIENT),
          "bind text");
    return *this;
}

Statement& Statement::Bind(int index, std::span<const std::uint8_t> blob) {
    Check(db_, sqlite3_bind_blob(stmt_, index, blob.data(), static_cast<int>(blob.size()), SQLITE_TRANSIENT),
          "bind blob");
    return *this;
}

Statement& Statement::Bind(int index, std::nullptr_t) {
    Check(db_, sqlite3_bind_null(stmt_, index), "bind null");
    return *this;
}

bool Statement::Step() {
    const int rc = sqlite3_step(stmt_);
    if (rc == SQLITE_ROW) return true;
    if (rc == SQLITE_DONE) return false;
    Throw(db_, rc, std::string("step '") + std::string(std::string_view(sqlite3_sql(stmt_)).substr(0, 80)) + "'");
}

void Statement::Exec() {
    while (Step()) {
    }
}

void Statement::Reset() {
    sqlite3_reset(stmt_);
    sqlite3_clear_bindings(stmt_);
}

bool Statement::IsNull(int col) const { return sqlite3_column_type(stmt_, col) == SQLITE_NULL; }

std::int64_t Statement::Int64(int col) const { return sqlite3_column_int64(stmt_, col); }

std::string Statement::Text(int col) const {
    const auto* p = reinterpret_cast<const char*>(sqlite3_column_text(stmt_, col));
    return p ? std::string(p, static_cast<std::size_t>(sqlite3_column_bytes(stmt_, col))) : std::string();
}

std::vector<std::uint8_t> Statement::Blob(int col) const {
    const auto* p = static_cast<const std::uint8_t*>(sqlite3_column_blob(stmt_, col));
    const int n = sqlite3_column_bytes(stmt_, col);
    return p ? std::vector<std::uint8_t>(p, p + n) : std::vector<std::uint8_t>();
}

std::optional<std::int64_t> Statement::OptInt64(int col) const {
    if (IsNull(col)) return std::nullopt;
    return Int64(col);
}

std::optional<std::string> Statement::OptText(int col) const {
    if (IsNull(col)) return std::nullopt;
    return Text(col);
}

// --- Database ----------------------------------------------------------------

Database Database::Open(const std::string& path, OpenMode mode, int busy_timeout_ms) {
    sqlite3* db = nullptr;
    const int flags = (mode == OpenMode::ReadOnly ? SQLITE_OPEN_READONLY
                                                  : SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE) |
                      SQLITE_OPEN_FULLMUTEX | SQLITE_OPEN_URI;
    const int rc = sqlite3_open_v2(path.c_str(), &db, flags, nullptr);
    if (rc != SQLITE_OK) {
        std::string msg = "open " + path + ": " + (db ? sqlite3_errmsg(db) : sqlite3_errstr(rc));
        if (db) sqlite3_close(db);
        throw SqliteError(rc & 0xFF, msg);
    }
    Database d(db);
    sqlite3_extended_result_codes(db, 1);
    sqlite3_busy_timeout(db, busy_timeout_ms);
    d.ExecScript("PRAGMA foreign_keys = ON;");
    const bool in_memory = path == ":memory:" || path.empty() || path.rfind("file::memory:", 0) == 0;
    if (mode == OpenMode::ReadWrite && !in_memory) {
        d.ExecScript("PRAGMA journal_mode = WAL;");
    }
    return d;
}

Database::~Database() {
    if (db_) sqlite3_close_v2(db_);
}

Database::Database(Database&& other) noexcept : db_(other.db_) { other.db_ = nullptr; }

Database& Database::operator=(Database&& other) noexcept {
    if (this != &other) {
        if (db_) sqlite3_close_v2(db_);
        db_ = other.db_;
        other.db_ = nullptr;
    }
    return *this;
}

void Database::ExecScript(std::string_view sql) {
    char* err = nullptr;
    const std::string s(sql);
    const int rc = sqlite3_exec(db_, s.c_str(), nullptr, nullptr, &err);
    if (rc != SQLITE_OK) {
        std::string msg = std::string("exec: ") + (err ? err : sqlite3_errmsg(db_));
        sqlite3_free(err);
        SqliteError e(rc & 0xFF, msg);
        e.set_extended(sqlite3_extended_errcode(db_));
        throw e;
    }
}

Statement Database::Prepare(std::string_view sql) { return Statement(db_, sql); }

int Database::Changes() const { return sqlite3_changes(db_); }

std::int64_t Database::LastInsertRowId() const { return sqlite3_last_insert_rowid(db_); }

bool Database::InTransaction() const { return sqlite3_get_autocommit(db_) == 0; }

std::string Database::JournalMode() {
    auto st = Prepare("PRAGMA journal_mode");
    return st.Step() ? ToLowerAscii(st.Text(0)) : std::string();
}

// --- Transaction ---------------------------------------------------------------

Transaction::Transaction(Database& db) : db_(db) { db_.ExecScript("BEGIN IMMEDIATE"); }

Transaction::~Transaction() {
    if (active_) {
        try {
            db_.ExecScript("ROLLBACK");
        } catch (...) {
            // Destructors must not throw; SQLite may already have rolled back.
        }
    }
}

void Transaction::Commit() {
    db_.ExecScript("COMMIT");
    active_ = false;
}

void Transaction::Rollback() {
    if (!active_) return;
    active_ = false;
    db_.ExecScript("ROLLBACK");
}

}  // namespace hc
