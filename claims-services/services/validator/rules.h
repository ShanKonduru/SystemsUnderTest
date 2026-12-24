// ClaimValidatorSvc business rules V001-V008 - DESIGN.md section 6.2.
//
// Pure decision logic: reads reference data through IClaimStore, writes nothing.
#pragma once

#include <cstdint>
#include <optional>
#include <string>

#include "claim_store.h"
#include "defects.h"

namespace hc::validator {

struct RuleSettings {
    int timely_filing_days = 365;              // [validator] timely_filing_days
    std::int64_t max_billed_cents = 100000000;  // [validator] max_billed_cents ($1,000,000)
    Defects defects;                            // planted defects (defects.h)
};

struct Rejection {
    std::string code;    // "V001" .. "V008"
    std::string reason;  // human-readable, stored in claims.reject_reason
};

// Either the first rule that failed, or the patient's plan (the enrichment for
// ClaimValidated).
struct Verdict {
    std::optional<Rejection> rejection;
    std::optional<PayerPlan> plan;
    bool passed() const { return !rejection.has_value(); }
};

// True for "CLM-" followed by exactly six digits (V001).
bool IsWellFormedClaimId(const std::string& claim_id);

// Evaluates V001..V008 in order; the first failure wins. `today` is the current UTC
// day (days since 1970-01-01) for V007. Throws StoreError if the claim passes every
// rule but the patient's plan is missing (a reference-data fault, not a rejection).
Verdict Evaluate(const ClaimRecord& claim, IClaimStore& store, const RuleSettings& settings, std::int64_t today);

}  // namespace hc::validator
