// Helpers shared by the C++ tests.
#pragma once

#include <windows.h>

#include <filesystem>
#include <fstream>
#include <memory>
#include <optional>
#include <sstream>
#include <string>
#include <vector>

#include "claim_store.h"
#include "logger.h"
#include "message_loop.h"
#include "util.h"

namespace hctest {

// True if the local MSMQ service is running (integration tests skip otherwise).
inline bool MsmqRunning() {
    SC_HANDLE scm = OpenSCManagerW(nullptr, nullptr, SC_MANAGER_CONNECT);
    if (!scm) return false;
    SC_HANDLE svc = OpenServiceW(scm, L"MSMQ", SERVICE_QUERY_STATUS);
    bool running = false;
    if (svc) {
        SERVICE_STATUS st{};
        running = QueryServiceStatus(svc, &st) && st.dwCurrentState == SERVICE_RUNNING;
        CloseServiceHandle(svc);
    }
    CloseServiceHandle(scm);
    return running;
}

inline std::string ReadTextFile(const std::filesystem::path& p) {
    std::ifstream in(p, std::ios::binary);
    if (!in) throw std::runtime_error("cannot read " + p.string());
    std::ostringstream ss;
    ss << in.rdbuf();
    return ss.str();
}

// A unique empty folder under %TEMP%, deleted when the object goes away.
class TempDir {
public:
    TempDir() {
        path_ = std::filesystem::temp_directory_path() / ("hctest-" + hc::NewGuidString());
        std::filesystem::create_directories(path_);
    }
    ~TempDir() {
        std::error_code ec;
        std::filesystem::remove_all(path_, ec);
    }
    TempDir(const TempDir&) = delete;
    TempDir& operator=(const TempDir&) = delete;

    const std::filesystem::path& path() const { return path_; }
    std::string str() const { return path_.string(); }
    std::string file(const std::string& name) const { return (path_ / name).string(); }

private:
    std::filesystem::path path_;
};

// The real AUT schema (db/schema.sql), optionally with the seed data.
inline void ApplySchema(hc::Database& db, bool with_seed) {
    db.ExecScript(ReadTextFile(HC_SCHEMA_SQL));
    if (with_seed) db.ExecScript(ReadTextFile(HC_SEED_SQL));
}

inline std::unique_ptr<hc::SqliteClaimStore> MemoryStore(bool with_seed = true) {
    auto db = hc::Database::Open(":memory:");
    ApplySchema(db, with_seed);
    return std::make_unique<hc::SqliteClaimStore>(std::move(db));
}

// The section 10.1 worked-example claim.
inline hc::ClaimRecord SampleClaim(const std::string& claim_id = "CLM-000123") {
    hc::ClaimRecord c;
    c.claim_id = claim_id;
    c.correlation_id = "3f2a0000-0000-4000-8000-000000000001";
    c.patient_id = "P-1001";
    c.provider_npi = "1234567893";
    c.payer_code = "PAYER-A";
    c.service_date = "20261105";
    c.cpt_code = "99213";
    c.icd10_code = "J06.9";
    c.units = 1;
    c.billed_amount_cents = 15000;
    c.received_utc = 1'762'300'000'000;
    c.updated_utc = c.received_utc;
    return c;
}

// IOutput that keeps a copy of everything sent, for handler unit tests.
// Set fail_on to make Send throw for one route (simulates an MSMQ send failure).
class RecordingOutput final : public hc::IOutput {
public:
    struct Sent {
        hc::Route route;
        std::vector<std::uint8_t> body;
        std::string label;
        hc::MsmqCorrelation correlation_id;
        std::uint32_t app_specific;
    };

    void Send(hc::Route route, const hc::OutgoingMessage& m) override {
        if (fail_on && *fail_on == route) throw std::runtime_error("simulated send failure");
        sent.push_back({route, {m.body.begin(), m.body.end()}, m.label, m.correlation_id, m.app_specific});
    }

    std::vector<Sent> To(hc::Route route) const {
        std::vector<Sent> out;
        for (const auto& s : sent)
            if (s.route == route) out.push_back(s);
        return out;
    }

    std::vector<Sent> sent;
    std::optional<hc::Route> fail_on;
};

// A logger that writes nowhere (no file, no Event Log, no console).
inline std::unique_ptr<hc::Logger> QuietLogger(const std::string& service = "Test") {
    hc::LoggerOptions o;
    o.service = service;
    o.event_log = false;
    return std::make_unique<hc::Logger>(o);
}

}  // namespace hctest
