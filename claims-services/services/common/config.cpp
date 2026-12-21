#include "config.h"

#include <charconv>
#include <cstdlib>
#include <fstream>
#include <sstream>

#include "logger.h"
#include "util.h"

namespace hc {

IniFile IniFile::Parse(std::string_view text) {
    IniFile ini;
    std::string section;
    std::size_t line_no = 0;
    std::size_t pos = 0;
    // Skip a UTF-8 BOM (Notepad and PowerShell 5 add one).
    if (text.size() >= 3 && text.substr(0, 3) == "\xEF\xBB\xBF") pos = 3;

    while (pos <= text.size()) {
        std::size_t end = text.find('\n', pos);
        if (end == std::string_view::npos) end = text.size();
        const std::string line = Trim(text.substr(pos, end - pos));
        pos = end + 1;
        ++line_no;

        if (line.empty() || line[0] == ';' || line[0] == '#') continue;
        if (line.front() == '[') {
            if (line.back() != ']') {
                throw ConfigError("config line " + std::to_string(line_no) + ": unterminated section header");
            }
            section = ToLowerAscii(Trim(std::string_view(line).substr(1, line.size() - 2)));
            continue;
        }
        const std::size_t eq = line.find('=');
        if (eq == std::string::npos) {
            throw ConfigError("config line " + std::to_string(line_no) + ": expected key = value");
        }
        const std::string key = ToLowerAscii(Trim(std::string_view(line).substr(0, eq)));
        if (key.empty()) {
            throw ConfigError("config line " + std::to_string(line_no) + ": empty key");
        }
        ini.values_[section + "." + key] = Trim(std::string_view(line).substr(eq + 1));
        if (end == text.size()) break;
    }
    return ini;
}

std::optional<std::string> IniFile::Get(std::string_view section, std::string_view key) const {
    const auto it = values_.find(ToLowerAscii(section) + "." + ToLowerAscii(key));
    if (it == values_.end()) return std::nullopt;
    return it->second;
}

namespace {

template <class Int>
void ReadInt(const IniFile& ini, const char* section, const char* key, Int& out, Int min_value) {
    const auto v = ini.Get(section, key);
    if (!v) return;
    Int parsed{};
    const auto* first = v->data();
    const auto* last = v->data() + v->size();
    const auto [ptr, ec] = std::from_chars(first, last, parsed);
    if (ec != std::errc() || ptr != last || parsed < min_value) {
        throw ConfigError(std::string("[") + section + "] " + key + " = '" + *v +
                          "' is not a valid integer >= " + std::to_string(min_value));
    }
    out = parsed;
}

void ReadBool(const IniFile& ini, const char* section, const char* key, bool& out) {
    const auto v = ini.Get(section, key);
    if (!v) return;
    const std::string s = ToLowerAscii(*v);
    if (s == "true" || s == "1" || s == "yes" || s == "on") {
        out = true;
    } else if (s == "false" || s == "0" || s == "no" || s == "off") {
        out = false;
    } else {
        throw ConfigError(std::string("[") + section + "] " + key + " = '" + *v + "' is not true/false");
    }
}

void ReadString(const IniFile& ini, const char* section, const char* key, std::string& out) {
    const auto v = ini.Get(section, key);
    if (!v) return;
    if (v->empty()) throw ConfigError(std::string("[") + section + "] " + key + " must not be empty");
    out = *v;
}

}  // namespace

Config Config::FromIni(const IniFile& ini) {
    Config c;
    ReadString(ini, "common", "db_path", c.db_path);
    ReadString(ini, "common", "log_dir", c.log_dir);
    ReadString(ini, "common", "log_level", c.log_level);
    ReadInt(ini, "common", "heartbeat_sec", c.heartbeat_sec, 1);
    ReadInt(ini, "common", "max_attempts", c.max_attempts, 1);

    ReadString(ini, "queues", "intake", c.queue_intake);
    ReadString(ini, "queues", "validate", c.queue_validate);
    ReadString(ini, "queues", "adjudicate", c.queue_adjudicate);
    ReadString(ini, "queues", "result", c.queue_result);
    ReadString(ini, "queues", "error", c.queue_error);

    ReadInt(ini, "validator", "timely_filing_days", c.timely_filing_days, 1);
    ReadInt<std::int64_t>(ini, "validator", "max_billed_cents", c.max_billed_cents, 1);

    ReadString(ini, "file_ingest", "inbox_dir", c.ingest_inbox_dir);
    ReadString(ini, "file_ingest", "processing_dir", c.ingest_processing_dir);
    ReadString(ini, "file_ingest", "archive_dir", c.ingest_archive_dir);
    ReadString(ini, "file_ingest", "rejected_dir", c.ingest_rejected_dir);
    ReadInt(ini, "file_ingest", "poll_sec", c.ingest_poll_sec, 1);
    ReadString(ini, "file_ingest", "file_patterns", c.ingest_file_patterns);
    ReadInt<std::int64_t>(ini, "file_ingest", "max_file_bytes", c.ingest_max_file_bytes, 1);
    ReadInt(ini, "file_ingest", "max_claims_per_file", c.ingest_max_claims_per_file, 1);

    if (const auto v = ini.Get("defects", "enabled")) c.SetDefects(*v, "[defects] enabled");

    ReadBool(ini, "test_hooks", "enabled", c.test_hooks_enabled);
    ReadBool(ini, "test_hooks", "crash_after_db_commit", c.crash_after_db_commit_setting);
    ReadBool(ini, "test_hooks", "crash_after_queue_commit", c.crash_after_queue_commit_setting);
    for (auto [key, target] : {std::pair{"fail_sends", &c.fail_sends_setting},
                               std::pair{"fail_commits", &c.fail_commits_setting}}) {
        if (const auto v = ini.Get("test_hooks", key)) {
            try {
                *target = ParseOccurrenceRange(*v);
            } catch (const std::invalid_argument& e) {
                throw ConfigError(std::string("[test_hooks] ") + key + ": " + e.what());
            }
        }
    }
    ReadInt(ini, "test_hooks", "delay_before_commit_ms", c.delay_before_commit_ms_setting, 0);

    try {
        (void)ParseLogLevel(c.log_level);
    } catch (const std::invalid_argument& e) {
        throw ConfigError(std::string("[common] log_level: ") + e.what());
    }
    return c;
}

Config Config::Load(const std::string& path) {
    std::ifstream in(Utf8ToWide(path), std::ios::binary);
    if (!in) throw ConfigError("cannot read config file " + path);
    std::ostringstream ss;
    ss << in.rdbuf();
    Config c;
    try {
        c = Parse(ss.str());
    } catch (const ConfigError& e) {
        throw ConfigError(path + ": " + e.what());
    }
    char* env = nullptr;
    std::size_t len = 0;
    if (_dupenv_s(&env, &len, kDefectsEnvVar) == 0 && env != nullptr) {
        const std::string value(env);
        std::free(env);
        c.SetDefects(value, kDefectsEnvVar);
    }
    return c;
}

void Config::SetDefects(std::string_view list, const char* source) {
    try {
        defects = Defects::Parse(list);
    } catch (const std::invalid_argument& e) {
        throw ConfigError(std::string(source) + ": " + e.what());
    }
}

std::string OccurrenceRange::ToString() const {
    if (empty()) return "never";
    return first == last ? std::to_string(first) : std::to_string(first) + "-" + std::to_string(last);
}

OccurrenceRange ParseOccurrenceRange(std::string_view text) {
    auto trim = [](std::string_view t) {
        while (!t.empty() && (t.front() == ' ' || t.front() == '\t')) t.remove_prefix(1);
        while (!t.empty() && (t.back() == ' ' || t.back() == '\t')) t.remove_suffix(1);
        return t;
    };
    auto number = [&](std::string_view t) {
        t = trim(t);
        if (t.empty() || t.size() > 9 || t.find_first_not_of("0123456789") != std::string_view::npos) {
            throw std::invalid_argument("expected N or N-M (1-based), not '" + std::string(text) + "'");
        }
        return std::stoi(std::string(t));
    };
    text = trim(text);
    if (text.empty()) return {};
    const auto dash = text.find('-');
    OccurrenceRange r;
    r.first = number(text.substr(0, dash));
    r.last = dash == std::string_view::npos ? r.first : number(text.substr(dash + 1));
    if (r.first < 1 || r.last < r.first) {
        throw std::invalid_argument("expected N or N-M with 1 <= N <= M, not '" + std::string(text) + "'");
    }
    return r;
}

}  // namespace hc
