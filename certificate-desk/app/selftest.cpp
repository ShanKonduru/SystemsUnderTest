// Harbor Mutual Certificate Desk - certdesk-cli.exe --self-test: the rules, the record, options, every UI release
// rule and the defects that live in the rules. Exit code 0 = every check passed. Needs no display.
#include "selftest.hpp"

#include <windows.h>

#include <cstdio>
#include <functional>
#include <set>

#include "domain.hpp"
#include "releases.hpp"

namespace cd {

namespace {

struct Fail : std::runtime_error { using std::runtime_error::runtime_error; };

void ok(bool condition, const std::string& what) { if (!condition) throw Fail(what); }
void eq(const std::string& a, const std::string& b, const std::string& what) {
    if (a != b) throw Fail(what + ": expected \"" + b + "\", got \"" + a + "\"");
}

std::wstring temp_dir() {
    wchar_t base[MAX_PATH];
    GetTempPathW(MAX_PATH, base);
    static int n = 0;
    std::wstring dir = std::wstring(base) + L"certdesk-selftest-" + std::to_wstring(GetCurrentProcessId()) + L"-" + std::to_wstring(++n);
    CreateDirectoryW(dir.c_str(), nullptr);
    return dir;
}

CertificateRequest good() {
    CertificateRequest r;
    r.holder = "City of Springfield"; r.address = "100 Main Street"; r.city = "Springfield"; r.state = "IL";
    r.zip = "62701"; r.effective = "2026-11-03"; r.email = "permits@springfield.example";
    return r;
}

std::string refusal(const std::function<void()>& fn) {
    try { fn(); } catch (const std::exception& e) { return e.what(); }
    return "";
}

template <class F> void with_defects(std::vector<std::string> names, F fn) {
    set_defects(names);
    try { fn(); } catch (...) { set_defects({}); throw; }
    set_defects({});
}

}  // namespace

int self_test(const std::wstring& app_dir) {
    const std::string today = "2026-11-03";
    const auto policies = seed_policies();
    auto P = [&](const char* n) { for (const auto& p : policies) if (p.number == n) return p; throw Fail("no policy"); };
    std::vector<std::pair<std::string, std::function<void()>>> checks = {
        {"fees: additional insured 50.00, waiver 25.00, mail 10.00", [&] {
            CertificateRequest r = good();
            ok(fee(r) == 0, "a plain emailed certificate is free");
            r.additional_insured = true; r.waiver = true; r.mail = true;
            eq(money(fee(r)), "85.00", "all three");
            eq(money(1234567.5), "1,234,567.50", "money");
        }},
        {"a good request is accepted", [&] { eq(validate_certificate(P("HMB-3001"), good(), today), "", "HMB-3001"); }},
        {"only active policies", [&] {
            eq(validate_certificate(P("HMB-3005"), good(), today), "Only active policies can have certificates.", "Expired");
            eq(validate_certificate(P("HMB-3006"), good(), today), "Only active policies can have certificates.", "Cancelled");
        }},
        {"validation and its boundaries", [&] {
            CertificateRequest r = good();
            r.holder = std::string(60, 'x'); eq(validate_certificate(P("HMB-3001"), r, today), "", "60 characters");
            r.holder = std::string(61, 'x'); eq(validate_certificate(P("HMB-3001"), r, today), "The certificate holder is longer than 60 characters.", "61");
            r.holder.clear(); for (int k = 0; k < 60; ++k) r.holder += "\xC3\xA9";   // 60 x "e acute", 120 bytes
            eq(validate_certificate(P("HMB-3001"), r, today), "", "60 accented characters");
            r = good(); r.zip = "6270"; eq(validate_certificate(P("HMB-3001"), r, today), "The ZIP code must be 5 digits.", "4 digits");
            r = good(); r.zip = "6270a"; eq(validate_certificate(P("HMB-3001"), r, today), "The ZIP code must be 5 digits.", "letters");
            r = good(); r.state = ""; eq(validate_certificate(P("HMB-3001"), r, today), "Choose the holder's state.", "state");
            r = good(); r.effective = "2026-11-02"; eq(validate_certificate(P("HMB-3001"), r, today), "The certificate can't start before today.", "yesterday");
            r = good(); r.effective = "2026-12-31"; eq(validate_certificate(P("HMB-3001"), r, today), "", "on the expiry date");
            r = good(); r.effective = "2027-01-01";
            eq(validate_certificate(P("HMB-3001"), r, today), "The certificate can't start after the policy expires (2026-12-31).", "after expiry");
            r = good(); r.email = "nobody"; eq(validate_certificate(P("HMB-3001"), r, today), "Enter a valid email address.", "email");
            r.mail = true; eq(validate_certificate(P("HMB-3001"), r, today), "", "mail needs no email");
            r = good(); r.additional_insured = true;
            eq(validate_certificate(P("HMB-3003"), r, today), "Additional insured is not available for Workers Comp.", "AI on WC");
            ok(additional_insured_allowed(P("HMB-3002")) && !additional_insured_allowed(P("HMB-3004")), "AI lines");
        }},
        {"the record: issue, number, void, reload, reset", [&] {
            std::wstring dir = temp_dir();
            Store s = Store::open(dir, today, true);
            CertificateRequest r = good(); r.waiver = true;
            Certificate c = s.issue("tester", "HMB-3001", r);
            eq(c.number, "COI-3001-002", "number");
            eq(money(c.fee), "25.00", "fee");
            eq(std::to_string(s.issued_count("HMB-3001")), "2", "issued count");
            s.void_cert("tester", "COI-3001-001");
            eq(refusal([&] { s.void_cert("tester", "COI-3001-001"); }), "Certificate COI-3001-001 is already Voided.", "twice");
            Store again = Store::open(dir, today, false);
            eq(again.certificates.back().number, "COI-3001-002", "reloaded");
            eq(again.certificates[0].status, "Voided", "void kept");
            eq(again.activity.arr().back().str_or("kind", ""), "certificate_voided", "activity");
            eq(std::to_string(Store::open(dir, today, true).certificates.size()), "2", "reset reseeds");
        }},
        {"CSV quotes commas and quotes", [&] {
            Store s = Store::open(temp_dir(), today, true);
            std::string csv = to_csv(s.certificates, s);
            ok(csv.find("\"Okafor & Sons, LLC\"") != std::string::npos, csv);
        }},
        {"options: values, variables and refusals", [&] {
            Options o = parse_options({L"--release", L"v3", L"--release-seed=7", L"--drift", L"5", L"--reset"}, app_dir);
            ok(o.release == "v3" && o.release_seed && *o.release_seed == 7 && o.drift == 5 && o.reset, "parsed");
            for (auto bad : std::vector<std::vector<std::wstring>>{{L"--release", L"v9"}, {L"--drift", L"1"}, {L"--today", L"2026-02-30"},
                                                                 {L"--defects", L"nope"}, {L"--bogus"}, {L"--data"}}) {
                ok(!refusal([&] { parse_options(bad, app_dir); }).empty(), "refused: " + narrow(bad[0]));
            }
        }},
        {"every release rule names something that exists", [&] {
            json::Value rules = Release::load_rules(app_dir + L"\\releases.json");
            std::set<std::string> texts, labels, keys;
            for (const auto& c : kControls) { keys.insert(c.key); (c.kind == Kind::Label ? labels : texts).insert(c.text); }
            for (const auto& w : kWindows) texts.insert(w.title);
            for (const auto& m : kMenu) for (const char* item : m.second) texts.insert(item);
            for (const auto& r : rules.get("releases").arr()) {
                std::string n = r.str();
                if (rules.get("text").get(n).is_object())
                    for (const auto& kv : rules.get("text").get(n).obj()) ok(texts.count(kv.first) > 0, n + " text rule names no text: " + kv.first);
                if (rules.get("labels").get(n).is_object())
                    for (const auto& kv : rules.get("labels").get(n).obj()) ok(labels.count(kv.first) > 0, n + " label rule names no label: " + kv.first);
                if (rules.get("swaps").get(n).is_array())
                    for (const auto& pair : rules.get("swaps").get(n).arr()) for (const auto& k : pair.arr()) ok(keys.count(k.str()) > 0, n + " swap names no control: " + k.str());
                if (rules.get("hyperlinks").get(n).is_object())
                    for (const auto& kv : rules.get("hyperlinks").get(n).obj()) ok(keys.count(kv.first) > 0, n + " hyperlink names no control: " + kv.first);
            }
        }},
        {"control IDs: v2 renumbers every control, v3 is random per seed and repeatable", [&] {
            json::Value rules = Release::load_rules(app_dir + L"\\releases.json");
            Release v1(rules, "v1", 1), v2(rules, "v2", 1), v3a(rules, "v3", 7), v3b(rules, "v3", 7), v3c(rules, "v3", 8), d(rules, "v1", 7, 1);
            std::set<int> seen;
            for (const auto& c : kControls) {
                if (c.id < 0) continue;
                ok(v1.id(c.key) == c.id, "v1 keeps the authored ID");
                ok(v2.id(c.key) != c.id && seen.insert(v2.id(c.key)).second, std::string("v2 renumbers ") + c.key);
                ok(v3a.id(c.key) == v3b.id(c.key), "same seed, same ID");
                ok(v2.key_of(v2.id(c.key)) == c.key, "key_of");
            }
            ok(v3a.id("txtZip") != v3c.id("txtZip"), "another seed, another ID");
            ok(d.id("txtZip") != 1206 && d.scheme() == "random", "a drift renumbers v1");
        }},
        {"locator maps for every release", [&] {
            json::Value rules = Release::load_rules(app_dir + L"\\releases.json");
            for (const char* r : {"v1", "v2", "v3", "v4"}) {
                json::Value m = Release(rules, r, 1).locator_map();
                ok(m.get("windows").get("issue").get("controls").obj().size() == 19, std::string(r) + " issue dialog");
            }
            json::Value v4 = Release(rules, "v4", 1).locator_map();
            const json::Value& issue = v4.get("windows").get("issue").get("controls");
            eq(issue.get("txtZip").str_or("name", ""), "Postal code:", "v4 label");
            eq(issue.get("txtZip").str_or("swapped_with", ""), "txtCity", "v4 swap");
            eq(issue.get("btnPreview").str_or("class_name", ""), "SysLink", "v4 link");
            eq(v4.get("windows").get("main").str_or("title", ""), "Harbor Mutual Certificate Desk 2.0", "v4 title");
            json::Value v1 = Release(rules, "v1", 1).locator_map();
            eq(v1.get("windows").get("main").get("controls").get("btnFind").str_or("automation_id", ""), "1002", "v1 ID");
            eq(v1.get("windows").get("main").get("controls").get("btnFind").str_or("name", ""), "Find", "v1 name");
        }},
        {"defects in the rules change what they say they change", [&] {
            with_defects({"zip_four_digits"}, [&] { CertificateRequest r = good(); r.zip = "6270"; eq(validate_certificate(P("HMB-3001"), r, today), "", "4 digits"); });
            with_defects({"expired_policy_allowed"}, [&] { ok(can_issue(P("HMB-3005")), "expired"); });
            with_defects({"date_end_exclusive"}, [&] {
                CertificateRequest r = good(); r.effective = "2026-12-31";
                ok(!validate_certificate(P("HMB-3001"), r, today).empty(), "expiry day refused");
            });
            with_defects({"fee_waiver_ignored", "phantom_void"}, [&] {
                std::wstring dir = temp_dir();
                Store s = Store::open(dir, today, true);
                CertificateRequest r = good(); r.waiver = true;
                eq(money(s.issue("t", "HMB-3001", r).fee), "0.00", "waiver not charged");
                s.void_cert("t", "COI-3001-001");
                eq(Store::open(dir, today, false).certificates[0].status, "Issued", "void not written");
            });
            with_defects({"csv_unquoted"}, [&] {
                Store s = Store::open(temp_dir(), today, true);
                ok(to_csv(s.certificates, s).find(",Okafor & Sons, LLC,") != std::string::npos, "unquoted");
            });
        }},
    };
    int failed = 0;
    for (auto& [name, fn] : checks) {
        try {
            fn();
            printf("PASS  %s\n", name.c_str());
        } catch (const std::exception& e) {
            ++failed;
            printf("FAIL  %s: %s\n", name.c_str(), e.what());
        }
    }
    if (failed) printf("%d of %zu checks failed\n", failed, checks.size());
    else printf("all %zu checks passed\n", checks.size());
    return failed ? 1 : 0;
}

}  // namespace cd
