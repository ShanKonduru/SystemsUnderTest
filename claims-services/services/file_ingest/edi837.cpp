#include "edi837.h"

#include <algorithm>
#include <charconv>
#include <map>
#include <set>

#include "util.h"

namespace hc::edi {

using x12::Issue;
using x12::Segment;

namespace {

// --- small helpers ---------------------------------------------------------------------

std::optional<long long> ParseCount(const std::string& s) {
    if (s.empty() || s.size() > 9) return std::nullopt;
    long long v = 0;
    const auto [p, ec] = std::from_chars(s.data(), s.data() + s.size(), v);
    if (ec != std::errc() || p != s.data() + s.size() || v < 0) return std::nullopt;
    return v;
}

bool SameCount(const std::string& a, long long expected) {
    const auto v = ParseCount(a);
    return v && *v == expected;
}

bool SameControl(const std::string& a, const std::string& b) {
    const auto x = ParseCount(a);
    const auto y = ParseCount(b);
    return x && y ? *x == *y : a == b;
}

std::string Quote(const std::string& s) { return "'" + s + "'"; }

// --- one claim, as collected from its CLM loop ----------------------------------------------

struct NameRef {
    std::string qualifier;  // NM108
    std::string id;         // NM109
};

struct RawClaim {
    int seq = 0;
    int segment = 0;
    std::string clm01;
    std::string clm02;
    std::string hl_level;  // "22" or "23"

    std::optional<NameRef> billing;    // NM1*85 of the parent HL 20
    std::optional<std::string> patient;  // NM1*IL NM109
    std::optional<std::string> payer;    // NM1*PR NM109

    std::optional<NameRef> rendering;  // NM1*82 in the claim (loop 2310B)
    std::optional<std::string> icd;    // HI01 with qualifier ABK
    int lines = 0;                     // LX segments
    std::vector<Segment> sv1;          // SV1 segments
    std::optional<std::pair<std::string, std::string>> claim_date;  // DTP*472 before the first LX
    std::optional<std::pair<std::string, std::string>> line_date;   // DTP*472 in the first line
};

ClaimOutcome Reject(const RawClaim& c, const char* code, std::string detail) {
    ClaimOutcome o;
    o.seq = c.seq;
    o.claim_id = c.clm01;
    o.segment = c.segment;
    o.error_code = code;
    o.error_detail = std::move(detail);
    return o;
}

bool Fits(const std::string& v, std::size_t width) { return !v.empty() && v.size() <= width; }

// The section 6.4.2 claim checks, in code order: the first failing check wins.
ClaimOutcome Evaluate(const RawClaim& c, char component, std::set<std::string>& accepted_ids) {
    // C001 required segments
    const std::optional<NameRef> provider = c.rendering ? c.rendering : c.billing;
    if (!provider) return Reject(c, "C001", "no billing provider NM1*85 (loop 2010AA)");
    if (!c.patient) return Reject(c, "C001", "no subscriber NM1*IL (loop 2010BA)");
    if (!c.payer) return Reject(c, "C001", "no payer NM1*PR (loop 2010BB)");
    if (!c.icd) return Reject(c, "C001", "no principal diagnosis HI with qualifier ABK");
    if (c.sv1.empty()) return Reject(c, "C001", "no service line SV1");
    const auto& date = c.line_date ? c.line_date : c.claim_date;
    if (!date) return Reject(c, "C001", "no service date DTP*472");

    const Segment& sv1 = c.sv1.front();
    const auto procedure = x12::Components(sv1.Elem(1), component);
    const std::string cpt = procedure.size() > 1 ? procedure[1] : "";
    const std::string icd = IcdWithDot(*c.icd);

    // C002 values that do not fit the ClaimSubmit fields (section 4.2)
    const std::string claim_id = Trim(c.clm01);
    if (!Fits(claim_id, 20)) return Reject(c, "C002", "CLM01 " + Quote(c.clm01) + " is blank or longer than 20");
    if (!Fits(*c.patient, 16)) return Reject(c, "C002", "subscriber ID " + Quote(*c.patient) + " is blank or longer than 16");
    if (provider->id.size() != 10) return Reject(c, "C002", "provider NPI " + Quote(provider->id) + " is not 10 characters");
    if (!Fits(*c.payer, 8)) return Reject(c, "C002", "payer ID " + Quote(*c.payer) + " is blank or longer than 8");
    if (!Fits(cpt, 5)) return Reject(c, "C002", "procedure code " + Quote(cpt) + " is blank or longer than 5");
    if (!Fits(icd, 8)) return Reject(c, "C002", "diagnosis " + Quote(icd) + " is blank or longer than 8");

    // C003 numbers
    const auto total = ParseCents(c.clm02);
    if (!total) return Reject(c, "C003", "CLM02 " + Quote(c.clm02) + " is not an amount");
    const auto line = ParseCents(sv1.Elem(2));
    if (!line) return Reject(c, "C003", "SV102 " + Quote(sv1.Elem(2)) + " is not an amount");
    const auto units = ParseCount(sv1.Elem(4));
    if (!units || *units < 1 || *units > 65535) {
        return Reject(c, "C003", "SV104 " + Quote(sv1.Elem(4)) + " is not a whole number from 1 to 65535");
    }

    // C004 claim total = line charge
    if (*total != *line) {
        return Reject(c, "C004", "CLM02 " + c.clm02 + " <> SV102 " + sv1.Elem(2));
    }

    // C005 one service line
    if (c.lines > 1 || c.sv1.size() > 1) {
        return Reject(c, "C005", std::to_string(std::max<std::size_t>(c.sv1.size(), static_cast<std::size_t>(c.lines))) +
                                     " service lines (only one is supported)");
    }

    // C006 a real date (only D8 dates; other formats are C007)
    if (date->first == "D8" && !IsValidYyyymmdd(date->second)) {
        return Reject(c, "C006", "DTP*472 " + Quote(date->second) + " is not a real date");
    }

    // C007 forms the subset does not support
    if (c.hl_level == "23") return Reject(c, "C007", "dependent patient loop (HL 23) is not supported");
    if (procedure.empty() || procedure[0] != "HC") {
        return Reject(c, "C007", "procedure qualifier " + Quote(procedure.empty() ? "" : procedure[0]) + " is not HC");
    }
    if (sv1.Elem(3) != "UN") return Reject(c, "C007", "unit qualifier " + Quote(sv1.Elem(3)) + " is not UN");
    if (date->first != "D8") return Reject(c, "C007", "date format " + Quote(date->first) + " is not D8");
    if (provider->qualifier != "XX") {
        return Reject(c, "C007", "provider ID qualifier " + Quote(provider->qualifier) + " is not XX (NPI)");
    }

    // C008 the same claim twice in one file: the first one is kept
    const std::string key = ToUpperAscii(claim_id);
    if (accepted_ids.contains(key)) return Reject(c, "C008", "claim " + claim_id + " appears earlier in this file");
    accepted_ids.insert(key);

    ClaimOutcome o;
    o.seq = c.seq;
    o.claim_id = c.clm01;
    o.segment = c.segment;
    ClaimFields f;
    f.claim_id = claim_id;
    f.patient_id = *c.patient;
    f.provider_npi = provider->id;
    f.payer_code = *c.payer;
    f.service_date = date->second;
    f.cpt_code = cpt;
    f.icd10_code = icd;
    f.units = static_cast<int>(*units);
    f.billed_amount_cents = *total;
    o.fields = std::move(f);
    return o;
}

// --- one transaction set (ST..SE) -----------------------------------------------------------

struct HlNode {
    std::string level;
    std::string parent;
    std::optional<NameRef> billing;  // level 20
    std::optional<std::string> patient;
    std::optional<std::string> payer;
};

class TransactionReader {
public:
    TransactionReader(const std::vector<Segment>& segs, std::size_t first, std::size_t last, char component,
                      int& claim_count, int max_claims, std::vector<RawClaim>& out)
        : segs_(segs), first_(first), last_(last), component_(component), claim_count_(claim_count),
          max_claims_(max_claims), out_(out) {}

    // Reads segments [first, last) (between ST and SE). Returns an F006 / F007 issue on failure.
    std::optional<Issue> Run() {
        if (first_ >= last_ || segs_[first_].id() != "BHT") {
            const int at = first_ < last_ ? segs_[first_].number : segs_[first_ - 1].number;
            return Issue{"F006", "the transaction set does not start with BHT", at};
        }
        for (std::size_t i = first_ + 1; i < last_; ++i) {
            const Segment& s = segs_[i];
            if (s.id() == "HL") {
                if (auto e = OnHl(s)) return e;
            } else if (s.id() == "CLM") {
                if (auto e = OnClm(s)) return e;
            } else if (claim_) {
                OnClaimSegment(s);
            } else if (s.id() == "NM1") {
                OnContextName(s);
            }
        }
        Flush();
        return std::nullopt;
    }

private:
    std::optional<Issue> OnHl(const Segment& s) {
        Flush();
        const std::string& id = s.Elem(1);
        const std::string& parent = s.Elem(2);
        const std::string& level = s.Elem(3);
        if (!SameCount(id, static_cast<long long>(nodes_.size()) + 1)) {
            return Issue{"F006", "HL01 " + Quote(id) + " should be " + std::to_string(nodes_.size() + 1), s.number};
        }
        auto parent_level = [&]() -> std::string {
            const auto it = nodes_.find(parent);
            return it == nodes_.end() ? "" : it->second.level;
        };
        if (level == "20") {
            if (!parent.empty()) return Issue{"F006", "billing provider HL " + id + " has a parent", s.number};
        } else if (level == "22") {
            if (parent_level() != "20") {
                return Issue{"F006", "subscriber HL " + id + " has no billing provider HL parent", s.number};
            }
        } else if (level == "23") {
            if (parent_level() != "22") {
                return Issue{"F006", "patient HL " + id + " has no subscriber HL parent", s.number};
            }
        } else {
            return Issue{"F006", "HL level " + Quote(level) + " is not 20, 22 or 23", s.number};
        }
        HlNode node;
        node.level = level;
        node.parent = parent;
        if (level == "23") {  // the patient's claims still bill the subscriber's payer
            const HlNode& sub = nodes_.at(parent);
            node.payer = sub.payer;
        }
        nodes_[id] = node;
        current_ = id;
        return std::nullopt;
    }

    void OnContextName(const Segment& s) {
        if (current_.empty()) return;
        HlNode& node = nodes_.at(current_);
        const std::string& entity = s.Elem(1);
        if (entity == "85" && node.level == "20") {
            node.billing = NameRef{s.Elem(8), s.Elem(9)};
        } else if (entity == "IL" && node.level == "22") {
            node.patient = s.Elem(9);
        } else if (entity == "PR" && (node.level == "22" || node.level == "23")) {
            node.payer = s.Elem(9);
        }
    }

    std::optional<Issue> OnClm(const Segment& s) {
        Flush();
        if (current_.empty()) return Issue{"F006", "CLM outside a subscriber HL", s.number};
        const HlNode& node = nodes_.at(current_);
        if (node.level != "22" && node.level != "23") {
            return Issue{"F006", "CLM under HL level " + node.level + " (expected 22)", s.number};
        }
        if (++claim_count_ > max_claims_) {
            return Issue{"F007", "more than " + std::to_string(max_claims_) + " claims in the file", s.number};
        }
        RawClaim c;
        c.seq = claim_count_;
        c.segment = s.number;
        c.clm01 = s.Elem(1);
        c.clm02 = s.Elem(2);
        c.hl_level = node.level;
        // Patient, payer and billing provider come from the HL chain above the claim.
        const HlNode* sub = &node;
        if (node.level == "23") sub = &nodes_.at(node.parent);
        c.patient = sub->patient;
        c.payer = node.payer ? node.payer : sub->payer;
        const auto bp = nodes_.find(sub->parent);
        if (bp != nodes_.end()) c.billing = bp->second.billing;
        claim_ = std::move(c);
        return std::nullopt;
    }

    void OnClaimSegment(const Segment& s) {
        RawClaim& c = *claim_;
        const std::string& id = s.id();
        if (id == "HI") {
            if (!hi_seen_) {
                hi_seen_ = true;
                const auto comp = x12::Components(s.Elem(1), component_);
                if (comp.size() > 1 && comp[0] == "ABK") c.icd = comp[1];
            }
        } else if (id == "LX") {
            ++c.lines;
        } else if (id == "SV1") {
            c.sv1.push_back(s);
        } else if (id == "DTP" && s.Elem(1) == "472") {
            auto value = std::make_pair(s.Elem(2), s.Elem(3));
            if (c.lines == 0) {
                if (!c.claim_date) c.claim_date = value;
            } else if (c.lines == 1 && !c.line_date) {
                c.line_date = value;
            }
        } else if (id == "NM1" && s.Elem(1) == "82" && c.lines == 0 && !c.rendering) {
            c.rendering = NameRef{s.Elem(8), s.Elem(9)};
        }
    }

    void Flush() {
        if (claim_) out_.push_back(std::move(*claim_));
        claim_.reset();
        hi_seen_ = false;
    }

    const std::vector<Segment>& segs_;
    std::size_t first_;
    std::size_t last_;
    char component_;
    int& claim_count_;
    int max_claims_;
    std::vector<RawClaim>& out_;

    std::map<std::string, HlNode> nodes_;
    std::string current_;
    std::optional<RawClaim> claim_;
    bool hi_seen_ = false;
};

bool IsEnvelope(const std::string& id) { return id == "ST" || id == "SE" || id == "GS" || id == "GE" || id == "IEA"; }

}  // namespace

std::optional<std::int64_t> ParseCents(std::string_view text) {
    const std::size_t dot = text.find('.');
    const std::string_view whole = text.substr(0, dot);
    const std::string_view frac = dot == std::string_view::npos ? std::string_view() : text.substr(dot + 1);
    if (whole.empty() || whole.size() > 13) return std::nullopt;
    if (dot != std::string_view::npos && (frac.empty() || frac.size() > 2)) return std::nullopt;
    for (char c : whole)
        if (c < '0' || c > '9') return std::nullopt;
    for (char c : frac)
        if (c < '0' || c > '9') return std::nullopt;
    std::int64_t cents = 0;
    for (char c : whole) cents = cents * 10 + (c - '0');
    cents *= 100;
    if (frac.size() >= 1) cents += (frac[0] - '0') * 10;
    if (frac.size() == 2) cents += frac[1] - '0';
    return cents;
}

std::string IcdWithDot(const std::string& code) {
    if (code.size() <= 3 || code.find('.') != std::string::npos) return code;
    return code.substr(0, 3) + "." + code.substr(3);
}

ReadResult Read837(std::string_view text, const ReadOptions& options) {
    ReadResult r;
    auto tok = x12::Tokenize(text);
    if (tok.error) {
        r.file_error = tok.error;
        return r;
    }
    const auto& segs = tok.interchange->segments;
    const char component = tok.interchange->delimiters.component;
    const Segment& isa = segs[0];
    r.interchange_control = isa.Elem(13);

    auto fail = [&r](const char* code, std::string detail, int segment) {
        r.file_error = Issue{code, std::move(detail), segment};
        r.claims.clear();
        return r;
    };

    std::vector<RawClaim> raw;
    int claim_count = 0;
    std::size_t i = 1;
    long long groups = 0;
    while (i < segs.size() && segs[i].id() == "GS") {
        const Segment& gs = segs[i++];
        ++groups;
        if (gs.Elem(8) != kImplementation837P) {
            return fail("F005", "GS08 " + Quote(gs.Elem(8)) + " is not " + kImplementation837P, gs.number);
        }
        long long sets = 0;
        while (i < segs.size() && segs[i].id() == "ST") {
            const std::size_t st_index = i;
            const Segment& st = segs[i++];
            ++sets;
            if (st.Elem(1) != "837" || st.Elem(3) != kImplementation837P) {
                return fail("F005", "ST " + Quote(st.Elem(1)) + " / " + Quote(st.Elem(3)) +
                                        " is not an 837 Professional " + kImplementation837P, st.number);
            }
            std::size_t j = i;
            while (j < segs.size() && !IsEnvelope(segs[j].id())) ++j;
            if (j >= segs.size() || segs[j].id() != "SE") {
                return fail("F006", "ST " + st.Elem(2) + " has no SE", st.number);
            }
            const Segment& se = segs[j];
            const long long count = static_cast<long long>(j - st_index + 1);
            if (se.Elem(2) != st.Elem(2)) {
                return fail("F004", "SE02 " + Quote(se.Elem(2)) + " <> ST02 " + Quote(st.Elem(2)), se.number);
            }
            if (!SameCount(se.Elem(1), count)) {
                return fail("F004", "SE01 says " + se.Elem(1) + " segments, the transaction set has " +
                                        std::to_string(count), se.number);
            }
            TransactionReader tr(segs, i, j, component, claim_count, options.max_claims, raw);
            if (auto e = tr.Run()) return fail(e->code.c_str(), e->detail, e->segment);
            i = j + 1;
        }
        if (i >= segs.size() || segs[i].id() != "GE") {
            const int at = i < segs.size() ? segs[i].number : gs.number;
            return fail("F006", "GS " + gs.Elem(6) + " is not closed by GE", at);
        }
        const Segment& ge = segs[i++];
        if (!SameControl(ge.Elem(2), gs.Elem(6))) {
            return fail("F003", "GE02 " + Quote(ge.Elem(2)) + " <> GS06 " + Quote(gs.Elem(6)), ge.number);
        }
        if (!SameCount(ge.Elem(1), sets)) {
            return fail("F003", "GE01 says " + ge.Elem(1) + " transaction sets, the group has " + std::to_string(sets),
                        ge.number);
        }
    }
    if (groups == 0) {
        const int at = i < segs.size() ? segs[i].number : isa.number;
        return fail("F006", "no GS functional group after ISA", at);
    }
    if (i >= segs.size() || segs[i].id() != "IEA") {
        const int at = i < segs.size() ? segs[i].number : segs.back().number;
        return fail("F006", i < segs.size() ? "segment " + segs[i].id() + " is outside an envelope" : "no IEA segment",
                    at);
    }
    const Segment& iea = segs[i];
    if (!SameControl(iea.Elem(2), isa.Elem(13))) {
        return fail("F002", "IEA02 " + Quote(iea.Elem(2)) + " <> ISA13 " + Quote(isa.Elem(13)), iea.number);
    }
    if (!SameCount(iea.Elem(1), groups)) {
        return fail("F002", "IEA01 says " + iea.Elem(1) + " groups, the interchange has " + std::to_string(groups),
                    iea.number);
    }
    if (i + 1 < segs.size()) {
        return fail("F006", "segment " + segs[i + 1].id() + " after IEA", segs[i + 1].number);
    }

    std::set<std::string> accepted;
    for (const auto& c : raw) r.claims.push_back(Evaluate(c, component, accepted));
    return r;
}

}  // namespace hc::edi
