#include "message_loop.h"

#include <windows.h>

#include <stdexcept>
#include <string>
#include <utility>

#include "claim_messages.h"
#include "util.h"

namespace hc {

const char* ToString(Route route) noexcept {
    switch (route) {
        case Route::Validate: return "validate";
        case Route::Adjudicate: return "adjudicate";
        case Route::Result: return "result";
        case Route::Error: return "error";
    }
    return "unknown";
}

void MsmqOutput::AddRoute(Route route, MsmqQueue queue) {
    queues_.insert_or_assign(route, std::move(queue));
}

void MsmqOutput::Send(Route route, const OutgoingMessage& message) {
    const auto it = queues_.find(route);
    if (it == queues_.end()) {
        throw std::logic_error(std::string("no queue registered for route '") + ToString(route) + "'");
    }
    if (tx_ == nullptr || !tx_->active()) {
        throw std::logic_error("MsmqOutput::Send outside a message transaction");
    }
    if (before_send_) before_send_(route);
    it->second.Send(message, tx_);
}

namespace {

void ForwardToErrorQueue(IOutput& out, const ReceivedMessage& m, const std::string& service, const std::string& code) {
    OutgoingMessage o;
    o.body = m.body;
    o.label = "ERR:" + code + ":" + service;
    o.correlation_id = m.correlation_id;
    o.app_specific = m.app_specific;
    out.Send(Route::Error, o);
}

}  // namespace

void WriteErrorAndForward(IClaimStore& store, IOutput& out, const ReceivedMessage& m, const std::string& service,
                          const std::string& input_queue, const std::string& code, const std::string& detail,
                          std::int64_t now) {
    ErrorLogEntry e;
    e.service = service;
    e.queue = input_queue;
    e.msmq_message_id = m.IdText();
    e.error_code = code;
    e.detail = detail;
    e.raw_body = m.body;
    store.LogError(e, now);
    ForwardToErrorQueue(out, m, service, code);
}

void RouteToErrorQueue(IClaimStore& store, IOutput& out, const ReceivedMessage& m, const std::string& service,
                       const std::string& input_queue, const std::string& code, const std::string& detail,
                       std::int64_t now) {
    StoreTransaction tx(store);
    WriteErrorAndForward(store, out, m, service, input_queue, code, detail, now);
    tx.Commit();
}

// --- AttemptTracker ------------------------------------------------------------------------

AttemptTracker::AttemptTracker(IClaimStore& store, std::string service, std::string input_queue, int max_attempts,
                               Logger& log, Clock clock)
    : store_(store),
      service_(std::move(service)),
      input_queue_(std::move(input_queue)),
      max_attempts_(max_attempts),
      log_(log),
      clock_(clock ? std::move(clock) : Clock(NowUtcMs)) {
    if (max_attempts_ < 1) throw std::invalid_argument("max_attempts must be at least 1");
}

int AttemptTracker::PriorAttempts(const ReceivedMessage& m) {
    const auto record = store_.GetAttempts(m.IdText());
    return record ? record->attempts : 0;
}

void AttemptTracker::RouteAsPoison(const ReceivedMessage& m, IOutput& out) {
    const auto now = clock_();
    const auto id = m.IdText();

    StoreTransaction tx(store_);
    const auto record = store_.GetAttempts(id);
    const int attempts = record ? record->attempts : 0;
    const std::string last_error = record ? record->last_error : "";

    // More than max_attempts: an earlier poison delivery of this message recorded everything,
    // then its MSMQ commit failed. Only the harbor.claims.error copy is missing.
    if (attempts > max_attempts_) {
        ForwardToErrorQueue(out, m, service_, kMaxRetries);
        tx.Commit();
        log_.Warn("message " + id + " (" + m.label + ") sent to the error queue again as " + kMaxRetries +
                  " (the previous poison commit failed); error_log and claim already updated");
        return;
    }
    const std::string detail = "failed " + std::to_string(attempts) + " times; last error: " + last_error;

    std::string claim_note;
    if (const auto claim_id = ClaimIdOf(m.body)) {
        if (const auto claim = store_.GetClaim(*claim_id)) {
            // A claim whose final result was already published keeps it: marking it ERROR
            // would contradict the message on harbor.claims.result.
            const bool final_result = claim->status == status::kAdjudicated || claim->status == status::kRejected;
            if (!final_result) store_.MarkError(*claim_id, now);
            store_.AddEvent(*claim_id, claim->correlation_id, service_, event::kError,
                            std::string(kMaxRetries) + ": " + detail, now);
            claim_note = "; claim " + *claim_id + (final_result ? " kept " + claim->status : " set to ERROR");
        }
    }
    WriteErrorAndForward(store_, out, m, service_, input_queue_, kMaxRetries, detail, now);
    tx.Commit();

    log_.Error("message " + id + " (" + m.label + ") sent to the error queue as " + kMaxRetries + " after " +
               std::to_string(attempts) + " failed attempts" + claim_note + "; last error: " + last_error);
}

int AttemptTracker::RecordFailure(const ReceivedMessage& m, const std::string& error) noexcept {
    try {
        const auto now = clock_();
        StoreTransaction tx(store_);
        const int attempts = store_.IncrementAttempts(m.IdText(), service_, error, now);
        if (const auto claim_id = ClaimIdOf(m.body)) {
            if (const auto claim = store_.GetClaim(*claim_id)) {
                store_.AddEvent(*claim_id, claim->correlation_id, service_, event::kRetry,
                                "attempt " + std::to_string(attempts) + " of " + std::to_string(max_attempts_) +
                                    " failed: " + error,
                                now);
            }
        }
        tx.Commit();
        log_.Warn("RETRY message " + m.IdText() + ": attempt " + std::to_string(attempts) + " of " +
                  std::to_string(max_attempts_) + " failed");
        return attempts;
    } catch (const std::exception& e) {
        log_.Warn("could not record the failed attempt for message " + m.IdText() + ": " + e.what());
    } catch (...) {
        log_.Warn("could not record the failed attempt for message " + m.IdText());
    }
    return 0;
}

void AttemptTracker::Clear(const ReceivedMessage& m) noexcept {
    try {
        store_.ClearAttempts(m.IdText());
    } catch (const std::exception& e) {
        log_.Warn("could not clear message_attempts for " + m.IdText() + ": " + e.what());
    } catch (...) {
    }
}

std::function<void(const ReceivedMessage&)> CrashAfterDbCommitHook(Logger& log) {
    return [&log](const ReceivedMessage& m) {
        log.Error("TEST HOOK crash_after_db_commit: terminating after the database commit of message " + m.IdText() +
                  " (" + m.label + "), before the MSMQ commit");
        TerminateProcess(GetCurrentProcess(), kCrashHookExitCode);
    };
}

// --- FaultInjector -------------------------------------------------------------------------

FaultInjector::FaultInjector(OccurrenceRange fail_sends, OccurrenceRange fail_commits,
                             std::uint32_t delay_before_commit_ms, Logger& log, Sleep sleep)
    : fail_sends_(fail_sends),
      fail_commits_(fail_commits),
      delay_ms_(delay_before_commit_ms),
      log_(log),
      sleep_(sleep ? std::move(sleep) : Sleep([](std::uint32_t ms) { ::Sleep(ms); })) {}

std::string FaultInjector::Describe() const {
    return "fail_sends " + fail_sends_.ToString() + ", fail_commits " + fail_commits_.ToString() +
           ", delay_before_commit_ms " + std::to_string(delay_ms_);
}

void FaultInjector::BeforeSend(Route route) {
    const int n = ++sends_;
    if (fail_sends_.Contains(n)) {
        log_.Warn("TEST HOOK fail_sends: send #" + std::to_string(n) + " to " + ToString(route) + " refused");
        throw FaultInjected("TEST HOOK fail_sends: send #" + std::to_string(n) + " refused");
    }
}

void FaultInjector::BeforeCommit(const ReceivedMessage& message) {
    if (delay_ms_ > 0) sleep_(delay_ms_);
    const int n = ++commits_;
    if (fail_commits_.Contains(n)) {
        log_.Warn("TEST HOOK fail_commits: commit #" + std::to_string(n) + " of message " + message.IdText() +
                  " fails after the database commit");
        throw FaultInjected("TEST HOOK fail_commits: commit #" + std::to_string(n) + " failed");
    }
}

// --- RunMessageLoop ------------------------------------------------------------------------

namespace {

// The heartbeat must never take the service down: a busy database is logged and
// the next tick tries again.
void TickHeartbeat(HeartbeatWriter& heartbeat, Logger& log) {
    try {
        heartbeat.TickIfDue();
    } catch (const std::exception& e) {
        log.Warn(std::string("heartbeat write failed: ") + e.what());
    }
}

// Clears the output's transaction pointer whatever happens.
struct BindGuard {
    MsmqOutput& output;
    BindGuard(MsmqOutput& o, MsmqTransaction& tx) : output(o) { output.Bind(&tx); }
    ~BindGuard() { output.Bind(nullptr); }
    BindGuard(const BindGuard&) = delete;
    BindGuard& operator=(const BindGuard&) = delete;
};

}  // namespace

void RunMessageLoop(MsmqQueue& input, MsmqOutput& output, IMessageHandler& handler, HeartbeatWriter& heartbeat,
                    Logger& log, const StopSignal& stop, const MessageLoopOptions& options) {
    AttemptTracker* const tracker = options.attempts;

    while (!stop.Requested()) {
        MsmqTransaction tx;
        auto message = input.Receive(options.receive_timeout_ms, &tx);
        if (!message) {
            tx.Abort();
            TickHeartbeat(heartbeat, log);
            continue;
        }

        bool ok = false;
        int prior_attempts = 0;
        std::string error;
        try {
            BindGuard bind(output, tx);
            if (tracker) prior_attempts = tracker->PriorAttempts(*message);
            if (tracker && prior_attempts >= tracker->max_attempts()) {
                tracker->RouteAsPoison(*message, output);
            } else {
                handler.Handle(*message, output);
                if (options.after_handle) options.after_handle(*message);
            }
            if (options.before_commit) options.before_commit(*message);
            tx.Commit();
            // Only once the MSMQ commit succeeded (section 7): after a success that followed
            // failures, or after a poison delivery.
            if (tracker && prior_attempts > 0) tracker->Clear(*message);
            ok = true;
        } catch (const std::exception& e) {
            error = e.what();
            try {
                if (tx.active()) tx.Abort();
            } catch (const std::exception& abort_error) {
                log.Error(std::string("abort failed: ") + abort_error.what());
            }
            log.Error("message " + message->IdText() + " (" + message->label +
                      ") failed and was returned to the queue: " + error);
        }

        if (ok) {
            heartbeat.RecordProcessed();
        } else {
            heartbeat.RecordFailed();
            if (tracker) tracker->RecordFailure(*message, error);
            stop.WaitFor(options.retry_backoff_ms);
        }
        TickHeartbeat(heartbeat, log);
    }
}

}  // namespace hc
