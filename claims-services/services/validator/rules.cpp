#include "rules.h"

#include <algorithm>

#include "util.h"

namespace hc::validator {

namespace {

bool AllDigits(const std::string& s) {
    return !s.empty() && std::all_of(s.begin(), s.end(), [](char c) { return c >= '0' && c <= '9'; });
}

Verdict Reject(const char* code, std::string reason) { return Verdict{Rejection{code, std::move(reason)}, {}}; }

std::string Money(std::int64_t cents) { return std::to_string(cents) + " cents"; }

}  // namespace

bool IsWellFormedClaimId(const std::string& id) {
    return id.size() == 10 && id.compare(0, 4, "CLM-") == 0 && AllDigits(id.substr(4));
}

Verdict Evaluate(const ClaimRecord& c, IClaimStore& store, const RuleSettings& settings, std::int64_t today) {
    // V001: claim_id format.
    if (!IsWellFormedClaimId(c.claim_id)) {
        return Reject("V001", "claim_id '" + c.claim_id + "' is not in the form CLM-nnnnnn");
    }

    // V002: patient exists.
    const auto patient = store.GetPatient(c.patient_id);
    if (!patient) return Reject("V002", "patient " + c.patient_id + " not found");

    // V003: same payer, and the service date inside the coverage period
    // (YYYYMMDD strings compare in date order).
    if (patient->payer_code != c.payer_code) {
        return Reject("V003", "patient " + c.patient_id + " is covered by " + patient->payer_code + ", not " +
                                  c.payer_code);
    }
    const bool after_end = settings.defects.Has("coverage_end_exclusive") ? c.service_date >= patient->coverage_end
                                                                          : c.service_date > patient->coverage_end;
    if (c.service_date < patient->coverage_start || after_end) {
        return Reject("V003", "service date " + c.service_date + " is outside the coverage of patient " +
                                  c.patient_id + " (" + patient->coverage_start + " to " + patient->coverage_end + ")");
    }

    // V004: provider NPI well-formed, known and active.
    if (c.provider_npi.size() != 10 || !AllDigits(c.provider_npi)) {
        return Reject("V004", "provider NPI '" + c.provider_npi + "' is not 10 digits");
    }
    const auto provider = store.GetProvider(c.provider_npi);
    if (!provider) return Reject("V004", "provider " + c.provider_npi + " not found");
    if (!provider->active) return Reject("V004", "provider " + c.provider_npi + " is not active");

    // V005: the payer covers the CPT code (self-pay has no fee schedule).
    if (c.payer_code != "SELF" && !store.GetFee(c.payer_code, c.cpt_code)) {
        return Reject("V005", "CPT " + c.cpt_code + " not covered by payer " + c.payer_code);
    }

    // V006: billed amount in range.
    if (c.billed_amount_cents <= 0 || c.billed_amount_cents > settings.max_billed_cents) {
        return Reject("V006", "billed amount " + Money(c.billed_amount_cents) + " is not between 1 and " +
                                  Money(settings.max_billed_cents));
    }

    // V007: timely filing.
    if (!IsValidYyyymmdd(c.service_date)) {
        return Reject("V007", "service date '" + c.service_date + "' is not a valid date");
    }
    const auto age_days = today - EpochDayFromYyyymmdd(c.service_date);
    if (age_days < 0) {
        return Reject("V007", "service date " + c.service_date + " is in the future (today is " +
                                  YyyymmddFromEpochDay(today) + ")");
    }
    const bool too_old = settings.defects.Has("timely_filing_off_by_one") ? age_days >= settings.timely_filing_days
                                                                          : age_days > settings.timely_filing_days;
    if (too_old) {
        return Reject("V007", "service date " + c.service_date + " is " + std::to_string(age_days) +
                                  " days old; the filing limit is " + std::to_string(settings.timely_filing_days));
    }

    // V008: not a duplicate of a service already paid.
    const bool duplicate = settings.defects.Has("duplicate_ignores_provider") ? store.HasAdjudicatedDuplicateAnyProvider(c)
                                                                              : store.HasAdjudicatedDuplicate(c);
    if (duplicate) {
        return Reject("V008", "duplicate service: an ADJUDICATED claim has the same patient, provider, CPT " +
                                  c.cpt_code + " and service date " + c.service_date);
    }

    const auto plan = store.GetPlan(patient->plan_code);
    if (!plan) throw StoreError("plan " + patient->plan_code + " of patient " + c.patient_id + " not found");
    return Verdict{std::nullopt, plan};
}

}  // namespace hc::validator
