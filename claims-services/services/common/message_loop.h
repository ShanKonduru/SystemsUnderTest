// The main loop shared by all services - DESIGN.md sections 6 and 7.
//
//   loop until stop requested:
//       tx = MQBeginTransaction()
//       msg = MQReceiveMessage(input_queue, timeout = 1000 ms, tx)
//       if timeout: tx.Abort(); heartbeat_if_due(); continue
//       handle(msg, tx)          // the service's IMessageHandler
//       tx.Commit()  (or Abort on exception -> redelivery)
//
// Section 7: failures are counted per MSMQ message (AttemptTracker); after
// max_attempts failures the message goes to harbor.claims.error instead of the handler.
//
// Handlers send through IOutput, so they can be unit-tested without MSMQ. In the
// real loop every send joins the MSMQ transaction of the message being handled.
#pragma once

#include <cstdint>
#include <functional>
#include <stdexcept>
#include <map>
#include <string>

#include "claim_store.h"
#include "heartbeat.h"
#include "logger.h"
#include "msmq.h"
#include "config.h"
#include "service_host.h"

namespace hc {

// Where a service can send. Each service registers only the routes it uses.
enum class Route { Validate, Adjudicate, Result, Error };

const char* ToString(Route route) noexcept;

class IOutput {
public:
    virtual ~IOutput() = default;
    virtual void Send(Route route, const OutgoingMessage& message) = 0;
};

// IOutput over real queues. Send() only works while bound to a transaction:
// a send outside the message's transaction would break the section 7 guarantee.
class MsmqOutput final : public IOutput {
public:
    void AddRoute(Route route, MsmqQueue queue);
    bool HasRoute(Route route) const { return queues_.contains(route); }

    void Bind(MsmqTransaction* tx) { tx_ = tx; }

    // Test hook (FaultInjector::BeforeSend): runs before every send and may throw.
    void SetBeforeSend(std::function<void(Route)> fn) { before_send_ = std::move(fn); }

    // Throws std::logic_error if the route is not registered or no transaction is bound.
    void Send(Route route, const OutgoingMessage& message) override;

private:
    std::map<Route, MsmqQueue> queues_;
    MsmqTransaction* tx_ = nullptr;
    std::function<void(Route)> before_send_;
};

class IMessageHandler {
public:
    virtual ~IMessageHandler() = default;

    // Handles one message. Sends go through `out` inside the caller's MSMQ
    // transaction. The handler commits its own store transaction before it returns
    // (section 7: SQLite commit, then MSMQ commit). Throwing aborts the MSMQ
    // transaction, so the message goes back to the queue.
    virtual void Handle(const ReceivedMessage& message, IOutput& out) = 0;
};

// Sections 3 and 6: a message the service cannot use goes to harbor.claims.error unchanged
// (label "ERR:<code>:<service>", the sender's own correlation ID and app-specific
// value), plus an error_log row with the raw bytes, in one store transaction. The
// caller then commits the MSMQ transaction: the message is consumed, not retried.
void RouteToErrorQueue(IClaimStore& store, IOutput& out, const ReceivedMessage& message, const std::string& service,
                       const std::string& input_queue, const std::string& code, const std::string& detail,
                       std::int64_t now);

// The same without its own store transaction: the caller must have one open.
void WriteErrorAndForward(IClaimStore& store, IOutput& out, const ReceivedMessage& message,
                          const std::string& service, const std::string& input_queue, const std::string& code,
                          const std::string& detail, std::int64_t now);

inline constexpr const char* kMaxRetries = "MAX_RETRIES";

// Section 7 poison-message handling, kept out of the loop so it can be unit-tested
// with an in-memory store and a recording IOutput.
//
//   failure  -> the MSMQ transaction is aborted (message back on the queue), then
//               RecordFailure: message_attempts + 1 and a RETRY event for a known claim
//   next delivery with attempts >= max_attempts -> RouteAsPoison instead of the handler:
//               harbor.claims.error ("ERR:MAX_RETRIES:<svc>"), error_log, claim -> ERROR, ERROR event
//   success after earlier failures -> Clear (the message_attempts row is removed)
//   poison delivered -> Clear, but only after the MSMQ commit. If that commit fails, the
//               count survives (and goes up), so the redelivery is poison again at once; its
//               error_log row, ERROR event and claim status are already committed and are
//               not written twice: only the copy to harbor.claims.error is sent again.
//
// So the handler sees a message at most max_attempts times, even when a commit fails.
class AttemptTracker {
public:
    using Clock = std::function<std::int64_t()>;

    AttemptTracker(IClaimStore& store, std::string service, std::string input_queue, int max_attempts, Logger& log,
                   Clock clock = {});

    int max_attempts() const { return max_attempts_; }

    // How often this message has failed before. Throws on a database error.
    int PriorAttempts(const ReceivedMessage& message);

    // The message has failed max_attempts times: consume it (one store transaction; the
    // caller then commits the MSMQ transaction and calls Clear). Throws on failure, like a
    // handler.
    void RouteAsPoison(const ReceivedMessage& message, IOutput& out);

    // After a failed attempt (MSMQ transaction already aborted). Returns the new count,
    // or 0 if it could not be recorded (e.g. the database is locked). Never throws.
    int RecordFailure(const ReceivedMessage& message, const std::string& error) noexcept;

    // After a success that followed failures. Never throws.
    void Clear(const ReceivedMessage& message) noexcept;

private:
    IClaimStore& store_;
    std::string service_;
    std::string input_queue_;
    int max_attempts_;
    Logger& log_;
    Clock clock_;
};

struct MessageLoopOptions {
    std::uint32_t receive_timeout_ms = 1000;
    std::uint32_t retry_backoff_ms = 1000;  // after a failed message (section 7, transient failures)

    // Poison handling. Without a tracker a failing message is retried forever.
    AttemptTracker* attempts = nullptr;

    // Called after the handler returned (its store transaction is committed) and before the
    // MSMQ commit: the window section 7 says a crash can hit. Only the crash_after_db_commit
    // test hook uses it.
    std::function<void(const ReceivedMessage&)> after_handle;

    // Called right before the MSMQ commit of every message (after after_handle, also for a
    // poison message). Throwing counts as a failed commit: the transaction is aborted and the
    // message is redelivered. Only the fault-injection test hooks use it.
    std::function<void(const ReceivedMessage&)> before_commit;
};

// Section 11 [test_hooks] fail_sends / fail_commits / delay_before_commit_ms, for white-box
// tests of the retry, poison and idempotency paths in a running service. Off unless
// [test_hooks] enabled = true. Counts are per process, from start-up, 1-based.
class FaultInjected : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

class FaultInjector {
public:
    using Sleep = std::function<void(std::uint32_t ms)>;

    FaultInjector(OccurrenceRange fail_sends, OccurrenceRange fail_commits, std::uint32_t delay_before_commit_ms,
                  Logger& log, Sleep sleep = {});

    bool active() const { return !fail_sends_.empty() || !fail_commits_.empty() || delay_ms_ > 0; }
    std::string Describe() const;

    // Throws FaultInjected on the configured sends.
    void BeforeSend(Route route);
    // Waits delay_before_commit_ms, then throws FaultInjected on the configured commits.
    void BeforeCommit(const ReceivedMessage& message);

    int sends() const { return sends_; }
    int commits() const { return commits_; }

private:
    OccurrenceRange fail_sends_;
    OccurrenceRange fail_commits_;
    std::uint32_t delay_ms_;
    Logger& log_;
    Sleep sleep_;
    int sends_ = 0;
    int commits_ = 0;
};

// Section 11 [test_hooks] crash_after_db_commit: kills the process (exit code
// kCrashHookExitCode, no clean-up) so MSMQ aborts the open transaction.
inline constexpr unsigned kCrashHookExitCode = 99;
std::function<void(const ReceivedMessage&)> CrashAfterDbCommitHook(Logger& log);

// Runs until `stop` is requested; finishes the message in hand first.
// MSMQ errors on the input queue itself (e.g. the queue was deleted) propagate:
// the service cannot do anything useful without its input.
void RunMessageLoop(MsmqQueue& input, MsmqOutput& output, IMessageHandler& handler, HeartbeatWriter& heartbeat,
                    Logger& log, const StopSignal& stop, const MessageLoopOptions& options = {});

}  // namespace hc
