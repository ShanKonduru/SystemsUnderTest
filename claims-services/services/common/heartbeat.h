// Heartbeat writer - DESIGN.md section 6: upsert service_heartbeats every N seconds.
#pragma once

#include <cstdint>
#include <functional>
#include <optional>
#include <string>

#include "claim_store.h"

namespace hc {

class HeartbeatWriter {
public:
    using Clock = std::function<std::int64_t()>;

    HeartbeatWriter(IClaimStore& store, std::string service_name, std::string version,
                    std::int64_t interval_ms, Clock clock = {});

    // Writes state RUNNING with started_utc = now.
    void Start();
    // Writes the current counters if the interval has passed since the last write.
    // Returns true if it wrote. Must be called outside a message transaction.
    bool TickIfDue();
    // Writes immediately with the given state (e.g. STOPPING, STOPPED).
    void WriteNow(const std::string& state);

    void RecordProcessed();
    void RecordFailed();

    std::int64_t processed() const { return processed_; }
    std::int64_t failed() const { return failed_; }
    const std::string& state() const { return state_; }

private:
    void Write();

    IClaimStore& store_;
    std::string service_name_;
    std::string version_;
    std::int64_t interval_ms_;
    Clock clock_;
    std::string state_ = "STARTING";
    std::int64_t started_utc_ = 0;
    std::int64_t last_write_utc_ = 0;
    std::int64_t processed_ = 0;
    std::int64_t failed_ = 0;
    std::optional<std::int64_t> last_message_utc_;
};

}  // namespace hc
