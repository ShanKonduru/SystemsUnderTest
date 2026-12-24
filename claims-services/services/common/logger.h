// Logging - DESIGN.md section 6: rolling file log plus Windows Event Log.
#pragma once

#include <cstdint>
#include <functional>
#include <mutex>
#include <stdexcept>
#include <string>
#include <string_view>

namespace hc {

enum class LogLevel { Debug = 0, Info = 1, Warn = 2, Error = 3 };

// "DEBUG" / "INFO" / "WARN" / "WARNING" / "ERROR" (case-insensitive).
// Throws std::invalid_argument for anything else.
LogLevel ParseLogLevel(std::string_view text);
const char* ToString(LogLevel level) noexcept;

struct LoggerOptions {
    std::string service;              // "Intake" -> file "intake.log", source "HarborClaims.Intake"
    std::string log_dir;              // empty = no file log
    LogLevel level = LogLevel::Info;
    std::uint64_t max_file_bytes = 10ull * 1024 * 1024;
    int max_files = 5;                // intake.log plus intake.log.1 .. intake.log.4
    bool console = false;             // also write to stderr (--console mode)
    bool event_log = true;            // Warn/Error and Notice() go to the Event Log
    std::string event_source;         // empty = "HarborClaims.<service>"; instances share their base source
    std::function<std::int64_t()> clock;  // defaults to NowUtcMs; injectable for tests
};

class Logger {
public:
    explicit Logger(LoggerOptions options);
    ~Logger();
    Logger(const Logger&) = delete;
    Logger& operator=(const Logger&) = delete;

    void Log(LogLevel level, std::string_view message);
    void Debug(std::string_view m) { Log(LogLevel::Debug, m); }
    void Info(std::string_view m) { Log(LogLevel::Info, m); }
    void Warn(std::string_view m) { Log(LogLevel::Warn, m); }
    void Error(std::string_view m) { Log(LogLevel::Error, m); }

    // Info-level message that also goes to the Event Log (service start/stop).
    void Notice(std::string_view message);

    std::string FilePath() const { return file_path_; }
    std::string EventSource() const {
        return options_.event_source.empty() ? "HarborClaims." + options_.service : options_.event_source;
    }

private:
    void WriteLine(const std::string& line);
    void RollIfNeeded(std::size_t incoming);
    void WriteEvent(LogLevel level, std::string_view message);

    LoggerOptions options_;
    std::string file_path_;
    std::mutex mutex_;
    void* file_ = nullptr;          // HANDLE
    std::uint64_t file_size_ = 0;
    void* event_source_ = nullptr;  // HANDLE from RegisterEventSourceW
};

}  // namespace hc
