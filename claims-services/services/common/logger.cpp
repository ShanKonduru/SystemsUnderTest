#include "logger.h"

#include <windows.h>

#include <cstdio>
#include <iostream>

#include "util.h"

namespace hc {

LogLevel ParseLogLevel(std::string_view text) {
    const std::string s = ToUpperAscii(Trim(text));
    if (s == "DEBUG") return LogLevel::Debug;
    if (s == "INFO") return LogLevel::Info;
    if (s == "WARN" || s == "WARNING") return LogLevel::Warn;
    if (s == "ERROR") return LogLevel::Error;
    throw std::invalid_argument("unknown log level '" + std::string(text) + "'");
}

const char* ToString(LogLevel level) noexcept {
    switch (level) {
        case LogLevel::Debug: return "DEBUG";
        case LogLevel::Info: return "INFO";
        case LogLevel::Warn: return "WARN";
        case LogLevel::Error: return "ERROR";
    }
    return "?";
}

namespace {

HANDLE OpenForAppend(const std::wstring& path, std::uint64_t& size_out) {
    HANDLE h = CreateFileW(path.c_str(), FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           nullptr, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (h == INVALID_HANDLE_VALUE) {
        throw std::runtime_error("cannot open log file " + WideToUtf8(path) + ": " + Win32ErrorText(GetLastError()));
    }
    LARGE_INTEGER sz{};
    GetFileSizeEx(h, &sz);
    size_out = static_cast<std::uint64_t>(sz.QuadPart);
    return h;
}

}  // namespace

Logger::Logger(LoggerOptions options) : options_(std::move(options)) {
    if (!options_.clock) options_.clock = [] { return NowUtcMs(); };
    if (options_.service.empty()) throw std::invalid_argument("LoggerOptions.service is required");
    if (options_.max_files < 1) options_.max_files = 1;

    if (!options_.log_dir.empty()) {
        const std::wstring dir = Utf8ToWide(options_.log_dir);
        if (!CreateDirectoryW(dir.c_str(), nullptr) && GetLastError() != ERROR_ALREADY_EXISTS) {
            throw std::runtime_error("cannot create log folder " + options_.log_dir + ": " +
                                     Win32ErrorText(GetLastError()));
        }
        file_path_ = options_.log_dir + "\\" + ToLowerAscii(options_.service) + ".log";
        file_ = OpenForAppend(Utf8ToWide(file_path_), file_size_);
    }
    if (options_.event_log) {
        event_source_ = RegisterEventSourceW(nullptr, Utf8ToWide(EventSource()).c_str());
    }
}

Logger::~Logger() {
    if (file_) CloseHandle(static_cast<HANDLE>(file_));
    if (event_source_) DeregisterEventSource(static_cast<HANDLE>(event_source_));
}

void Logger::Log(LogLevel level, std::string_view message) {
    if (level < options_.level) return;
    std::string line = FormatUtcMs(options_.clock());
    line += ' ';
    char lvl[8];
    std::snprintf(lvl, sizeof(lvl), "%-5s", ToString(level));
    line += lvl;
    line += " [" + options_.service + "] pid=" + std::to_string(GetCurrentProcessId()) + " ";
    line += message;
    line += "\r\n";

    {
        std::lock_guard lock(mutex_);
        WriteLine(line);
        if (options_.console) {
            std::cerr << line.substr(0, line.size() - 2) << '\n';
        }
    }
    if (level >= LogLevel::Warn) WriteEvent(level, message);
}

void Logger::Notice(std::string_view message) {
    Log(LogLevel::Info, message);
    WriteEvent(LogLevel::Info, message);
}

void Logger::WriteLine(const std::string& line) {
    if (!file_) return;
    RollIfNeeded(line.size());
    DWORD written = 0;
    if (WriteFile(static_cast<HANDLE>(file_), line.data(), static_cast<DWORD>(line.size()), &written, nullptr)) {
        file_size_ += written;
    }
}

void Logger::RollIfNeeded(std::size_t incoming) {
    if (file_size_ == 0 || file_size_ + incoming <= options_.max_file_bytes) return;

    CloseHandle(static_cast<HANDLE>(file_));
    file_ = nullptr;
    const std::wstring base = Utf8ToWide(file_path_);
    if (options_.max_files == 1) {
        DeleteFileW(base.c_str());
    } else {
        // intake.log.(N-1) is dropped; each older file moves up by one.
        DeleteFileW((base + L"." + std::to_wstring(options_.max_files - 1)).c_str());
        for (int i = options_.max_files - 2; i >= 1; --i) {
            MoveFileExW((base + L"." + std::to_wstring(i)).c_str(),
                        (base + L"." + std::to_wstring(i + 1)).c_str(), MOVEFILE_REPLACE_EXISTING);
        }
        MoveFileExW(base.c_str(), (base + L".1").c_str(), MOVEFILE_REPLACE_EXISTING);
    }
    file_ = OpenForAppend(base, file_size_);
}

void Logger::WriteEvent(LogLevel level, std::string_view message) {
    if (!event_source_) return;
    const WORD type = level >= LogLevel::Error  ? EVENTLOG_ERROR_TYPE
                      : level == LogLevel::Warn ? EVENTLOG_WARNING_TYPE
                                                : EVENTLOG_INFORMATION_TYPE;
    const std::wstring text = Utf8ToWide(message);
    const wchar_t* strings[1] = {text.c_str()};
    // Event ID 1000: with EventLogMessages.dll as the message file, every ID shows "%1".
    ReportEventW(static_cast<HANDLE>(event_source_), type, 0, 1000, nullptr, 1, 0, strings, nullptr);
}

}  // namespace hc
