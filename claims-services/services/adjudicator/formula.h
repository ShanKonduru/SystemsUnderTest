// ClaimAdjudicatorSvc payment formula - DESIGN.md section 6.3.
//
// Pure arithmetic in integer cents. No I/O: the handler looks the inputs up.
#pragma once

#include <cstdint>
#include <string>

#include "defects.h"

namespace hc::adjudicator {

struct FormulaInput {
    std::int64_t billed_amount_cents = 0;
    int units = 1;
    bool self_pay = false;             // payer SELF: no fee schedule, the patient owes everything
    std::int64_t fee_cents = 0;        // fee_schedule.allowed_amount_cents per unit (ignored for SELF)
    std::int64_t copay_cents = 0;      // from ClaimValidated
    int coinsurance_bps = 0;           // from ClaimValidated (2000 = 20.00%)
    std::int64_t deductible_remaining_cents = 0;  // patients.deductible_remaining_cents
    Defects defects;                   // planted defects (defects.h)
};

struct Breakdown {
    std::int64_t allowed = 0;
    std::int64_t copay = 0;
    std::int64_t deductible = 0;  // also the amount taken off the patient's remaining deductible
    std::int64_t coinsurance = 0;
    std::int64_t paid = 0;
    std::int64_t patient_resp = 0;

    bool Balanced() const { return allowed == paid + patient_resp && patient_resp == copay + deductible + coinsurance; }
};

// Section 6.3:
//   allowed     = min(billed, fee * units)            SELF: allowed = billed
//   copay       = min(copay_cents, allowed)
//   deductible  = min(deductible_remaining, allowed - copay)
//   coinsurance = (remaining * bps + 5000) / 10000    round half-up to the cent
//   paid        = remaining - coinsurance
//   SELF: copay = deductible = 0, coinsurance = allowed, paid = 0 (the deductible is not used)
// Throws std::invalid_argument for inputs that cannot come from a validated claim
// (units < 1, billed <= 0, negative fee / copay / deductible, bps outside 0..10000).
Breakdown Calculate(const FormulaInput& in);

// "allowed 12000, paid 3600, patient 8400 (copay 2500, deductible 5000, coinsurance 900)"
std::string Describe(const Breakdown& b);

}  // namespace hc::adjudicator
