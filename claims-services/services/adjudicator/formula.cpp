#include "formula.h"

#include <algorithm>
#include <stdexcept>

namespace hc::adjudicator {

Breakdown Calculate(const FormulaInput& in) {
    if (in.units < 1) throw std::invalid_argument("units must be >= 1");
    if (in.billed_amount_cents <= 0) throw std::invalid_argument("billed amount must be > 0");
    if (in.fee_cents < 0 || in.copay_cents < 0 || in.deductible_remaining_cents < 0) {
        throw std::invalid_argument("fee, copay and deductible must not be negative");
    }
    if (in.coinsurance_bps < 0 || in.coinsurance_bps > 10000) {
        throw std::invalid_argument("coinsurance_bps must be 0..10000");
    }

    Breakdown b;
    if (in.self_pay) {
        b.allowed = in.billed_amount_cents;
        b.coinsurance = b.allowed;
        b.patient_resp = b.allowed;
        return b;
    }

    b.allowed = std::min(in.billed_amount_cents, in.fee_cents * in.units);
    b.copay = std::min(in.copay_cents, b.allowed);
    std::int64_t remaining = b.allowed - b.copay;
    b.deductible = std::min(in.deductible_remaining_cents, remaining);
    remaining -= b.deductible;
    b.coinsurance = (remaining * in.coinsurance_bps + 5000) / 10000;
    b.paid = remaining - b.coinsurance;
    b.patient_resp = b.copay + b.deductible + b.coinsurance;
    return b;
}

std::string Describe(const Breakdown& b) {
    return "allowed " + std::to_string(b.allowed) + ", paid " + std::to_string(b.paid) + ", patient " +
           std::to_string(b.patient_resp) + " (copay " + std::to_string(b.copay) + ", deductible " +
           std::to_string(b.deductible) + ", coinsurance " + std::to_string(b.coinsurance) + ")";
}

}  // namespace hc::adjudicator
