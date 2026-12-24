// X12 837 Professional reader - DESIGN.md sections 6.4.1 and 6.4.2.
//
// Reads a whole interchange, checks its envelope (F002-F007) and turns every CLM loop
// into the fields of a ClaimSubmit, or into a claim-level error C001-C008.
// Pure function: no files, no database, no MSMQ.
#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "x12.h"

namespace hc::edi {

inline constexpr const char* kImplementation837P = "005010X222A1";

// The section 4.2 claim fields of one claim, converted as in the 6.4.1 mapping table.
struct ClaimFields {
    std::string claim_id;
    std::string patient_id;
    std::string provider_npi;
    std::string payer_code;
    std::string service_date;  // YYYYMMDD
    std::string cpt_code;
    std::string icd10_code;    // with the dot: "J06.9"
    int units = 0;
    std::int64_t billed_amount_cents = 0;
};

struct ClaimOutcome {
    int seq = 0;              // 1-based number of the claim in the file
    std::string claim_id;     // CLM01 as written (may be blank)
    int segment = 0;          // the CLM segment's number in the file
    std::optional<ClaimFields> fields;  // set when the claim is good
    std::string error_code;   // C001..C008 when it is not
    std::string error_detail;

    bool ok() const { return fields.has_value(); }
};

struct ReadResult {
    std::optional<x12::Issue> file_error;    // F001..F008: the whole file is rejected
    std::string interchange_control;         // ISA13 (when the ISA could be read)
    std::vector<ClaimOutcome> claims;        // empty when file_error is set
};

struct ReadOptions {
    int max_claims = 5000;  // F007
};

ReadResult Read837(std::string_view text, const ReadOptions& options = {});

// "150", "150.5", "150.00" -> cents. nullopt for anything else (signs, more than two
// decimals, exponents, more than 13 integer digits). Never uses floating point.
std::optional<std::int64_t> ParseCents(std::string_view text);

// X12 ICD-10 codes have no decimal point: "J069" -> "J06.9"; codes of 3 characters
// or less, or that already contain a dot, are returned as they are.
std::string IcdWithDot(const std::string& code);

}  // namespace hc::edi
