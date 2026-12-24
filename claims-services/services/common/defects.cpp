#include "defects.h"

#include <stdexcept>

#include "util.h"

namespace hc {

const std::vector<DefectInfo>& KnownDefects() {
    static const std::vector<DefectInfo> known{
        {"coverage_end_exclusive", "Validator"},
        {"timely_filing_off_by_one", "Validator"},
        {"duplicate_ignores_provider", "Validator"},
        {"units_ignored", "Adjudicator"},
        {"coinsurance_truncates", "Adjudicator"},
        {"deductible_not_applied", "Adjudicator"},
        {"self_payer_uses_deductible", "Adjudicator"},
        {"duplicate_submission_forwarded", "Intake"},
    };
    return known;
}

Defects Defects::Parse(std::string_view list) {
    Defects d;
    std::size_t pos = 0;
    while (pos <= list.size()) {
        std::size_t comma = list.find(',', pos);
        if (comma == std::string_view::npos) comma = list.size();
        const std::string name = ToLowerAscii(Trim(list.substr(pos, comma - pos)));
        pos = comma + 1;
        if (!name.empty()) {
            bool known = false;
            for (const auto& k : KnownDefects()) known = known || name == k.name;
            if (!known) {
                std::string names;
                for (const auto& k : KnownDefects()) names += std::string(names.empty() ? "" : ", ") + k.name;
                throw std::invalid_argument("unknown defect '" + name + "'. Known: " + names + ".");
            }
            d.on_.insert(name);
        }
        if (comma == list.size()) break;
    }
    return d;
}

std::string Defects::ToString() const {
    std::string out;
    for (const auto& k : KnownDefects()) {
        if (Has(k.name)) out += std::string(out.empty() ? "" : ",") + k.name;
    }
    return out;
}

}  // namespace hc
