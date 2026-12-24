// Planted defects for test platforms - DESIGN.md section 11, "[defects]".
//
// Each name switches on one deliberate bug, so a test platform can prove it catches it.
// All are off by default. They are switched on by [defects] enabled = a,b in config.ini or by
// the CLAIMSVC_DEFECTS environment variable (which wins when it is set, even to "").
// An unknown name is a configuration error: the service refuses to start.
#pragma once

#include <set>
#include <string>
#include <string_view>
#include <vector>

namespace hc {

inline constexpr const char* kDefectsEnvVar = "CLAIMSVC_DEFECTS";

struct DefectInfo {
    const char* name;
    const char* service;  // the service whose behaviour it changes
};

// Every defect the services know, in a fixed order.
const std::vector<DefectInfo>& KnownDefects();

class Defects {
public:
    // "a, b" -> {a, b}: comma-separated, case-insensitive, blanks ignored. Throws
    // std::invalid_argument naming the known defects for an unknown name.
    static Defects Parse(std::string_view list);

    bool Has(std::string_view name) const { return on_.find(name) != on_.end(); }
    bool empty() const { return on_.empty(); }
    std::string ToString() const;  // "a,b" in the KnownDefects() order; "" when none

private:
    std::set<std::string, std::less<>> on_;
};

}  // namespace hc
