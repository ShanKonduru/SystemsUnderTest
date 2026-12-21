// ClaimAdjudicatorSvc message handling - DESIGN.md section 6.3.
#pragma once

#include <cstdint>
#include <functional>
#include <string>
#include <utility>

#include "defects.h"

#include "claim_store.h"
#include "formula.h"
#include "logger.h"
#include "message_loop.h"

namespace hc::adjudicator {

inline constexpr const char* kService = "Adjudicator";
inline constexpr const char* kBadEnvelope = "BAD_ENVELOPE";
inline constexpr const char* kUnknownClaim = "UNKNOWN_CLAIM";
inline constexpr const char* kBadState = "BAD_STATE";

enum class Outcome {
    Adjudicated,   // VALIDATED -> ADJUDICATED, adjudications row, deductible used, ClaimResult sent
    Republished,   // adjudications row already there (redelivery): the stored result again
    BadEnvelope,   // -> harbor.claims.error + error_log
    UnknownClaim,  // no claims row -> harbor.claims.error + error_log
    BadState,      // claim not VALIDATED and never adjudicated -> harbor.claims.error + error_log
};

const char* ToString(Outcome outcome) noexcept;

class AdjudicatorHandler final : public IMessageHandler {
public:
    using Clock = std::function<std::int64_t()>;

    AdjudicatorHandler(IClaimStore& store, std::string input_queue, Logger& log, Clock clock = {});

    // Planted defects (defects.h); none by default.
    void SetDefects(Defects defects) { defects_ = std::move(defects); }

    void Handle(const ReceivedMessage& message, IOutput& out) override { Process(message, out); }
    Outcome Process(const ReceivedMessage& message, IOutput& out);

private:
    Outcome Reject(const ReceivedMessage& m, IOutput& out, const char* code, const std::string& detail,
                   Outcome outcome, std::int64_t now);
    void Publish(const ClaimRecord& claim, const Adjudication& adjudication, IOutput& out, std::int64_t now);

    IClaimStore& store_;
    std::string input_queue_;
    Logger& log_;
    Clock clock_;
    Defects defects_;
};

}  // namespace hc::adjudicator
