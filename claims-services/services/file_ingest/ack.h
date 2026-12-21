// The acknowledgment file <stored name>.ack.json - DESIGN.md section 6.4.3.
//
// Built only from the database rows, so an ack rewritten after a crash is identical
// to the one the first run would have written.
#pragma once

#include <string>
#include <vector>

#include "claim_store.h"

namespace hc::ack {

std::string BuildJson(const IngestFile& file, const std::vector<IngestClaim>& claims);

// JSON string literal with quotes, escaping ", \ and control characters.
std::string JsonString(const std::string& s);

}  // namespace hc::ack
