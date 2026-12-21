#include "ack.h"

#include <cstdio>

namespace hc::ack {

std::string JsonString(const std::string& s) {
    std::string out = "\"";
    for (unsigned char c : s) {
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (c < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof buf, "\\u%04x", c);
                    out += buf;
                } else {
                    out += static_cast<char>(c);
                }
        }
    }
    return out + "\"";
}

namespace {

std::string Opt(const std::optional<std::string>& v) { return v ? JsonString(*v) : "null"; }
std::string Opt(const std::optional<std::int64_t>& v) { return v ? std::to_string(*v) : "null"; }

}  // namespace

std::string BuildJson(const IngestFile& f, const std::vector<IngestClaim>& claims) {
    std::string j = "{\n";
    j += "  \"file\": " + JsonString(f.stored_name) + ",\n";
    j += "  \"original_name\": " + JsonString(f.original_name) + ",\n";
    j += "  \"sha256\": " + JsonString(f.sha256) + ",\n";
    j += "  \"status\": " + JsonString(f.status) + ",\n";
    j += "  \"interchange_control\": " + Opt(f.interchange_control) + ",\n";
    j += "  \"received_utc\": " + std::to_string(f.received_utc) + ",\n";
    j += "  \"completed_utc\": " + Opt(f.completed_utc) + ",\n";
    j += "  \"file_errors\": [";
    if (f.error_code) {
        j += "\n    {\"code\": " + JsonString(*f.error_code) + ", \"detail\": " + Opt(f.detail) + "}\n  ";
    }
    j += "],\n";
    if (!f.error_code && f.detail) j += "  \"detail\": " + JsonString(*f.detail) + ",\n";
    j += "  \"claims_total\": " + std::to_string(f.claims_total) + ",\n";
    j += "  \"claims_sent\": " + std::to_string(f.claims_sent) + ",\n";
    j += "  \"claims_rejected\": " + std::to_string(f.claims_rejected) + ",\n";

    std::string sent, rejected;
    for (const auto& c : claims) {
        if (c.outcome == ingest_outcome::kSent) {
            sent += sent.empty() ? "\n" : ",\n";
            sent += "    {\"seq\": " + std::to_string(c.seq) + ", \"claim_id\": " + JsonString(c.claim_id) +
                    ", \"correlation_id\": " + Opt(c.correlation_id) + "}";
        } else {
            rejected += rejected.empty() ? "\n" : ",\n";
            rejected += "    {\"seq\": " + std::to_string(c.seq) + ", \"claim_id\": " + JsonString(c.claim_id) +
                        ", \"code\": " + Opt(c.error_code) + ", \"detail\": " + Opt(c.detail) +
                        ", \"segment\": " + Opt(c.segment_no) + "}";
        }
    }
    j += "  \"sent\": [" + sent + (sent.empty() ? "" : "\n  ") + "],\n";
    j += "  \"rejected\": [" + rejected + (rejected.empty() ? "" : "\n  ") + "]\n";
    j += "}\n";
    return j;
}

}  // namespace hc::ack
