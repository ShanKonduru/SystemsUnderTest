// Harbor Mutual Certificate Desk - JSON reader and writer.
#include "json.hpp"

#include <cmath>
#include <cstdio>

namespace json {

namespace {

const Value kNull;

struct Reader {
    const std::string& s;
    size_t i = 0;

    [[noreturn]] void fail(const char* what) const {
        throw std::runtime_error(std::string("JSON: ") + what + " at offset " + std::to_string(i));
    }
    void ws() { while (i < s.size() && (s[i] == ' ' || s[i] == '\t' || s[i] == '\r' || s[i] == '\n')) ++i; }
    bool eat(char c) { ws(); if (i < s.size() && s[i] == c) { ++i; return true; } return false; }
    void expect(char c) { if (!eat(c)) fail("unexpected character"); }

    static void utf8(std::string& out, unsigned cp) {
        if (cp < 0x80) out += static_cast<char>(cp);
        else if (cp < 0x800) { out += static_cast<char>(0xC0 | (cp >> 6)); out += static_cast<char>(0x80 | (cp & 0x3F)); }
        else if (cp < 0x10000) {
            out += static_cast<char>(0xE0 | (cp >> 12)); out += static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
            out += static_cast<char>(0x80 | (cp & 0x3F));
        } else {
            out += static_cast<char>(0xF0 | (cp >> 18)); out += static_cast<char>(0x80 | ((cp >> 12) & 0x3F));
            out += static_cast<char>(0x80 | ((cp >> 6) & 0x3F)); out += static_cast<char>(0x80 | (cp & 0x3F));
        }
    }
    unsigned hex4() {
        if (i + 4 > s.size()) fail("short \\u escape");
        unsigned v = 0;
        for (int k = 0; k < 4; ++k) {
            char c = s[i++];
            v <<= 4;
            if (c >= '0' && c <= '9') v |= c - '0';
            else if (c >= 'a' && c <= 'f') v |= c - 'a' + 10;
            else if (c >= 'A' && c <= 'F') v |= c - 'A' + 10;
            else fail("bad \\u escape");
        }
        return v;
    }
    std::string string() {
        expect('"');
        std::string out;
        while (true) {
            if (i >= s.size()) fail("unterminated string");
            char c = s[i++];
            if (c == '"') return out;
            if (c != '\\') { out += c; continue; }
            if (i >= s.size()) fail("unterminated escape");
            char e = s[i++];
            switch (e) {
                case '"': out += '"'; break;
                case '\\': out += '\\'; break;
                case '/': out += '/'; break;
                case 'b': out += '\b'; break;
                case 'f': out += '\f'; break;
                case 'n': out += '\n'; break;
                case 'r': out += '\r'; break;
                case 't': out += '\t'; break;
                case 'u': {
                    unsigned cp = hex4();
                    if (cp >= 0xD800 && cp < 0xDC00 && i + 6 <= s.size() && s[i] == '\\' && s[i + 1] == 'u') {
                        i += 2;
                        unsigned lo = hex4();
                        cp = 0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00);
                    }
                    utf8(out, cp);
                    break;
                }
                default: fail("bad escape");
            }
        }
    }
    Value value() {
        ws();
        if (i >= s.size()) fail("unexpected end");
        char c = s[i];
        if (c == '{') {
            ++i;
            Object o;
            if (eat('}')) return Value(std::move(o));
            do {
                ws();
                std::string key = string();
                expect(':');
                o.emplace_back(std::move(key), value());
            } while (eat(','));
            expect('}');
            return Value(std::move(o));
        }
        if (c == '[') {
            ++i;
            Array a;
            if (eat(']')) return Value(std::move(a));
            do { a.push_back(value()); } while (eat(','));
            expect(']');
            return Value(std::move(a));
        }
        if (c == '"') return Value(string());
        if (s.compare(i, 4, "true") == 0) { i += 4; return Value(true); }
        if (s.compare(i, 5, "false") == 0) { i += 5; return Value(false); }
        if (s.compare(i, 4, "null") == 0) { i += 4; return Value(); }
        size_t start = i;
        if (s[i] == '-') ++i;
        while (i < s.size() && (isdigit(static_cast<unsigned char>(s[i])) || s[i] == '.' || s[i] == 'e' || s[i] == 'E' || s[i] == '+' || s[i] == '-')) ++i;
        if (start == i) fail("unexpected character");
        try { return Value(std::stod(s.substr(start, i - start))); } catch (...) { fail("bad number"); }
    }
};

void write(std::string& out, const Value& v, int indent, int depth) {
    auto newline = [&](int d) { if (indent) { out += '\n'; out.append(static_cast<size_t>(d * indent), ' '); } };
    if (v.is_null()) out += "null";
    else if (auto b = std::get_if<bool>(&v.v)) out += *b ? "true" : "false";
    else if (auto d = std::get_if<double>(&v.v)) {
        char buf[64];
        if (std::floor(*d) == *d && std::fabs(*d) < 1e15) snprintf(buf, sizeof buf, "%.0f", *d);
        else snprintf(buf, sizeof buf, "%.2f", *d);    // money: the only fractions the record holds
        out += buf;
    } else if (v.is_string()) out += quote(v.str());
    else if (v.is_array()) {
        const Array& a = v.arr();
        if (a.empty()) { out += "[]"; return; }
        bool flat = true;
        for (const Value& e : a) flat = flat && !e.is_array() && !e.is_object();
        out += '[';
        for (size_t k = 0; k < a.size(); ++k) {
            if (k) out += flat ? ", " : ",";
            if (!flat) newline(depth + 1);
            write(out, a[k], indent, depth + 1);
        }
        if (!flat) newline(depth);
        out += ']';
    } else {
        const Object& o = v.obj();
        if (o.empty()) { out += "{}"; return; }
        out += '{';
        for (size_t k = 0; k < o.size(); ++k) {
            if (k) out += ',';
            newline(depth + 1);
            out += quote(o[k].first);
            out += indent ? ": " : ":";
            write(out, o[k].second, indent, depth + 1);
        }
        newline(depth);
        out += '}';
    }
}

}  // namespace

const std::string& Value::str() const {
    if (!is_string()) throw std::runtime_error("JSON: not a string");
    return std::get<std::string>(v);
}
double Value::num() const {
    if (auto d = std::get_if<double>(&v)) return *d;
    throw std::runtime_error("JSON: not a number");
}
bool Value::boolean() const {
    if (auto b = std::get_if<bool>(&v)) return *b;
    throw std::runtime_error("JSON: not a boolean");
}
const Array& Value::arr() const {
    if (!is_array()) throw std::runtime_error("JSON: not an array");
    return *std::get<std::shared_ptr<Array>>(v);
}
Array& Value::arr() {
    if (!is_array()) throw std::runtime_error("JSON: not an array");
    return *std::get<std::shared_ptr<Array>>(v);
}
const Object& Value::obj() const {
    if (!is_object()) throw std::runtime_error("JSON: not an object");
    return *std::get<std::shared_ptr<Object>>(v);
}
Object& Value::obj() {
    if (!is_object()) throw std::runtime_error("JSON: not an object");
    return *std::get<std::shared_ptr<Object>>(v);
}
const Value& Value::get(const std::string& key) const {
    if (!is_object()) return kNull;
    for (const auto& kv : obj()) if (kv.first == key) return kv.second;
    return kNull;
}
bool Value::has(const std::string& key) const {
    if (!is_object()) return false;
    for (const auto& kv : obj()) if (kv.first == key) return true;
    return false;
}
std::string Value::str_or(const std::string& key, const std::string& fallback) const {
    const Value& x = get(key);
    return x.is_string() ? x.str() : fallback;
}
double Value::num_or(const std::string& key, double fallback) const {
    const Value& x = get(key);
    if (auto d = std::get_if<double>(&x.v)) return *d;
    return fallback;
}
bool Value::bool_or(const std::string& key, bool fallback) const {
    const Value& x = get(key);
    if (auto b = std::get_if<bool>(&x.v)) return *b;
    return fallback;
}

Value parse(const std::string& text) {
    Reader r{text};
    Value v = r.value();
    r.ws();
    if (r.i != text.size()) r.fail("trailing characters");
    return v;
}

std::string quote(const std::string& s) {
    std::string out = "\"";
    for (unsigned char c : s) {
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (c < 0x20) { char buf[8]; snprintf(buf, sizeof buf, "\\u%04x", c); out += buf; }
                else out += static_cast<char>(c);
        }
    }
    return out + "\"";
}

std::string dump(const Value& value, int indent) {
    std::string out;
    write(out, value, indent, 0);
    return out;
}

}  // namespace json
