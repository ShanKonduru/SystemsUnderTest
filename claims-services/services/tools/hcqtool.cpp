// hcqtool - send, receive and inspect Harbor MSMQ messages from the command line.
//
// Proves the step 2 exit criterion ("a small console tool can send and receive a
// raw message on a test queue") and is used by the cross-language tests.
// Every command that reads a message prints one JSON object on stdout.
#include <windows.h>

#include <cstdio>
#include <iostream>
#include <map>
#include <string>
#include <vector>

#include "defects.h"
#include "messages.h"
#include "msmq.h"
#include "util.h"

using namespace hc;

namespace {

int Usage() {
    std::cerr <<
        "Usage:\n"
        "  hcqtool send-sample <queue> [--type 1|2|3|4] [--claim CLM-000123] [--correlation <guid>]\n"
        "  hcqtool send-hex    <queue> <hex-bytes> [--label <text>] [--app <n>] [--correlation <guid>]\n"
        "  hcqtool receive     <queue> [--timeout <ms>]\n"
        "  hcqtool peek        <queue> [--timeout <ms>]\n"
        "  hcqtool create      <queue> [--nontx]\n"
        "  hcqtool delete      <queue>\n"
        "  hcqtool purge       <queue>\n"
        "  hcqtool exists      <queue>\n"
        "  hcqtool defects                     the planted defects the services know (JSON)\n"
        "Queues are path names, e.g. .\\private$\\harbor.claims.intake\n";
    return 2;
}

std::string JsonEscape(const std::string& s) {
    std::string out;
    for (const char c : s) {
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (static_cast<unsigned char>(c) < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof(buf), "\\u%04x", c);
                    out += buf;
                } else {
                    out += c;
                }
        }
    }
    return out;
}

std::string Q(const std::string& s) { return "\"" + JsonEscape(s) + "\""; }

std::string Compact(std::span<const std::uint8_t> b) {
    std::string hex = HexBytes(b);
    std::string out;
    for (char c : hex) {
        if (c != ' ') out += c;
    }
    return out;
}

std::vector<std::uint8_t> ParseHex(const std::string& text) {
    std::string digits;
    for (char c : text) {
        if (c != ' ' && c != ':' && c != '-') digits += c;
    }
    if (digits.size() % 2) throw std::invalid_argument("hex string has an odd number of digits");
    std::vector<std::uint8_t> out;
    for (std::size_t i = 0; i < digits.size(); i += 2) {
        out.push_back(static_cast<std::uint8_t>(std::stoul(digits.substr(i, 2), nullptr, 16)));
    }
    return out;
}

// Options after the positional arguments: --name value or --flag.
std::map<std::string, std::string> Options(const std::vector<std::string>& args, std::size_t first) {
    std::map<std::string, std::string> out;
    for (std::size_t i = first; i < args.size(); ++i) {
        if (args[i].rfind("--", 0) != 0) throw std::invalid_argument("unexpected argument " + args[i]);
        const std::string name = args[i].substr(2);
        if (name == "nontx") {
            out[name] = "1";
        } else {
            if (i + 1 >= args.size()) throw std::invalid_argument("--" + name + " needs a value");
            out[name] = args[++i];
        }
    }
    return out;
}

std::string DecodedJson(const std::vector<std::uint8_t>& body) {
    if (body.size() < sizeof(msg::MsgHeader)) return "null";
    const msg::MsgHeader h = msg::ReadHeader(body);
    std::string j = "{\"magic\":" + std::to_string(h.magic) + ",\"version\":" + std::to_string(h.version) +
                    ",\"msg_type\":" + std::to_string(h.msg_type) + ",\"body_length\":" +
                    std::to_string(h.body_length) + ",\"correlation_id\":" + Q(msg::GetField(h.correlation_id)) +
                    ",\"created_utc\":" + std::to_string(h.created_utc);
    const auto env = msg::CheckEnvelope(body, static_cast<msg::MsgType>(h.msg_type));
    j += ",\"envelope\":" + Q(msg::ToString(env));
    if (env == msg::EnvelopeError::Ok && (h.msg_type == 1 || h.msg_type == 2 || h.msg_type == 3)) {
        const auto c = msg::DecodeBody<msg::ClaimBody>(body);
        j += ",\"claim_id\":" + Q(msg::GetField(c.claim_id)) + ",\"patient_id\":" + Q(msg::GetField(c.patient_id)) +
             ",\"cpt_code\":" + Q(msg::GetField(c.cpt_code)) + ",\"units\":" + std::to_string(c.units) +
             ",\"billed_amount_cents\":" + std::to_string(c.billed_amount_cents);
    } else if (env == msg::EnvelopeError::Ok && h.msg_type == 4) {
        const auto r = msg::DecodeBody<msg::ClaimResultBody>(body);
        j += ",\"claim_id\":" + Q(msg::GetField(r.claim_id)) + ",\"status\":" + Q(msg::GetField(r.status)) +
             ",\"paid_cents\":" + std::to_string(r.paid_cents);
    }
    return j + "}";
}

void PrintMessage(const ReceivedMessage& m) {
    std::cout << "{\"label\":" << Q(m.label) << ",\"id\":" << Q(m.IdText())
              << ",\"correlation_id\":" << Q(msg::CorrelationIdFromMsmq(m.correlation_id))
              << ",\"correlation_hex\":" << Q(Compact(m.correlation_id)) << ",\"app_specific\":" << m.app_specific
              << ",\"body_type\":" << m.body_type << ",\"size\":" << m.body.size()
              << ",\"body_hex\":" << Q(Compact(m.body)) << ",\"decoded\":" << DecodedJson(m.body) << "}\n";
}

std::vector<std::uint8_t> SampleMessage(int type, const std::string& claim_id, const std::string& correlation) {
    const auto mt = static_cast<msg::MsgType>(type);
    const auto header = msg::MakeHeader(mt, correlation, NowUtcMs());
    // Section 10.1 worked example.
    msg::ClaimBody c{};
    msg::SetField(c.claim_id, claim_id);
    msg::SetField(c.patient_id, "P-1001");
    msg::SetField(c.provider_npi, "1234567893");
    msg::SetField(c.payer_code, "PAYER-A");
    msg::SetField(c.service_date, "20261105");
    msg::SetField(c.cpt_code, "99213");
    msg::SetField(c.icd10_code, "J06.9");
    c.units = 1;
    c.billed_amount_cents = 15000;
    switch (mt) {
        case msg::MsgType::ClaimSubmit:
        case msg::MsgType::ClaimReceived:
            return msg::Encode(header, c);
        case msg::MsgType::ClaimValidated: {
            msg::ClaimValidatedBody v{};
            v.claim = c;
            msg::SetField(v.plan_code, "PA-PPO");
            v.coinsurance_bps = 2000;
            v.copay_cents = 2500;
            return msg::Encode(header, v);
        }
        case msg::MsgType::ClaimResult: {
            msg::ClaimResultBody r{};
            msg::SetField(r.claim_id, claim_id);
            msg::SetField(r.status, "ADJUDICATED");
            r.allowed_cents = 12000;
            r.paid_cents = 3600;
            r.patient_resp_cents = 8400;
            r.processed_utc = NowUtcMs();
            return msg::Encode(header, r);
        }
    }
    throw std::invalid_argument("--type must be 1, 2, 3 or 4");
}

const char* LabelFor(int type) {
    switch (type) {
        case 1: return "ClaimSubmit";
        case 2: return "ClaimReceived";
        case 3: return "ClaimValidated";
        case 4: return "ClaimResult:ADJUDICATED";
        default: return "Unknown";
    }
}

int Run(const std::vector<std::string>& args) {
    if (args.size() == 1 && args[0] == "defects") {
        std::cout << "[";
        bool first = true;
        for (const auto& d : KnownDefects()) {
            std::cout << (first ? "" : ",") << "{\"name\":" << Q(d.name) << ",\"service\":" << Q(d.service) << "}";
            first = false;
        }
        std::cout << "]\n";
        return 0;
    }
    if (args.size() < 2) return Usage();
    const std::string& cmd = args[0];
    const std::string& queue = args[1];

    if (cmd == "send-sample") {
        const auto o = Options(args, 2);
        const int type = o.count("type") ? std::stoi(o.at("type")) : 1;
        const std::string claim = o.count("claim") ? o.at("claim") : "CLM-000123";
        const std::string corr = o.count("correlation") ? o.at("correlation") : NewGuidString();
        const auto body = SampleMessage(type, claim, corr);
        auto q = MsmqQueue::Open(queue, QueueAccess::Send);
        q.Send({body, LabelFor(type), msg::CorrelationIdToMsmq(corr), static_cast<std::uint32_t>(type)});
        std::cout << "{\"sent\":true,\"correlation_id\":" << Q(corr) << ",\"size\":" << body.size()
                  << ",\"body_hex\":" << Q(Compact(body)) << "}\n";
        return 0;
    }
    if (cmd == "send-hex") {
        if (args.size() < 3) return Usage();
        const auto body = ParseHex(args[2]);
        const auto o = Options(args, 3);
        OutgoingMessage m{body, o.count("label") ? o.at("label") : "raw", {}, 0};
        if (o.count("app")) m.app_specific = static_cast<std::uint32_t>(std::stoul(o.at("app")));
        if (o.count("correlation")) m.correlation_id = msg::CorrelationIdToMsmq(o.at("correlation"));
        auto q = MsmqQueue::Open(queue, QueueAccess::Send);
        q.Send(m);
        std::cout << "{\"sent\":true,\"size\":" << body.size() << "}\n";
        return 0;
    }
    if (cmd == "receive" || cmd == "peek") {
        const auto o = Options(args, 2);
        const auto timeout = static_cast<std::uint32_t>(o.count("timeout") ? std::stoul(o.at("timeout")) : 1000);
        auto q = MsmqQueue::Open(queue, cmd == "receive" ? QueueAccess::Receive : QueueAccess::Peek);
        const auto m = cmd == "receive" ? q.Receive(timeout) : q.Peek(timeout);
        if (!m) {
            std::cout << "null\n";
            return 3;  // timeout
        }
        PrintMessage(*m);
        return 0;
    }
    if (cmd == "create") {
        const auto o = Options(args, 2);
        MsmqQueue::Create(queue, o.count("nontx") == 0);
        std::cout << "{\"created\":" << Q(queue) << "}\n";
        return 0;
    }
    if (cmd == "delete") {
        MsmqQueue::Delete(queue);
        std::cout << "{\"deleted\":" << Q(queue) << "}\n";
        return 0;
    }
    if (cmd == "purge") {
        std::cout << "{\"purged\":" << MsmqQueue::Purge(queue) << "}\n";
        return 0;
    }
    if (cmd == "exists") {
        const bool e = MsmqQueue::Exists(queue);
        std::cout << (e ? "true" : "false") << "\n";
        return e ? 0 : 1;
    }
    return Usage();
}

}  // namespace

int wmain(int argc, wchar_t** argv) {
    std::vector<std::string> args;
    for (int i = 1; i < argc; ++i) args.push_back(WideToUtf8(argv[i]));
    try {
        return Run(args);
    } catch (const std::exception& e) {
        std::cerr << "hcqtool: " << e.what() << "\n";
        return 1;
    }
}
