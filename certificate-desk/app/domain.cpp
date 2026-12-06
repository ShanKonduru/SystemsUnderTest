// Harbor Mutual Certificate Desk - business rules, defects, options and the record.
#include "domain.hpp"

#include <windows.h>

#include <algorithm>
#include <cmath>
#include <ctime>
#include <fstream>
#include <sstream>

namespace cd {

// ---- defects ----------------------------------------------------------------------------------------------------

const std::vector<std::string> kDefects = {
    "fee_waiver_ignored", "zip_four_digits", "expired_policy_allowed", "date_end_exclusive", "phantom_void",
    "no_lockout", "list_not_refreshed", "csv_unquoted", "email_label_missing",
};

namespace { std::set<std::string> g_defects; }

void set_defects(const std::vector<std::string>& names) { g_defects = std::set<std::string>(names.begin(), names.end()); }
bool defect(const char* name) { return g_defects.count(name) > 0; }

// ---- text -------------------------------------------------------------------------------------------------------

std::wstring widen(const std::string& s) {
    if (s.empty()) return L"";
    int n = MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), nullptr, 0);
    std::wstring w(static_cast<size_t>(n), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), w.data(), n);
    return w;
}

std::string narrow(const std::wstring& w) {
    if (w.empty()) return "";
    int n = WideCharToMultiByte(CP_UTF8, 0, w.data(), static_cast<int>(w.size()), nullptr, 0, nullptr, nullptr);
    std::string s(static_cast<size_t>(n), '\0');
    WideCharToMultiByte(CP_UTF8, 0, w.data(), static_cast<int>(w.size()), s.data(), n, nullptr, nullptr);
    return s;
}

std::string trim(const std::string& s) {
    size_t a = s.find_first_not_of(" \t\r\n"), b = s.find_last_not_of(" \t\r\n");
    return a == std::string::npos ? "" : s.substr(a, b - a + 1);
}

// ---- options ----------------------------------------------------------------------------------------------------

const char* kHelp =
    "Harbor Mutual Certificate Desk\n\n"
    "  CertificateDesk.exe [options]                 the app\n"
    "  certdesk-cli.exe --self-test                  the built-in checks, exit 0 = all passed\n"
    "  certdesk-cli.exe --locator-map R [--out FILE] [--release-seed N]\n\n"
    "Options (each with its environment variable; the command line wins):\n"
    "  --reset                start from the seed data\n"
    "  --today YYYY-MM-DD     fixed \"today\"                         CERTDESK_TODAY (2026-11-03)\n"
    "  --data DIR             system of record and locator map      CERTDESK_DATA (certificate-desk\\data)\n"
    "  --release v1..v4       UI release                            CERTDESK_RELEASE (v1)\n"
    "  --release-seed N       repeatable v3/v4 control IDs          CERTDESK_RELEASE_SEED (random)\n"
    "  --drift N              new control IDs every N seconds       CERTDESK_DRIFT_SECONDS (0 = off, else 2-300)\n"
    "  --password TEXT        sign-in password                      CERTDESK_PASSWORD (harbor)\n"
    "  --export-dir DIR       folder the Save dialog opens in       CERTDESK_EXPORT_DIR (Documents)\n"
    "  --defects a,b          test runs only: planted defects       CERTDESK_DEFECTS (none)\n"
    "  --help                 this text\n";

namespace {

std::wstring env(const wchar_t* name) {
    wchar_t buf[2048];
    DWORD n = GetEnvironmentVariableW(name, buf, 2048);
    return n > 0 && n < 2048 ? std::wstring(buf, n) : L"";
}

std::vector<std::string> split(const std::string& s, char sep) {
    std::vector<std::string> out;
    std::stringstream ss(s);
    std::string item;
    while (std::getline(ss, item, sep)) if (!trim(item).empty()) out.push_back(trim(item));
    return out;
}

int whole(const std::string& text, const std::string& opt, int lo, int hi) {
    if (text.empty() || text.size() > 10 || text.find_first_not_of("0123456789") != std::string::npos ||
        std::stoll(text) < lo || std::stoll(text) > hi) {
        throw OptionsError(opt + " must be a whole number from " + std::to_string(lo) + " to " + std::to_string(hi) + ".");
    }
    return static_cast<int>(std::stoll(text));
}

std::wstring full_path(const std::wstring& p) {
    wchar_t buf[MAX_PATH * 2];
    DWORD n = GetFullPathNameW(p.c_str(), MAX_PATH * 2, buf, nullptr);
    return n ? std::wstring(buf, n) : p;
}

}  // namespace

Options parse_options(const std::vector<std::wstring>& args, const std::wstring& app_dir) {
    Options o;
    o.data = app_dir + L"\\data";
    struct Raw { std::string opt; std::wstring value; };
    std::vector<std::pair<std::string, Raw>> raw;     // key -> option and value, environment first
    auto put = [&](const std::string& key, const std::string& opt, const std::wstring& value) {
        for (auto& kv : raw) if (kv.first == key) { kv.second = {opt, value}; return; }
        raw.push_back({key, {opt, value}});
    };
    const std::pair<const char*, const wchar_t*> envs[] = {
        {"--today", L"CERTDESK_TODAY"}, {"--data", L"CERTDESK_DATA"}, {"--release", L"CERTDESK_RELEASE"},
        {"--release-seed", L"CERTDESK_RELEASE_SEED"}, {"--drift", L"CERTDESK_DRIFT_SECONDS"},
        {"--password", L"CERTDESK_PASSWORD"}, {"--export-dir", L"CERTDESK_EXPORT_DIR"}, {"--defects", L"CERTDESK_DEFECTS"},
    };
    for (const auto& [opt, var] : envs) {
        std::wstring v = env(var);
        if (!v.empty()) put(opt, opt, v);
    }
    const std::set<std::string> valued = {"--today", "--data", "--release", "--release-seed", "--drift", "--password",
                                          "--export-dir", "--defects", "--locator-map", "--out"};
    for (size_t i = 0; i < args.size(); ++i) {
        std::string a = narrow(args[i]);
        std::wstring value;
        bool has_value = false;
        size_t eq = a.find('=');
        if (a.rfind("--", 0) == 0 && eq != std::string::npos) { value = args[i].substr(eq + 1); a = a.substr(0, eq); has_value = true; }
        if (a == "--reset") o.reset = true;
        else if (a == "--help") o.help = true;
        else if (a == "--self-test") o.self_test = true;
        else if (valued.count(a)) {
            if (!has_value) {
                if (i + 1 >= args.size()) throw OptionsError(a + " needs a value.");
                value = args[++i];
            }
            put(a, a, value);
        } else {
            throw OptionsError("Unknown option " + a + ". See --help.");
        }
    }
    for (const auto& [key, r] : raw) {
        std::string v = narrow(r.value);
        if (key == "--today") {
            if (!iso_date(v)) throw OptionsError(r.opt + " must be a date like 2026-11-03.");
            o.today = v;
        } else if (key == "--release" || key == "--locator-map") {
            if (v != "v1" && v != "v2" && v != "v3" && v != "v4") throw OptionsError(r.opt + " must be one of v1, v2, v3, v4.");
            (key == "--release" ? o.release : o.locator_map) = v;
        } else if (key == "--release-seed") {
            o.release_seed = static_cast<unsigned>(whole(v, r.opt, 0, 2147483647));
        } else if (key == "--drift") {
            o.drift = whole(v, r.opt, 0, 300);
            if (o.drift == 1) throw OptionsError(r.opt + " must be 0 (off) or from 2 to 300.");
        } else if (key == "--password") {
            if (v.empty()) throw OptionsError(r.opt + " must not be empty.");
            o.password = v;
        } else if (key == "--defects") {
            o.defects = split(v, ',');
            for (const auto& d : o.defects) {
                if (std::find(kDefects.begin(), kDefects.end(), d) == kDefects.end()) {
                    std::string known;
                    for (const auto& k : kDefects) known += (known.empty() ? "" : ", ") + k;
                    throw OptionsError("Unknown defect \"" + d + "\". Known: " + known + ".");
                }
            }
        } else if (key == "--data") o.data = full_path(r.value);
        else if (key == "--export-dir") o.export_dir = full_path(r.value);
        else if (key == "--out") o.out = full_path(r.value);
    }
    return o;
}

// ---- rules ------------------------------------------------------------------------------------------------------

const std::vector<std::string> kLines = {"General Liability", "Commercial Auto", "Workers Comp", "Property"};
const std::vector<std::string> kStates = {"CA", "FL", "IL", "MA", "NY", "OH", "PA", "TX", "WA", "WI"};

bool iso_date(const std::string& s) {
    if (s.size() != 10 || s[4] != '-' || s[7] != '-') return false;
    for (int k : {0, 1, 2, 3, 5, 6, 8, 9}) if (!isdigit(static_cast<unsigned char>(s[static_cast<size_t>(k)]))) return false;
    int y = std::stoi(s.substr(0, 4)), m = std::stoi(s.substr(5, 2)), d = std::stoi(s.substr(8, 2));
    if (m < 1 || m > 12 || d < 1) return false;
    static const int days[] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    bool leap = (y % 4 == 0 && y % 100 != 0) || y % 400 == 0;
    return d <= days[m - 1] + (m == 2 && leap ? 1 : 0);
}

std::string money(double x) {
    long long cents = std::llround(std::fabs(x) * 100);
    std::string whole_part = std::to_string(cents / 100);
    for (int i = static_cast<int>(whole_part.size()) - 3; i > 0; i -= 3) whole_part.insert(static_cast<size_t>(i), ",");
    char frac[4];
    snprintf(frac, sizeof frac, "%02lld", cents % 100);
    return (x < 0 ? "-" : "") + whole_part + "." + frac;
}

// Characters, not bytes: the text is UTF-8, and "José" is 4 characters.
size_t chars(const std::string& s) {
    size_t n = 0;
    for (unsigned char c : s) if ((c & 0xC0) != 0x80) ++n;
    return n;
}

bool additional_insured_allowed(const Policy& p) { return p.line == "General Liability" || p.line == "Commercial Auto"; }

bool can_issue(const Policy& p) {
    return p.status == "Active" || (defect("expired_policy_allowed") && p.status == "Expired");
}

double fee(const CertificateRequest& r) {
    return (r.additional_insured ? kFeeAdditionalInsured : 0) + (r.waiver ? kFeeWaiver : 0) + (r.mail ? kFeeMail : 0);
}

std::string validate_certificate(const Policy& p, const CertificateRequest& r, const std::string& today) {
    if (!can_issue(p)) return "Only active policies can have certificates.";
    std::string holder = trim(r.holder);
    if (holder.empty()) return "Enter the certificate holder.";
    if (chars(holder) > 60) return "The certificate holder is longer than 60 characters.";
    if (trim(r.address).empty()) return "Enter the holder's address.";
    if (trim(r.city).empty()) return "Enter the holder's city.";
    if (std::find(kStates.begin(), kStates.end(), r.state) == kStates.end()) return "Choose the holder's state.";
    std::string zip = trim(r.zip);
    bool digits = !zip.empty() && zip.find_first_not_of("0123456789") == std::string::npos;
    if (!digits || !(zip.size() == 5 || (defect("zip_four_digits") && zip.size() == 4))) {
        return "The ZIP code must be 5 digits.";
    }
    if (r.additional_insured && !additional_insured_allowed(p)) return "Additional insured is not available for " + p.line + ".";
    if (!iso_date(r.effective)) return "Choose the certificate's effective date.";
    if (r.effective < today) return "The certificate can't start before today.";
    if (r.effective < p.effective) return "The certificate can't start before the policy does.";
    bool after = defect("date_end_exclusive") ? r.effective >= p.expiry : r.effective > p.expiry;
    if (after) return "The certificate can't start after the policy expires (" + p.expiry + ").";
    if (!r.mail) {
        std::string e = trim(r.email);
        size_t at = e.find('@');
        if (e.empty()) return "Enter the email address to send the certificate to.";
        if (at == std::string::npos || at == 0 || e.find('.', at) == std::string::npos || e.back() == '.' ||
            e.find(' ') != std::string::npos) {
            return "Enter a valid email address.";
        }
    }
    if (chars(trim(r.operations)) > 200) return "The description of operations is longer than 200 characters.";
    return "";
}

std::vector<Policy> seed_policies() {
    return {
        {"HMB-3001", "Okafor & Sons, LLC", "General Liability", "Active", "2026-01-01", "2026-12-31", "1,000,000 / 2,000,000"},
        {"HMB-3002", "Bello Courier Inc.", "Commercial Auto", "Active", "2026-03-15", "2027-03-14", "1,000,000 CSL"},
        {"HMB-3003", "Novak Construction", "Workers Comp", "Active", "2026-07-01", "2027-06-30", "500,000 EL"},
        {"HMB-3004", "Raman Bakery", "Property", "Active", "2026-02-01", "2027-01-31", "750,000"},
        {"HMB-3005", "Whitfield Design", "General Liability", "Expired", "2025-01-01", "2025-12-31", "1,000,000 / 2,000,000"},
        {"HMB-3006", "Kim Family Farms", "Commercial Auto", "Cancelled", "2026-01-10", "2027-01-09", "500,000 CSL"},
        {"HMB-3007", "Ortega Landscaping", "General Liability", "Active", "2026-11-03", "2027-11-02", "1,000,000 / 2,000,000"},
        {"HMB-3008", "Becker Plumbing, Ltd.", "Commercial Auto", "Active", "2025-12-01", "2026-11-30", "1,000,000 CSL"},
    };
}

// ---- the record -------------------------------------------------------------------------------------------------

namespace {

std::vector<Certificate> seed_certificates() {
    Certificate a;
    a.number = "COI-3001-001"; a.policy = "HMB-3001"; a.holder = "City of Springfield"; a.address = "100 Main Street";
    a.city = "Springfield"; a.state = "IL"; a.zip = "62701"; a.operations = "Sidewalk repairs under permit 2026-118.";
    a.effective = "2026-10-01"; a.delivery = "Email"; a.email = "permits@springfield.example"; a.status = "Issued";
    a.additional_insured = true; a.fee = 50; a.issued_by = "agent"; a.issued_at = "2026-10-01T10:15:00";
    Certificate b;
    b.number = "COI-3002-001"; b.policy = "HMB-3002"; b.holder = "Harbor Freight Terminal"; b.address = "9 Dock Road";
    b.city = "Seattle"; b.state = "WA"; b.zip = "98104"; b.effective = "2026-09-15"; b.delivery = "Mail";
    b.status = "Voided"; b.fee = 10; b.issued_by = "agent"; b.issued_at = "2026-09-15T14:02:00";
    b.voided_by = "agent"; b.voided_at = "2026-09-20T09:00:00";
    return {a, b};
}

json::Value to_json(const Policy& p) {
    return json::Object{{"number", p.number}, {"insured", p.insured}, {"line", p.line}, {"status", p.status},
                        {"effective", p.effective}, {"expiry", p.expiry}, {"limits", p.limits}};
}

json::Value to_json(const Certificate& c) {
    return json::Object{
        {"number", c.number}, {"policy", c.policy}, {"holder", c.holder}, {"address", c.address}, {"city", c.city},
        {"state", c.state}, {"zip", c.zip}, {"operations", c.operations}, {"effective", c.effective},
        {"additional_insured", c.additional_insured}, {"waiver", c.waiver}, {"delivery", c.delivery},
        {"email", c.email}, {"fee", c.fee}, {"status", c.status}, {"issued_by", c.issued_by},
        {"issued_at", c.issued_at}, {"voided_by", c.voided_by}, {"voided_at", c.voided_at}};
}

Policy policy_from(const json::Value& v) {
    return {v.str_or("number", ""), v.str_or("insured", ""), v.str_or("line", ""), v.str_or("status", ""),
            v.str_or("effective", ""), v.str_or("expiry", ""), v.str_or("limits", "")};
}

Certificate cert_from(const json::Value& v) {
    Certificate c;
    c.number = v.str_or("number", ""); c.policy = v.str_or("policy", ""); c.holder = v.str_or("holder", "");
    c.address = v.str_or("address", ""); c.city = v.str_or("city", ""); c.state = v.str_or("state", "");
    c.zip = v.str_or("zip", ""); c.operations = v.str_or("operations", ""); c.effective = v.str_or("effective", "");
    c.additional_insured = v.bool_or("additional_insured", false); c.waiver = v.bool_or("waiver", false);
    c.delivery = v.str_or("delivery", ""); c.email = v.str_or("email", ""); c.fee = v.num_or("fee", 0);
    c.status = v.str_or("status", ""); c.issued_by = v.str_or("issued_by", ""); c.issued_at = v.str_or("issued_at", "");
    c.voided_by = v.str_or("voided_by", ""); c.voided_at = v.str_or("voided_at", "");
    return c;
}

std::wstring record_file(const std::wstring& dir) { return dir + L"\\certdesk.json"; }

}  // namespace

Store Store::open(const std::wstring& dir, const std::string& today, bool reset) {
    Store s;
    s.dir = dir;
    s.today = today;
    CreateDirectoryW(dir.c_str(), nullptr);
    bool loaded = false;
    if (!reset) {
        std::ifstream in(record_file(dir), std::ios::binary);
        if (in) {
            std::stringstream buf;
            buf << in.rdbuf();
            try {
                json::Value v = json::parse(buf.str());
                for (const auto& p : v.get("policies").arr()) s.policies.push_back(policy_from(p));
                for (const auto& c : v.get("certificates").arr()) s.certificates.push_back(cert_from(c));
                s.activity = v.get("activity").is_array() ? v.get("activity") : json::Value(json::Array{});
                loaded = !s.policies.empty();
            } catch (const std::exception&) {
                loaded = false;
            }
        }
    }
    if (!loaded) {
        s.policies = seed_policies();
        s.certificates = seed_certificates();
        s.activity = json::Array{};
        s.log("system", "reset", "Seed data: policies HMB-3001 to HMB-3008");
    }
    return s;
}

std::string Store::now() const {
    SYSTEMTIME t;
    GetLocalTime(&t);
    char buf[16];
    snprintf(buf, sizeof buf, "T%02d:%02d:%02d", t.wHour, t.wMinute, t.wSecond);
    return today + buf;
}

const Policy* Store::policy(const std::string& number) const {
    for (const auto& p : policies) if (p.number == number) return &p;
    return nullptr;
}

std::vector<const Certificate*> Store::certificates_of(const std::string& policy_number) const {
    std::vector<const Certificate*> out;
    for (const auto& c : certificates) if (c.policy == policy_number) out.push_back(&c);
    return out;
}

int Store::issued_count(const std::string& policy_number) const {
    int n = 0;
    for (const auto& c : certificates) if (c.policy == policy_number && c.status == "Issued") ++n;
    return n;
}

int Store::next_seq() const {
    const auto& a = activity.arr();
    return a.empty() ? 1 : static_cast<int>(a.back().num_or("seq", 0)) + 1;
}

void Store::log(const std::string& user, const std::string& kind, const std::string& detail, const std::string& subject) {
    activity.arr().push_back(json::Object{{"seq", next_seq()}, {"at", now()}, {"user", user}, {"kind", kind},
                                          {"subject", subject.empty() ? json::Value() : json::Value(subject)},
                                          {"detail", detail}});
    save();
}

Certificate Store::issue(const std::string& user, const std::string& policy_number, const CertificateRequest& r) {
    const Policy* p = policy(policy_number);
    if (!p) throw std::runtime_error("There is no policy " + policy_number + ".");
    std::string problem = validate_certificate(*p, r, today);
    if (!problem.empty()) throw std::runtime_error(problem);
    int seq = 1;
    for (const auto& c : certificates) if (c.policy == policy_number) ++seq;
    char num[32];
    snprintf(num, sizeof num, "COI-%s-%03d", policy_number.substr(4).c_str(), seq);
    Certificate c;
    c.number = num; c.policy = policy_number; c.holder = trim(r.holder); c.address = trim(r.address);
    c.city = trim(r.city); c.state = r.state; c.zip = trim(r.zip); c.operations = trim(r.operations);
    c.effective = r.effective; c.additional_insured = r.additional_insured; c.waiver = r.waiver;
    c.delivery = r.mail ? "Mail" : "Email"; c.email = r.mail ? "" : trim(r.email);
    CertificateRequest charged = r;
    if (defect("fee_waiver_ignored")) charged.waiver = false;
    c.fee = fee(charged);
    c.status = "Issued"; c.issued_by = user; c.issued_at = now();
    certificates.push_back(c);
    log(user, "certificate_issued", c.number + " to " + c.holder + ", fee " + money(fee(r)), policy_number);
    return c;
}

void Store::void_cert(const std::string& user, const std::string& number) {
    for (auto& c : certificates) {
        if (c.number != number) continue;
        if (c.status != "Issued") throw std::runtime_error("Certificate " + number + " is already " + c.status + ".");
        if (defect("phantom_void")) return;
        c.status = "Voided"; c.voided_by = user; c.voided_at = now();
        log(user, "certificate_voided", number, c.policy);
        return;
    }
    throw std::runtime_error("There is no certificate " + number + ".");
}

void Store::exported(const std::string& user, int count, const std::wstring& file) {
    log(user, "certificates_exported", std::to_string(count) + " certificates to " + narrow(file));
}

void Store::save() const {
    json::Array ps, cs;
    for (const auto& p : policies) ps.push_back(to_json(p));
    for (const auto& c : certificates) cs.push_back(to_json(c));
    json::Value doc = json::Object{{"version", 1}, {"today", today}, {"policies", ps}, {"certificates", cs},
                                   {"activity", activity}};
    std::wstring file = record_file(dir), tmp = file + L".tmp";
    {
        std::ofstream out(tmp, std::ios::binary | std::ios::trunc);
        out << json::dump(doc) << "\n";
    }
    MoveFileExW(tmp.c_str(), file.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH);
}

std::string to_csv(const std::vector<Certificate>& certs, const Store& store) {
    auto field = [](const std::string& s) {
        if (defect("csv_unquoted") || s.find_first_of(",\"\r\n") == std::string::npos) return s;
        std::string q = "\"";
        for (char ch : s) { if (ch == '"') q += '"'; q += ch; }
        return q + "\"";
    };
    std::string out = "Certificate,Policy,Insured,Holder,City,State,Effective,Fee,Status\r\n";
    for (const auto& c : certs) {
        const Policy* p = store.policy(c.policy);
        out += field(c.number) + "," + field(c.policy) + "," + field(p ? p->insured : "") + "," + field(c.holder) + "," +
               field(c.city) + "," + field(c.state) + "," + field(c.effective) + "," + money(c.fee) + "," +
               field(c.status) + "\r\n";
    }
    return out;
}

}  // namespace cd
