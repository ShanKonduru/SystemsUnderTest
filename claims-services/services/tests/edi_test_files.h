// Builds X12 837P test files for the file-ingest tests (DESIGN.md section 6.4.1).
// Counts and control numbers are computed, so a test breaks exactly one thing on purpose.
#pragma once

#include <optional>
#include <string>
#include <vector>

namespace hctest::edi {

// ISA with fixed-width fields; `control` is ISA13 (9 digits).
inline std::string Isa(const std::string& control = "000000001", char element = '*', char component = ':',
                       char repetition = '^') {
    const std::string e(1, element);
    return "ISA" + e + "00" + e + "          " + e + "00" + e + "          " + e + "ZZ" + e + "SUBMITTER01    " + e +
           "ZZ" + e + "HARBOR         " + e + "261105" + e + "1200" + e + repetition + e + "00501" + e + control + e +
           "0" + e + "T" + e + component;
}

struct Envelope {
    std::string isa13 = "000000001";
    std::string gs06 = "1";
    std::string st02 = "0001";
    std::string gs08 = "005010X222A1";
    std::string st01 = "837";
    std::string st03 = "005010X222A1";
    std::optional<std::string> se01, se02, ge01, ge02, iea01, iea02;  // overrides of the computed values
    std::string terminator = "~\n";
    bool with_bht = true;
};

struct Claim {
    std::string id = "CLM-000123";
    std::string amount = "150";
    std::string line_amount;  // default: same as amount
    std::string icd = "ABK:J069";
    std::string procedure = "HC:99213";
    std::string unit_qualifier = "UN";
    std::string units = "1";
    std::string date = "20261105";
    std::string date_format = "D8";
    bool claim_level_date = false;  // DTP*472 before LX instead of in the line
    int lines = 1;
    std::vector<std::string> extra;  // more claim-level segments, before LX (e.g. NM1*82)
    bool with_hi = true, with_sv1 = true, with_date = true;
};

inline std::vector<std::string> ClaimSegments(const Claim& c) {
    std::vector<std::string> s = {"CLM*" + c.id + "*" + c.amount + "***11:B:1*Y*A*Y*Y"};
    if (c.claim_level_date && c.with_date) s.push_back("DTP*472*" + c.date_format + "*" + c.date);
    if (c.with_hi) s.push_back("HI*" + c.icd);
    for (const auto& x : c.extra) s.push_back(x);
    for (int i = 1; i <= c.lines; ++i) {
        s.push_back("LX*" + std::to_string(i));
        if (c.with_sv1) {
            s.push_back("SV1*" + c.procedure + "*" + (c.line_amount.empty() ? c.amount : c.line_amount) + "*" +
                        c.unit_qualifier + "*" + c.units + "***1");
        }
        if (!c.claim_level_date && c.with_date) s.push_back("DTP*472*" + c.date_format + "*" + c.date);
    }
    return s;
}

inline std::vector<std::string> Provider(int hl = 1, const std::string& npi = "1234567893", const std::string& qual = "XX") {
    return {"HL*" + std::to_string(hl) + "**20*1", "NM1*85*2*DEMO CLINIC*****" + qual + "*" + npi};
}

inline std::vector<std::string> Subscriber(int hl = 2, int parent = 1, const std::string& patient = "P-1001",
                                           const std::string& payer = "PAYER-A") {
    return {"HL*" + std::to_string(hl) + "*" + std::to_string(parent) + "*22*0", "SBR*P*18*******CI",
            "NM1*IL*1*DOE*JOHN****MI*" + patient, "NM1*PR*2*PAYER*****PI*" + payer};
}

inline void Append(std::vector<std::string>& to, const std::vector<std::string>& more) {
    to.insert(to.end(), more.begin(), more.end());
}

// The segments between BHT and SE for one provider, one subscriber and these claims.
inline std::vector<std::string> Body(const std::vector<Claim>& claims) {
    std::vector<std::string> b;
    Append(b, Provider());
    Append(b, Subscriber());
    for (const auto& c : claims) Append(b, ClaimSegments(c));
    return b;
}

// A whole file: ISA, GS, ST, BHT, body, SE, GE, IEA.
inline std::string File(const std::vector<std::string>& body, const Envelope& e = {}) {
    std::vector<std::string> st = {"ST*" + e.st01 + "*" + e.st02 + "*" + e.st03};
    if (e.with_bht) st.push_back("BHT*0019*00*BATCH0001*20261105*1200*CH");
    Append(st, body);
    const std::string se01 = e.se01.value_or(std::to_string(st.size() + 1));
    std::string out = Isa(e.isa13) + e.terminator;
    out += "GS*HC*SUBMITTER01*HARBOR*20261105*1200*" + e.gs06 + "*X*" + e.gs08 + e.terminator;
    for (const auto& s : st) out += s + e.terminator;
    out += "SE*" + se01 + "*" + e.se02.value_or(e.st02) + e.terminator;
    out += "GE*" + e.ge01.value_or("1") + "*" + e.ge02.value_or(e.gs06) + e.terminator;
    out += "IEA*" + e.iea01.value_or("1") + "*" + e.iea02.value_or(e.isa13) + e.terminator;
    return out;
}

inline std::string File(const std::vector<Claim>& claims, const Envelope& e = {}) { return File(Body(claims), e); }

// The section 6.4.1 example, character for character (one segment per line).
inline const char* kDesignExample =
    "ISA*00*          *00*          *ZZ*SUBMITTER01    *ZZ*HARBOR         *261105*1200*^*00501*000000001*0*T*:~\n"
    "GS*HC*SUBMITTER01*HARBOR*20261105*1200*1*X*005010X222A1~\n"
    "ST*837*0001*005010X222A1~\n"
    "BHT*0019*00*BATCH0001*20261105*1200*CH~\n"
    "HL*1**20*1~\n"
    "NM1*85*2*DEMO CLINIC*****XX*1234567893~\n"
    "HL*2*1*22*0~\n"
    "SBR*P*18*******CI~\n"
    "NM1*IL*1*DOE*JOHN****MI*P-1001~\n"
    "NM1*PR*2*BLUE CROSS*****PI*PAYER-A~\n"
    "CLM*CLM-000123*150***11:B:1*Y*A*Y*Y~\n"
    "HI*ABK:J069~\n"
    "LX*1~\n"
    "SV1*HC:99213*150*UN*1***1~\n"
    "DTP*472*D8*20261105~\n"
    "SE*14*0001~\n"
    "GE*1*1~\n"
    "IEA*1*000000001~\n";

}  // namespace hctest::edi
