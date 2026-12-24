#include "heartbeat.h"

#include <windows.h>

#include <stdexcept>

#include "util.h"

namespace hc {

HeartbeatWriter::HeartbeatWriter(IClaimStore& store, std::string service_name, std::string version,
                                 std::int64_t interval_ms, Clock clock)
    : store_(store),
      service_name_(std::move(service_name)),
      version_(std::move(version)),
      interval_ms_(interval_ms),
      clock_(clock ? std::move(clock) : Clock([] { return NowUtcMs(); })) {
    if (interval_ms_ <= 0) throw std::invalid_argument("heartbeat interval must be positive");
}

void HeartbeatWriter::Start() {
    started_utc_ = clock_();
    state_ = "RUNNING";
    Write();
}

bool HeartbeatWriter::TickIfDue() {
    if (clock_() - last_write_utc_ < interval_ms_) return false;
    Write();
    return true;
}

void HeartbeatWriter::WriteNow(const std::string& state) {
    state_ = state;
    Write();
}

void HeartbeatWriter::RecordProcessed() {
    ++processed_;
    last_message_utc_ = clock_();
}

void HeartbeatWriter::RecordFailed() {
    ++failed_;
    last_message_utc_ = clock_();
}

void HeartbeatWriter::Write() {
    if (store_.InTransaction()) {
        throw std::logic_error("heartbeat written inside a message transaction");
    }
    const std::int64_t now = clock_();
    if (started_utc_ == 0) started_utc_ = now;
    Heartbeat h;
    h.service_name = service_name_;
    h.pid = static_cast<std::int64_t>(GetCurrentProcessId());
    h.state = state_;
    h.version = version_;
    h.started_utc = started_utc_;
    h.last_heartbeat_utc = now;
    h.messages_processed = processed_;
    h.messages_failed = failed_;
    h.last_message_utc = last_message_utc_;
    store_.UpsertHeartbeat(h);
    last_write_utc_ = now;
}

}  // namespace hc
