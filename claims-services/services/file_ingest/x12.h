// X12 tokenizer - DESIGN.md section 6.4.1.
//
// The delimiters come from the fixed-width ISA segment (106 characters):
//   element separator   = character 4 (right after "ISA")
//   repetition separator = ISA11
//   component separator = ISA16
//   segment terminator  = the character after ISA16
// CR and LF around segments are ignored, so one-line and one-segment-per-line files both work.
#pragma once

#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace hc::x12 {

// A file-level problem: code F001..F009 (section 6.4.2), a readable detail, and the
// 1-based segment it was found at (0 when it is about the file as a whole).
struct Issue {
    std::string code;
    std::string detail;
    int segment = 0;
};

struct Delimiters {
    char element = '*';
    char component = ':';
    char repetition = '^';
    char segment = '~';
};

struct Segment {
    int number = 0;                     // 1-based position in the file (ISA = 1)
    std::vector<std::string> elements;  // [0] = segment ID, so [n] is the X12 element number n

    const std::string& id() const { return elements.front(); }
    // Element n (1-based, X12 numbering); empty when the segment is shorter.
    const std::string& Elem(std::size_t n) const;
};

struct Interchange {
    Delimiters delimiters;
    std::vector<Segment> segments;  // ISA first
};

struct TokenizeResult {
    std::optional<Interchange> interchange;  // set when error is not
    std::optional<Issue> error;              // F001 or F008
};

// Splits a whole file into segments. Checks only what tokenizing needs:
//   F001  empty, does not start with ISA, ISA not 106 characters / wrong field widths,
//         delimiters that are not distinct
//   F008  a byte outside printable ASCII other than CR / LF
//   F006  a segment ID that is not 2-3 upper-case letters or digits
TokenizeResult Tokenize(std::string_view text);

// Splits a composite element into its components ("HC:99213" -> {"HC", "99213"}).
std::vector<std::string> Components(const std::string& element, char component_separator);

// ISA field widths ISA01..ISA16 (X12 5010).
inline constexpr int kIsaWidths[16] = {2, 10, 2, 10, 2, 15, 2, 15, 6, 4, 1, 5, 9, 1, 1, 1};
inline constexpr std::size_t kIsaLength = 106;  // including the segment terminator

}  // namespace hc::x12
