// Harbor Mutual Certificate Desk - a small JSON value, reader and writer (UTF-8). Enough for the record
// (data\certdesk.json), the release rules (releases.json) and the locator map; no third-party code.
#pragma once

#include <map>
#include <memory>
#include <stdexcept>
#include <string>
#include <variant>
#include <vector>

namespace json {

struct Value;
using Array = std::vector<Value>;
using Object = std::vector<std::pair<std::string, Value>>;   // keeps the order keys were written in

struct Value {
    std::variant<std::nullptr_t, bool, double, std::string, std::shared_ptr<Array>, std::shared_ptr<Object>> v;

    Value() : v(nullptr) {}
    Value(std::nullptr_t) : v(nullptr) {}
    Value(bool b) : v(b) {}
    Value(int n) : v(static_cast<double>(n)) {}
    Value(long long n) : v(static_cast<double>(n)) {}
    Value(double d) : v(d) {}
    Value(const char* s) : v(std::string(s)) {}
    Value(std::string s) : v(std::move(s)) {}
    Value(Array a) : v(std::make_shared<Array>(std::move(a))) {}
    Value(Object o) : v(std::make_shared<Object>(std::move(o))) {}

    bool is_null() const { return std::holds_alternative<std::nullptr_t>(v); }
    bool is_object() const { return std::holds_alternative<std::shared_ptr<Object>>(v); }
    bool is_array() const { return std::holds_alternative<std::shared_ptr<Array>>(v); }
    bool is_string() const { return std::holds_alternative<std::string>(v); }

    const std::string& str() const;
    double num() const;
    bool boolean() const;
    const Array& arr() const;
    Array& arr();
    const Object& obj() const;
    Object& obj();

    // Object access: get() returns a null value for a missing key.
    const Value& get(const std::string& key) const;
    bool has(const std::string& key) const;
    std::string str_or(const std::string& key, const std::string& fallback) const;
    double num_or(const std::string& key, double fallback) const;
    bool bool_or(const std::string& key, bool fallback) const;
};

Value parse(const std::string& text);                    // throws std::runtime_error
std::string dump(const Value& value, int indent = 2);    // pretty-printed, keys in insertion order
std::string quote(const std::string& s);

}  // namespace json
