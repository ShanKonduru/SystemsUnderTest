#include "adjudicator_handler.h"

#include <utility>

#include "claim_messages.h"
#include "messages.h"
#include "util.h"

namespace hc::adjudicator {

const char* ToString(Outcome outcome) noexcept {
    switch (outcome) {
        case Outcome::Adjudicated: return "ADJUDICATED";
        case Outcome::Republished: return "REPUBLISHED";
        case Outcome::BadEnvelope: return "BAD_ENVELOPE";
        case Outcome::UnknownClaim: return "UNKNOWN_CLAIM";
        case Outcome::BadState: return "BAD_STATE";
    }
    return "UNKNOWN";
}

AdjudicatorHandler::AdjudicatorHandler(IClaimStore& store, std::string input_queue, Logger& log, Clock clock)
    : store_(store), input_queue_(std::move(input_queue)), log_(log), clock_(clock ? std::move(clock) : Clock(NowUtcMs)) {}

Outcome AdjudicatorHandler::Reject(const ReceivedMessage& m, IOutput& out, const char* code,
                                   const std::string& detail, Outcome outcome, std::int64_t now) {
    RouteToErrorQueue(store_, out, m, kService, input_queue_, code, detail, now);
    log_.Warn(std::string(code) + " message " + m.IdText() + " sent to the error queue: " + detail);
    return outcome;
}

Outcome AdjudicatorHandler::Process(const ReceivedMessage& m, IOutput& out) {
    const auto now = clock_();

    const auto envelope = msg::CheckEnvelope(m.body, msg::MsgType::ClaimValidated);
    if (envelope != msg::EnvelopeError::Ok) {
        return Reject(m, out, kBadEnvelope,
                      std::string(msg::ToString(envelope)) + " (" + std::to_string(m.body.size()) + " bytes)",
                      Outcome::BadEnvelope, now);
    }
    const auto body = msg::DecodeBody<msg::ClaimValidatedBody>(m.body);
    const auto claim_id = msg::GetField(body.claim.claim_id);

    const auto claim = store_.GetClaim(claim_id);
    if (!claim) {
        return Reject(m, out, kUnknownClaim, "no claim '" + claim_id + "' in the database", Outcome::UnknownClaim,
                      now);
    }

    StoreTransaction tx(store_);

    // Idempotency (section 6.3): never calculate twice, never use the deductible twice.
    if (const auto existing = store_.GetAdjudication(claim_id)) {
        Publish(*claim, *existing, out, now);
        tx.Commit();
        log_.Info(claim_id + " already adjudicated; stored result re-published");
        return Outcome::Republished;
    }

    if (claim->status != status::kValidated) {
        tx.Commit();  // nothing written; RouteToErrorQueue opens its own unit of work
        return Reject(m, out, kBadState,
                      "claim " + claim_id + " is " + claim->status + "; only VALIDATED claims can be adjudicated",
                      Outcome::BadState, now);
    }

    // Inputs: the claim's own fields from the stored row (as the Validator does), the plan's
    // copay and coinsurance from the ClaimValidated enrichment, fee and deductible from the
    // reference tables.
    const auto patient = store_.GetPatient(claim->patient_id);
    if (!patient) throw StoreError("patient " + claim->patient_id + " of claim " + claim_id + " not found");

    FormulaInput in;
    in.billed_amount_cents = claim->billed_amount_cents;
    in.units = claim->units;
    in.self_pay = claim->payer_code == "SELF";
    in.copay_cents = body.copay_cents;
    in.coinsurance_bps = body.coinsurance_bps;
    in.deductible_remaining_cents = patient->deductible_remaining_cents;
    in.defects = defects_;
    if (!in.self_pay) {
        const auto fee = store_.GetFee(claim->payer_code, claim->cpt_code);
        if (!fee) {
            throw StoreError("no fee for " + claim->payer_code + "/" + claim->cpt_code + " (claim " + claim_id + ")");
        }
        in.fee_cents = *fee;
    }

    const auto b = Calculate(in);
    if (!b.Balanced()) throw std::logic_error("adjudication does not balance: " + Describe(b));

    Adjudication a;
    a.claim_id = claim_id;
    a.allowed_cents = b.allowed;
    a.copay_cents = b.copay;
    a.deductible_cents = b.deductible;
    a.coinsurance_cents = b.coinsurance;
    a.paid_cents = b.paid;
    a.patient_resp_cents = b.patient_resp;
    a.adjudicated_utc = now;

    store_.InsertAdjudication(a);
    store_.MarkAdjudicated(claim_id, now);
    if (b.deductible > 0 && !defects_.Has("deductible_not_applied")) {
        store_.ApplyDeductible(claim->patient_id, b.deductible);
    }
    store_.AddEvent(claim_id, claim->correlation_id, kService, event::kAdjudicated, Describe(b), now);
    Publish(*claim, a, out, now);
    store_.AddEvent(claim_id, claim->correlation_id, kService, event::kResultPublished, "ADJUDICATED", now);
    tx.Commit();

    log_.Info(claim_id + " ADJUDICATED: " + Describe(b) + "; patient " + claim->patient_id + " deductible " +
              std::to_string(patient->deductible_remaining_cents) + " -> " +
              std::to_string(patient->deductible_remaining_cents - b.deductible));
    return Outcome::Adjudicated;
}

void AdjudicatorHandler::Publish(const ClaimRecord& claim, const Adjudication& a, IOutput& out, std::int64_t now) {
    const auto raw = BuildAdjudicatedResult(claim, a, now);
    out.Send(Route::Result, MakeOutgoing(raw, std::string(kLabelClaimResultPrefix) + status::kAdjudicated, claim,
                                         msg::MsgType::ClaimResult));
}

}  // namespace hc::adjudicator
