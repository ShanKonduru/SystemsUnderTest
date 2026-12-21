#include "claim_messages.h"

#include <utility>

#include "util.h"

namespace hc {

std::optional<std::string> ClaimIdOf(std::span<const std::uint8_t> raw) noexcept {
    try {
        for (const auto type : {msg::MsgType::ClaimSubmit, msg::MsgType::ClaimReceived, msg::MsgType::ClaimValidated}) {
            if (msg::CheckEnvelope(raw, type) != msg::EnvelopeError::Ok) continue;
            // ClaimValidatedBody starts with the same ClaimBody.
            const auto body = msg::DecodeBody<msg::ClaimBody>(raw);
            auto id = ToUpperAscii(Trim(msg::GetField(body.claim_id)));
            if (id.empty()) return std::nullopt;
            return id;
        }
    } catch (...) {
    }
    return std::nullopt;
}

ClaimRecord ClaimFromBody(const msg::ClaimBody& b, const std::string& correlation_id, std::int64_t now) {
    ClaimRecord c;
    c.claim_id = msg::GetField(b.claim_id);
    c.correlation_id = correlation_id;
    c.patient_id = msg::GetField(b.patient_id);
    c.provider_npi = msg::GetField(b.provider_npi);
    c.payer_code = msg::GetField(b.payer_code);
    c.service_date = msg::GetField(b.service_date);
    c.cpt_code = msg::GetField(b.cpt_code);
    c.icd10_code = msg::GetField(b.icd10_code);
    c.units = b.units;
    c.billed_amount_cents = b.billed_amount_cents;
    c.status = status::kReceived;
    c.received_utc = now;
    c.updated_utc = now;
    return c;
}

msg::ClaimBody BodyFromClaim(const ClaimRecord& c) {
    msg::ClaimBody b{};
    msg::SetField(b.claim_id, c.claim_id);
    msg::SetField(b.patient_id, c.patient_id);
    msg::SetField(b.provider_npi, c.provider_npi);
    msg::SetField(b.payer_code, c.payer_code);
    msg::SetField(b.service_date, c.service_date);
    msg::SetField(b.cpt_code, c.cpt_code);
    msg::SetField(b.icd10_code, c.icd10_code);
    b.units = static_cast<std::uint16_t>(c.units);
    b.billed_amount_cents = c.billed_amount_cents;
    return b;
}

std::vector<std::uint8_t> BuildClaimReceived(const ClaimRecord& c, std::int64_t now) {
    return msg::Encode(msg::MakeHeader(msg::MsgType::ClaimReceived, c.correlation_id, now), BodyFromClaim(c));
}

std::vector<std::uint8_t> BuildClaimValidated(const ClaimRecord& c, const PayerPlan& plan, std::int64_t now) {
    msg::ClaimValidatedBody b{};
    b.claim = BodyFromClaim(c);
    msg::SetField(b.plan_code, plan.plan_code);
    b.coinsurance_bps = static_cast<std::uint16_t>(plan.coinsurance_bps);
    b.copay_cents = plan.copay_cents;
    return msg::Encode(msg::MakeHeader(msg::MsgType::ClaimValidated, c.correlation_id, now), b);
}

std::vector<std::uint8_t> BuildRejectedResult(const ClaimRecord& c, const std::string& reject_code,
                                              std::int64_t processed_utc, std::int64_t now) {
    msg::ClaimResultBody b{};
    msg::SetField(b.claim_id, c.claim_id);
    msg::SetField(b.status, status::kRejected);
    msg::SetField(b.reject_code, reject_code);
    b.processed_utc = processed_utc;
    return msg::Encode(msg::MakeHeader(msg::MsgType::ClaimResult, c.correlation_id, now), b);
}

std::vector<std::uint8_t> BuildAdjudicatedResult(const ClaimRecord& c, const Adjudication& a, std::int64_t now) {
    msg::ClaimResultBody b{};
    msg::SetField(b.claim_id, c.claim_id);
    msg::SetField(b.status, status::kAdjudicated);
    b.allowed_cents = a.allowed_cents;
    b.paid_cents = a.paid_cents;
    b.patient_resp_cents = a.patient_resp_cents;
    b.processed_utc = a.adjudicated_utc;
    return msg::Encode(msg::MakeHeader(msg::MsgType::ClaimResult, c.correlation_id, now), b);
}

OutgoingMessage MakeOutgoing(const std::vector<std::uint8_t>& body, std::string label, const ClaimRecord& claim,
                             msg::MsgType type) {
    OutgoingMessage o;
    o.body = body;
    o.label = std::move(label);
    o.correlation_id = msg::CorrelationIdToMsmq(claim.correlation_id);
    o.app_specific = static_cast<std::uint32_t>(type);
    return o;
}

}  // namespace hc
