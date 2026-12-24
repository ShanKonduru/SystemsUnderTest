#include "validator_handler.h"

#include <utility>

#include "claim_messages.h"
#include "messages.h"
#include "util.h"

namespace hc::validator {

const char* ToString(Outcome outcome) noexcept {
    switch (outcome) {
        case Outcome::Validated: return "VALIDATED";
        case Outcome::Rejected: return "REJECTED";
        case Outcome::ResentValidated: return "RESENT_VALIDATED";
        case Outcome::ResentRejected: return "RESENT_REJECTED";
        case Outcome::Skipped: return "SKIPPED";
        case Outcome::BadEnvelope: return "BAD_ENVELOPE";
        case Outcome::UnknownClaim: return "UNKNOWN_CLAIM";
    }
    return "UNKNOWN";
}

ValidatorHandler::ValidatorHandler(IClaimStore& store, std::string input_queue, RuleSettings settings, Logger& log,
                                   Clock clock)
    : store_(store),
      input_queue_(std::move(input_queue)),
      settings_(settings),
      log_(log),
      clock_(clock ? std::move(clock) : Clock(NowUtcMs)) {}

Outcome ValidatorHandler::Process(const ReceivedMessage& m, IOutput& out) {
    const auto now = clock_();

    const auto envelope = msg::CheckEnvelope(m.body, msg::MsgType::ClaimReceived);
    if (envelope != msg::EnvelopeError::Ok) {
        const auto detail = std::string(msg::ToString(envelope)) + " (" + std::to_string(m.body.size()) + " bytes)";
        RouteToErrorQueue(store_, out, m, kService, input_queue_, kBadEnvelope, detail, now);
        log_.Warn(std::string(kBadEnvelope) + " message " + m.IdText() + " sent to the error queue: " + detail);
        return Outcome::BadEnvelope;
    }

    // The message only names the claim; the stored row is what gets validated (Intake
    // stored exactly what it forwarded, and re-sends must match the first decision).
    const auto claim_id = msg::GetField(msg::DecodeBody<msg::ClaimBody>(m.body).claim_id);
    const auto claim = store_.GetClaim(claim_id);
    if (!claim) {
        const auto detail = "no claim '" + claim_id + "' in the database";
        RouteToErrorQueue(store_, out, m, kService, input_queue_, kUnknownClaim, detail, now);
        log_.Warn(std::string(kUnknownClaim) + " message " + m.IdText() + " sent to the error queue: " + detail);
        return Outcome::UnknownClaim;
    }

    // Decide on the row as it is under the write lock (BEGIN IMMEDIATE), not as it was read
    // above: another instance on the same queue (section 7, --instance) may have validated
    // this claim in between, and then this copy is a re-send, not a second validation.
    StoreTransaction tx(store_);
    const auto current = store_.GetClaim(claim_id);
    const auto outcome = Decide(current ? *current : *claim, out, now);
    tx.Commit();
    return outcome;
}

Outcome ValidatorHandler::Decide(const ClaimRecord& claim, IOutput& out, std::int64_t now) {
    // Idempotency (section 6.2): a redelivered message gets the same downstream message again.
    if (claim.status == status::kValidated) {
        const auto plan = claim.plan_code ? store_.GetPlan(*claim.plan_code) : std::nullopt;
        if (!plan) throw StoreError("VALIDATED claim " + claim.claim_id + " has no usable plan_code");
        SendValidated(claim, *plan, out, now);
        log_.Info(claim.claim_id + " already VALIDATED; ClaimValidated re-sent");
        return Outcome::ResentValidated;
    }
    if (claim.status == status::kRejected) {
        SendRejected(claim, claim.reject_code.value_or(""), claim.validated_utc.value_or(claim.updated_utc), out, now);
        log_.Info(claim.claim_id + " already REJECTED; ClaimResult re-sent");
        return Outcome::ResentRejected;
    }
    if (claim.status != status::kReceived) {
        log_.Info(claim.claim_id + " is already " + claim.status + "; nothing to do");
        return Outcome::Skipped;
    }

    const auto verdict = Evaluate(claim, store_, settings_, EpochDayFromUtcMs(now));
    if (verdict.passed()) {
        const auto& plan = *verdict.plan;
        store_.MarkValidated(claim.claim_id, plan.plan_code, now);
        store_.AddEvent(claim.claim_id, claim.correlation_id, kService, event::kValidated,
                        "plan " + plan.plan_code + " (coinsurance " + std::to_string(plan.coinsurance_bps) +
                            " bps, copay " + std::to_string(plan.copay_cents) + " cents)",
                        now);
        SendValidated(claim, plan, out, now);
        log_.Info(claim.claim_id + " VALIDATED (plan " + plan.plan_code + ", correlation " + claim.correlation_id +
                  ")");
        return Outcome::Validated;
    }

    const auto& r = *verdict.rejection;
    store_.MarkRejected(claim.claim_id, r.code, r.reason, now);
    store_.AddEvent(claim.claim_id, claim.correlation_id, kService, event::kRejected, r.code + ": " + r.reason, now);
    SendRejected(claim, r.code, now, out, now);
    store_.AddEvent(claim.claim_id, claim.correlation_id, kService, event::kResultPublished, "REJECTED " + r.code,
                    now);
    log_.Info(claim.claim_id + " REJECTED " + r.code + ": " + r.reason);
    return Outcome::Rejected;
}

void ValidatorHandler::SendValidated(const ClaimRecord& claim, const PayerPlan& plan, IOutput& out,
                                     std::int64_t now) {
    const auto raw = BuildClaimValidated(claim, plan, now);
    out.Send(Route::Adjudicate, MakeOutgoing(raw, kLabelClaimValidated, claim, msg::MsgType::ClaimValidated));
}

void ValidatorHandler::SendRejected(const ClaimRecord& claim, const std::string& code, std::int64_t processed_utc,
                                    IOutput& out, std::int64_t now) {
    const auto raw = BuildRejectedResult(claim, code, processed_utc, now);
    out.Send(Route::Result, MakeOutgoing(raw, std::string(kLabelClaimResultPrefix) + status::kRejected, claim,
                                         msg::MsgType::ClaimResult));
}

}  // namespace hc::validator
