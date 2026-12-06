// Harbor Mutual Certificate Desk - business rules, planted defects, launch options and the system of record.
// No window code: the console build (certdesk-cli.exe) and the self-test use this as it is.
#pragma once

#include <optional>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

#include "json.hpp"

namespace cd {

// ---- planted defects --------------------------------------------------------------------------------------------
// Off by default; an unknown name is refused. The app never reveals which are on (not on screen, in the record or
// in the locator map). Where each lives:
//   fee_waiver_ignored      Store::issue           the saved fee leaves out the waiver the preview charged
//   zip_four_digits         validate_certificate   a 4-digit ZIP code is accepted
//   expired_policy_allowed  can_issue              an expired policy can get a certificate
//   date_end_exclusive      validate_certificate   a certificate dated on the policy's expiry date is refused
//   phantom_void            Store::void_cert       voiding is reported but never written
//   no_lockout              ui.cpp (sign-in)       sign-in never locks after 3 wrong passwords
//   list_not_refreshed      ui.cpp (main window)   the policy list's Certificates column isn't updated after issuing
//   csv_unquoted            to_csv                 fields with commas or quotes are written unquoted
//   email_label_missing     ui.cpp (issue dialog)  the Email address box loses its label, so it has no Name
extern const std::vector<std::string> kDefects;
void set_defects(const std::vector<std::string>& names);
bool defect(const char* name);

// ---- launch options ---------------------------------------------------------------------------------------------
struct OptionsError : std::runtime_error { using std::runtime_error::runtime_error; };

struct Options {
    bool reset = false;
    std::string today = "2026-11-03";
    std::wstring data;               // folder of certdesk.json and locator-map.json
    std::string release = "v1";
    std::optional<unsigned> release_seed;
    int drift = 0;                   // seconds; 0 = off, else 2..300
    std::string password = "harbor";
    std::wstring export_dir;         // folder the Save dialog opens in (empty: Documents)
    std::vector<std::string> defects;
    bool help = false, self_test = false;
    std::string locator_map;         // release to write a map for
    std::wstring out;
};

// argv without the program; env lookups through GetEnvironmentVariable. Throws OptionsError.
Options parse_options(const std::vector<std::wstring>& args, const std::wstring& app_dir);
extern const char* kHelp;

// ---- rules ------------------------------------------------------------------------------------------------------
extern const std::vector<std::string> kLines;     // General Liability, Commercial Auto, Workers Comp, Property
extern const std::vector<std::string> kStates;    // the states a certificate holder can be in
constexpr double kFeeAdditionalInsured = 50.0, kFeeWaiver = 25.0, kFeeMail = 10.0;
constexpr int kMaxAttempts = 3;

struct Policy {
    std::string number, insured, line, status, effective, expiry, limits;
};

struct CertificateRequest {
    std::string holder, address, city, state, zip, operations, effective, email;
    bool additional_insured = false, waiver = false, mail = false;
};

struct Certificate {
    std::string number, policy, holder, address, city, state, zip, operations, effective, delivery, email, status,
        issued_by, issued_at, voided_by, voided_at;
    bool additional_insured = false, waiver = false;
    double fee = 0;
};

bool iso_date(const std::string& s);
std::string money(double x);                                   // 1,234.50
size_t chars(const std::string& s);                            // UTF-8 characters
bool additional_insured_allowed(const Policy& p);              // GL and Commercial Auto only
bool can_issue(const Policy& p);                               // Active (unless expired_policy_allowed)
double fee(const CertificateRequest& r);
// The first problem with a request, as the dialog shows it, or "" when it can be issued.
std::string validate_certificate(const Policy& p, const CertificateRequest& r, const std::string& today);

// ---- the system of record: data\certdesk.json, written atomically after every change ---------------------------
class Store {
public:
    // Loads the record, or seeds it when there is none, it is unreadable, or reset is asked for.
    static Store open(const std::wstring& dir, const std::string& today, bool reset);

    std::vector<Policy> policies;
    std::vector<Certificate> certificates;
    std::wstring dir;
    std::string today;

    const Policy* policy(const std::string& number) const;
    std::vector<const Certificate*> certificates_of(const std::string& policy) const;
    int issued_count(const std::string& policy) const;     // certificates not voided

    void log(const std::string& user, const std::string& kind, const std::string& detail,
             const std::string& subject = "");
    // Issues a certificate; returns it, or throws std::runtime_error with the dialog's message.
    Certificate issue(const std::string& user, const std::string& policy, const CertificateRequest& r);
    // Voids an issued certificate; throws std::runtime_error when it can't.
    void void_cert(const std::string& user, const std::string& number);
    void exported(const std::string& user, int count, const std::wstring& file);
    void save() const;
    std::string now() const;
    json::Value activity;            // array of {seq, at, user, kind, subject, detail}

private:
    int next_seq() const;
};

std::string to_csv(const std::vector<Certificate>& certs, const Store& store);
std::vector<Policy> seed_policies();

// ---- text -------------------------------------------------------------------------------------------------------
std::wstring widen(const std::string& s);
std::string narrow(const std::wstring& s);
std::string trim(const std::string& s);

}  // namespace cd
