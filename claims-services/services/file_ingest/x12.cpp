#include "x12.h"

#include <cstdio>

namespace hc::x12 {

namespace {

const std::string kEmpty;

std::vector<std::string> Split(std::string_view s, char sep) {
    std::vector<std::string> out;
    std::size_t start = 0;
    while (true) {
        const std::size_t pos = s.find(sep, start);
        if (pos == std::string_view::npos) {
            out.emplace_back(s.substr(start));
            return out;
        }
        out.emplace_back(s.substr(start, pos - start));
        start = pos + 1;
    }
}

bool IsCrLf(char c) { return c == '\r' || c == '\n'; }

std::string_view StripCrLf(std::string_view s) {
    while (!s.empty() && IsCrLf(s.front())) s.remove_prefix(1);
    while (!s.empty() && IsCrLf(s.back())) s.remove_suffix(1);
    return s;
}

bool ValidSegmentId(const std::string& id) {
    if (id.size() < 2 || id.size() > 3) return false;
    for (char c : id) {
        if (!((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9'))) return false;
    }
    return true;
}

Issue Fail(const char* code, std::string detail, int segment = 0) { return Issue{code, std::move(detail), segment}; }

}  // namespace

const std::string& Segment::Elem(std::size_t n) const { return n < elements.size() ? elements[n] : kEmpty; }

std::vector<std::string> Components(const std::string& element, char component_separator) {
    return Split(element, component_separator);
}

TokenizeResult Tokenize(std::string_view text) {
    TokenizeResult r;
    if (text.empty()) {
        r.error = Fail("F001", "the file is empty");
        return r;
    }
    if (text.substr(0, 3) != "ISA") {
        r.error = Fail("F001", "the file does not start with an ISA segment");
        return r;
    }
    if (text.size() < kIsaLength) {
        r.error = Fail("F001", "the file is shorter than an ISA segment (106 characters)", 1);
        return r;
    }

    for (std::size_t i = 0; i < text.size(); ++i) {
        const auto c = static_cast<unsigned char>(text[i]);
        if (IsCrLf(static_cast<char>(c))) continue;
        if (c < 0x20 || c > 0x7E) {
            char buf[96];
            std::snprintf(buf, sizeof buf, "byte 0x%02x at offset %zu is not printable ASCII", c, i);
            r.error = Fail("F008", buf);
            return r;
        }
    }

    Delimiters d;
    d.element = text[3];
    d.segment = text[kIsaLength - 1];
    const auto isa = Split(text.substr(0, kIsaLength - 1), d.element);
    if (isa.size() != 17) {
        r.error = Fail("F001", "the ISA segment has " + std::to_string(isa.size() - 1) +
                                   " elements instead of 16 (it must be exactly 106 characters)", 1);
        return r;
    }
    for (int i = 0; i < 16; ++i) {
        if (isa[static_cast<std::size_t>(i) + 1].size() != static_cast<std::size_t>(kIsaWidths[i])) {
            char buf[96];
            std::snprintf(buf, sizeof buf, "ISA%02d is %zu characters wide instead of %d", i + 1,
                          isa[static_cast<std::size_t>(i) + 1].size(), kIsaWidths[i]);
            r.error = Fail("F001", buf, 1);
            return r;
        }
    }
    d.repetition = isa[11][0];
    d.component = isa[16][0];
    const char all[] = {d.element, d.component, d.repetition, d.segment};
    for (int i = 0; i < 4; ++i) {
        for (int j = i + 1; j < 4; ++j) {
            if (all[i] == all[j]) {
                r.error = Fail("F001", std::string("the ISA delimiters are not distinct ('") + all[i] + "' twice)", 1);
                return r;
            }
        }
        if ((all[i] >= 'A' && all[i] <= 'Z') || (all[i] >= '0' && all[i] <= '9') || all[i] == ' ') {
            r.error = Fail("F001", std::string("'") + all[i] + "' cannot be an X12 delimiter", 1);
            return r;
        }
    }

    Interchange ic;
    ic.delimiters = d;
    int number = 0;
    for (const auto& piece : Split(text, d.segment)) {
        const auto body = StripCrLf(piece);
        if (body.empty()) continue;
        Segment seg;
        seg.number = ++number;
        seg.elements = Split(body, d.element);
        if (!ValidSegmentId(seg.id())) {
            r.error = Fail("F006", "'" + seg.id().substr(0, 20) + "' is not a segment ID", seg.number);
            return r;
        }
        ic.segments.push_back(std::move(seg));
    }
    r.interchange = std::move(ic);
    return r;
}

}  // namespace hc::x12
