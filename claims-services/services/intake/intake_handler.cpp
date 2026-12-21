#include "intake_handler.h"

#include <stdexcept>
#include <utility>

#include "util.h"

namespace hc::intake {

const char* ToString(Outcome outcome) noexcept {
    switch (outcome) {
        case Outcome::Forwarded: return "FORWARDED";
        case Outcome::Reforwarded: return "REFORWARDED";
        case Outcome::Duplicate: return "DUPLICATE";
        case Outcome::BadEnvelope: return "BAD_ENVELOPE";
        case Outcome::BadFields: return "BAD_FIELDS";
    }
    return "UNKNOWN";
}

namespace {

// Printable ASCII up to the first NUL. Anything else could not be normalized,
// stored as clean text, or forwarded (SetField rejects it).
template <std::size_t N>
void CheckText(std::vector<std::string>& problems, const char* name, const char (&field)[N]) {
    for (std::size_t i = 0; i < N && field[i] != '\0'; ++i) {
        const auto c = static_cast<unsigned char>(field[i]);
        if (c < 0x20 || c > 0x7E) {
            problems.push_back(std::string(name) + " contains a non-printable or non-ASCII byte at offset " +
                               std::to_string(i));
            return;
        }
    }
}

template <std::size_t N>
void NormalizeField(char (&dst)[N], const char (&src)[N]) {
    msg::SetField(dst, ToUpperAscii(Trim(msg::GetField(src))));
}

std::string Join(const std::vector<std::string>& parts) {
    std::string out;
    for (const auto& p : parts) {
        if (!out.empty()) out += "; ";
        out += p;
    }
    return out;
}

}  // namespace

std::vector<std::string> CheckFields(const msg::MsgHeader& header, const msg::ClaimBody& body) {
    std::vector<std::string> problems;

    CheckText(problems, "claim_id", body.claim_id);
    CheckText(problems, "patient_id", body.patient_id);
    CheckText(problems, "provider_npi", body.provider_npi);
    CheckText(problems, "payer_code", body.payer_code);
    CheckText(problems, "service_date", body.service_date);
    CheckText(problems, "cpt_code", body.cpt_code);
    CheckText(problems, "icd10_code", body.icd10_code);

    if (Trim(msg::GetField(body.claim_id)).empty()) problems.emplace_back("claim_id is blank");
    if (body.units < 1) problems.push_back("units must be >= 1 (got " + std::to_string(body.units) + ")");

    const auto date = msg::GetField(body.service_date);
    if (!IsValidYyyymmdd(date)) problems.push_back("service_date '" + date + "' is not a valid YYYYMMDD date");

    const auto corr = msg::GetField(header.correlation_id);
    try {
        (void)msg::CorrelationIdToMsmq(corr);
    } catch (const std::invalid_argument&) {
        problems.push_back("correlation_id '" + corr + "' is not a GUID");
    }
    return problems;
}

msg::ClaimBody Normalize(const msg::ClaimBody& in) {
    msg::ClaimBody out{};
    NormalizeField(out.claim_id, in.claim_id);
    NormalizeField(out.patient_id, in.patient_id);
    NormalizeField(out.provider_npi, in.provider_npi);
    NormalizeField(out.payer_code, in.payer_code);
    NormalizeField(out.service_date, in.service_date);
    NormalizeField(out.cpt_code, in.cpt_code);
    NormalizeField(out.icd10_code, in.icd10_code);
    out.units = in.units;
    out.billed_amount_cents = in.billed_amount_cents;
    return out;
}

IntakeHandler::IntakeHandler(IClaimStore& store, std::string input_queue, Logger& log, Clock clock)
    : store_(store), input_queue_(std::move(input_queue)), log_(log), clock_(clock ? std::move(clock) : Clock(NowUtcMs)) {}

Outcome IntakeHandler::Process(const ReceivedMessage& m, IOutput& out) {
    const auto now = clock_();

    // Step 2: envelope.
    const auto envelope = msg::CheckEnvelope(m.body, msg::MsgType::ClaimSubmit);
    if (envelope != msg::EnvelopeError::Ok) {
        const auto detail = std::string(msg::ToString(envelope)) + " (" + std::to_string(m.body.size()) + " bytes)";
        RouteToErrorQueue(store_, out, m, kService, input_queue_, kBadEnvelope, detail, now);
        log_.Warn(std::string(kBadEnvelope) + " message " + m.IdText() + " sent to the error queue: " + detail);
        return Outcome::BadEnvelope;
    }
    const auto header = msg::ReadHeader(m.body);
    const auto body = msg::DecodeBody<msg::ClaimBody>(m.body);

    // Step 3: structural field check.
    if (const auto problems = CheckFields(header, body); !problems.empty()) {
        const auto detail = Join(problems);
        RouteToErrorQueue(store_, out, m, kService, input_queue_, kBadFields, detail, now);
        log_.Warn(std::string(kBadFields) + " message " + m.IdText() + " sent to the error queue: " + detail);
        return Outcome::BadFields;
    }

    // Step 4: normalize.
    const auto incoming = ClaimFromBody(Normalize(body), msg::GetField(header.correlation_id), now);

    // Step 5: idempotency, then step 6: forward, step 7: commit SQLite (the caller commits MSMQ).
    StoreTransaction tx(store_);
    const auto existing = store_.GetClaim(incoming.claim_id);

    if (existing && existing->status != status::kReceived && !defects_.Has("duplicate_submission_forwarded")) {
        store_.AddEvent(existing->claim_id, incoming.correlation_id, kService, event::kDuplicateSubmission,
                        "claim is already " + existing->status + "; not forwarded", now);
        tx.Commit();
        log_.Warn(existing->claim_id + " duplicate submission ignored (status " + existing->status +
                  ", correlation " + incoming.correlation_id + ")");
        return Outcome::Duplicate;
    }

    Outcome outcome = Outcome::Forwarded;
    ClaimRecord claim = incoming;
    if (existing) {
        // Still RECEIVED: a redelivery after a crash between the two commits. The stored
        // claim (and its correlation ID) is what goes forward.
        claim = *existing;
        outcome = Outcome::Reforwarded;
    } else {
        store_.InsertClaim(claim);
        store_.AddEvent(claim.claim_id, claim.correlation_id, kService, event::kReceived, "", now);
    }

    Forward(claim, out, now);
    store_.AddEvent(claim.claim_id, claim.correlation_id, kService, event::kForwarded,
                    outcome == Outcome::Reforwarded ? "re-forwarded for validation (claim was still RECEIVED)"
                                                    : "forwarded for validation",
                    now);
    tx.Commit();

    log_.Info(claim.claim_id + (outcome == Outcome::Reforwarded ? " re-forwarded" : " received and forwarded") +
              " (correlation " + claim.correlation_id + ")");
    return outcome;
}

void IntakeHandler::Forward(const ClaimRecord& claim, IOutput& out, std::int64_t now) {
    const auto raw = BuildClaimReceived(claim, now);
    out.Send(Route::Validate, MakeOutgoing(raw, kLabelClaimReceived, claim, msg::MsgType::ClaimReceived));
}

}  // namespace hc::intake
