// ClaimValidatorSvc message handling - DESIGN.md section 6.2.
#pragma once

#include <cstdint>
#include <functional>
#include <string>

#include "claim_store.h"
#include "logger.h"
#include "message_loop.h"
#include "rules.h"

namespace hc::validator {

inline constexpr const char* kService = "Validator";
inline constexpr const char* kBadEnvelope = "BAD_ENVELOPE";
inline constexpr const char* kUnknownClaim = "UNKNOWN_CLAIM";

enum class Outcome {
    Validated,        // RECEIVED -> VALIDATED, ClaimValidated to harbor.claims.adjudicate
    Rejected,         // RECEIVED -> REJECTED, ClaimResult REJECTED to harbor.claims.result
    ResentValidated,  // already VALIDATED (redelivery): the same ClaimValidated again
    ResentRejected,   // already REJECTED (redelivery): the same ClaimResult again
    Skipped,          // already ADJUDICATED or ERROR: nothing to do
    BadEnvelope,      // -> harbor.claims.error + error_log
    UnknownClaim,     // no claims row for this claim_id -> harbor.claims.error + error_log
};

const char* ToString(Outcome outcome) noexcept;

class ValidatorHandler final : public IMessageHandler {
public:
    using Clock = std::function<std::int64_t()>;

    ValidatorHandler(IClaimStore& store, std::string input_queue, RuleSettings settings, Logger& log,
                     Clock clock = {});

    void Handle(const ReceivedMessage& message, IOutput& out) override { Process(message, out); }
    Outcome Process(const ReceivedMessage& message, IOutput& out);

private:
    Outcome Decide(const ClaimRecord& claim, IOutput& out, std::int64_t now);
    void SendValidated(const ClaimRecord& claim, const PayerPlan& plan, IOutput& out, std::int64_t now);
    void SendRejected(const ClaimRecord& claim, const std::string& code, std::int64_t processed_utc, IOutput& out,
                      std::int64_t now);

    IClaimStore& store_;
    std::string input_queue_;
    RuleSettings settings_;
    Logger& log_;
    Clock clock_;
};

}  // namespace hc::validator
