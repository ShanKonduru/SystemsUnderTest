// ClaimIntakeSvc message handling - DESIGN.md section 6.1.
//
// Kept apart from main.cpp so the whole behavior can be unit-tested with an
// in-memory ClaimStore and a recording IOutput (no MSMQ, no SCM).
#pragma once

#include <cstdint>
#include <functional>
#include <string>
#include <utility>

#include "defects.h"
#include <vector>

#include "claim_messages.h"
#include "claim_store.h"
#include "logger.h"
#include "message_loop.h"
#include "messages.h"

namespace hc::intake {

inline constexpr const char* kService = "Intake";
inline constexpr const char* kBadEnvelope = "BAD_ENVELOPE";
inline constexpr const char* kBadFields = "BAD_FIELDS";

enum class Outcome {
    Forwarded,    // new claim: saved as RECEIVED and forwarded
    Reforwarded,  // claim already RECEIVED (redelivery after a crash): forwarded again
    Duplicate,    // claim already past RECEIVED: DUPLICATE_SUBMISSION event, not forwarded
    BadEnvelope,  // -> harbor.claims.error + error_log, no claim row
    BadFields,    // -> harbor.claims.error + error_log, no claim row
};

const char* ToString(Outcome outcome) noexcept;

// Section 6.1 step 3, structural checks only. Returns one line per problem;
// empty means the message is usable.
std::vector<std::string> CheckFields(const msg::MsgHeader& header, const msg::ClaimBody& body);

// Section 6.1 step 4: every text field trimmed and upper-cased. Numbers unchanged.
// Requires a body that passed CheckFields.
msg::ClaimBody Normalize(const msg::ClaimBody& body);

class IntakeHandler final : public IMessageHandler {
public:
    using Clock = std::function<std::int64_t()>;

    // input_queue is recorded in error_log.queue.
    IntakeHandler(IClaimStore& store, std::string input_queue, Logger& log, Clock clock = {});

    // Planted defects (defects.h); none by default.
    void SetDefects(Defects defects) { defects_ = std::move(defects); }

    void Handle(const ReceivedMessage& message, IOutput& out) override { Process(message, out); }

    // Same as Handle, but tells the caller what happened (for tests and logging).
    Outcome Process(const ReceivedMessage& message, IOutput& out);

private:
    void Forward(const ClaimRecord& claim, IOutput& out, std::int64_t now);

    IClaimStore& store_;
    std::string input_queue_;
    Logger& log_;
    Clock clock_;
    Defects defects_;
};

}  // namespace hc::intake
