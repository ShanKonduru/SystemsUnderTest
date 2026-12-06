// Harbor Mutual Certificate Desk - the control catalogue and UI releases.
#include "releases.hpp"

#include <windows.h>

#include <fstream>
#include <set>
#include <sstream>

#include "domain.hpp"

namespace cd {

// clang-format off
const std::vector<ControlDef> kControls = {
    // sign-in dialog
    {"lblUser",            -1, "signin", Kind::Label,    "&User name:",    16,  20,  90, 20, nullptr},
    {"txtUser",          1101, "signin", Kind::Edit,     "",              110,  16, 210, 24, "lblUser"},
    {"lblPassword",        -1, "signin", Kind::Label,    "&Password:",     16,  56,  90, 20, nullptr},
    {"txtPassword",      1102, "signin", Kind::Password, "",              110,  52, 210, 24, "lblPassword"},
    {"lblSignInError",   1103, "signin", Kind::Text,     "",               16,  88, 304, 36, nullptr},
    {"btnSignIn",        1104, "signin", Kind::DefaultButton, "Sign in",  150, 136,  80, 28, nullptr},
    {"btnSignInCancel",  1105, "signin", Kind::Button,   "Cancel",        240, 136,  80, 28, nullptr},
    // main window
    {"lblSearch",          -1, "main",   Kind::Label,    "&Search:",       12,  16,  56, 20, nullptr},
    {"txtSearch",        1001, "main",   Kind::Edit,     "",               70,  12, 200, 24, "lblSearch"},
    {"btnFind",          1002, "main",   Kind::Button,   "&Find",         276,  11,  70, 26, nullptr},
    {"lblLine",            -1, "main",   Kind::Label,    "&Line:",        362,  16,  40, 20, nullptr},
    {"cboLine",          1003, "main",   Kind::ComboList, "",             404,  12, 170, 200, "lblLine"},
    {"chkActiveOnly",    1004, "main",   Kind::CheckBox, "&Active policies only", 590, 13, 180, 24, nullptr},
    {"lvPolicies",       1010, "main",   Kind::ListView, "",               12,  48, 896, 400, nullptr},
    {"btnIssue",         1020, "main",   Kind::Button,   "&Issue certificate...", 12, 458, 160, 30, nullptr},
    {"btnView",          1021, "main",   Kind::Button,   "&View certificates...", 180, 458, 160, 30, nullptr},
    {"btnExport",        1022, "main",   Kind::Button,   "&Export log...", 348, 458, 130, 30, nullptr},
    {"sbMain",           1030, "main",   Kind::StatusBar, "",               0,   0,   0,  0, nullptr},
    // issue dialog
    {"lblPolicyInfo",    1201, "issue",  Kind::Text,     "",               16,  12, 488, 20, nullptr},
    {"lblHolder",          -1, "issue",  Kind::Label,    "Certificate &holder:", 16, 44, 150, 20, nullptr},
    {"txtHolder",        1202, "issue",  Kind::Edit,     "",              170,  40, 330, 24, "lblHolder"},
    {"lblAddress",         -1, "issue",  Kind::Label,    "&Address:",      16,  76, 150, 20, nullptr},
    {"txtAddress",       1203, "issue",  Kind::Edit,     "",              170,  72, 330, 24, "lblAddress"},
    {"lblCity",            -1, "issue",  Kind::Label,    "&City:",         16, 108, 150, 20, nullptr},
    {"txtCity",          1204, "issue",  Kind::Edit,     "",              170, 104, 200, 24, "lblCity"},
    {"lblState",           -1, "issue",  Kind::Label,    "&State:",        16, 140, 150, 20, nullptr},
    {"cboState",         1205, "issue",  Kind::ComboList, "",             170, 136,  90, 240, "lblState"},
    {"lblZip",             -1, "issue",  Kind::Label,    "&ZIP code:",     16, 172, 150, 20, nullptr},
    {"txtZip",           1206, "issue",  Kind::Edit,     "",              170, 168, 200, 24, "lblZip"},
    {"chkAdditionalInsured", 1207, "issue", Kind::CheckBox, "Additional &insured (50.00)", 170, 200, 260, 22, nullptr},
    {"chkWaiver",        1208, "issue",  Kind::CheckBox, "&Waiver of subrogation (25.00)", 170, 226, 260, 22, nullptr},
    {"lblOperations",      -1, "issue",  Kind::Label,    "Description of &operations:", 16, 258, 150, 36, nullptr},
    {"txtOperations",    1209, "issue",  Kind::Multiline, "",             170, 254, 330, 60, "lblOperations"},
    {"lblEffective",       -1, "issue",  Kind::Label,    "&Effective date:", 16, 328, 150, 20, nullptr},
    {"dtpEffective",     1210, "issue",  Kind::DatePicker, "",            170, 324, 130, 24, "lblEffective"},
    {"grpDelivery",      1211, "issue",  Kind::Group,    "Delivery",       16, 358, 488, 58, nullptr},
    {"rbEmail",          1212, "issue",  Kind::RadioFirst, "E&mail",       30, 382, 100, 24, nullptr},
    {"rbMail",           1213, "issue",  Kind::Radio,    "Mai&l (10.00)", 140, 382, 140, 24, nullptr},
    {"lblEmail",           -1, "issue",  Kind::Label,    "Email a&ddress:", 16, 432, 150, 20, nullptr},
    {"txtEmail",         1214, "issue",  Kind::Edit,     "",              170, 428, 330, 24, "lblEmail"},
    {"btnPreview",       1215, "issue",  Kind::Button,   "&Preview fee",   16, 468, 110, 28, nullptr},
    {"lblFee",           1216, "issue",  Kind::Text,     "Fee: 0.00",     136, 474, 200, 20, nullptr},
    {"lblIssueError",    1217, "issue",  Kind::Text,     "",               16, 504, 488, 34, nullptr},
    {"btnIssueOk",       1218, "issue",  Kind::DefaultButton, "Issue",    330, 544,  80, 28, nullptr},
    {"btnIssueCancel",   1219, "issue",  Kind::Button,   "Cancel",        420, 544,  80, 28, nullptr},
    // certificates dialog
    {"lblCertsFor",      1301, "certs",  Kind::Text,     "",               16,  12, 608, 20, nullptr},
    {"lvCertificates",   1302, "certs",  Kind::ListView, "",               16,  40, 608, 260, nullptr},
    {"btnVoid",          1303, "certs",  Kind::Button,   "&Void certificate", 16, 312, 140, 28, nullptr},
    {"btnCertsClose",    1304, "certs",  Kind::DefaultButton, "Close",    544, 312,  80, 28, nullptr},
};
// clang-format on

const std::vector<WindowDef> kWindows = {
    {"signin", "Sign in - Harbor Mutual Certificate Desk", 340, 180},
    {"main", "Harbor Mutual Certificate Desk 1.0", 920, 520},
    {"issue", "Issue certificate - {policy}", 520, 584},
    {"certs", "Certificates - {policy}", 640, 354},
};

const std::vector<std::pair<const char*, std::vector<const char*>>> kMenu = {
    {"&File", {"&Export log...\tCtrl+E", "Sign &out", "E&xit"}},
    {"&Certificate", {"&Issue...\tCtrl+I", "&View...\tCtrl+L", "&Refresh\tF5"}},
    {"&Help", {"&About Certificate Desk\tF1"}},
};

const ControlDef* control(const std::string& key) {
    for (const auto& c : kControls) if (key == c.key) return &c;
    return nullptr;
}

std::string strip_mnemonic(const std::string& s) {
    std::string out;
    for (size_t i = 0; i < s.size(); ++i) {
        if (s[i] == '&') { if (i + 1 < s.size() && s[i + 1] == '&') { out += '&'; ++i; } continue; }
        if (s[i] == '\t') break;                               // menu accelerator text
        out += s[i];
    }
    return out;
}

// ---- releases ---------------------------------------------------------------------------------------------------

namespace {

unsigned fnv(const std::string& s) {
    unsigned h = 0x811c9dc5u;
    for (unsigned char c : s) { h ^= c; h *= 0x01000193u; }
    return h;
}

}  // namespace

json::Value Release::load_rules(const std::wstring& file) {
    std::ifstream in(file, std::ios::binary);
    if (!in) throw std::runtime_error("Missing " + narrow(file));
    std::stringstream buf;
    buf << in.rdbuf();
    return json::parse(buf.str());
}

Release::Release(json::Value rules, std::string name, unsigned seed, int generation)
    : rules_(std::move(rules)), name_(std::move(name)), seed_(seed), generation_(generation) {
    std::string s = scheme();
    std::set<int> used;
    for (const auto& c : kControls) {
        if (c.id < 0) continue;
        int id = c.id;
        if (s == "renamed") id = 5000 + (c.id - 1000) * 7;
        else if (s == "random") {
            id = 2000 + static_cast<int>(fnv(std::to_string(seed_) + ":" + std::to_string(generation_) + ":" + c.key) % 28000);
            while (used.count(id)) id = id + 1 > 29999 ? 2000 : id + 1;
        }
        used.insert(id);
        ids_[c.key] = id;
        keys_[id] = c.key;
    }
}

const json::Value& Release::rule(const char* kind) const { return rules_.get(kind).get(name_); }

std::string Release::scheme() const {
    if (generation_ > 0) return "random";
    std::string s = rules_.get("schemes").str_or(name_, "authored");
    return s;
}

int Release::id(const std::string& key) const {
    auto it = ids_.find(key);
    return it == ids_.end() ? -1 : it->second;
}

std::string Release::key_of(int id) const {
    auto it = keys_.find(id);
    return it == keys_.end() ? "" : it->second;
}

std::string Release::text(const std::string& authored) const { return rule("text").str_or(authored, authored); }
std::string Release::label(const std::string& authored) const { return rule("labels").str_or(authored, authored); }

std::string Release::swapped_with(const std::string& key) const {
    const json::Value& swaps = rule("swaps");
    if (!swaps.is_array()) return "";
    for (const auto& pair : swaps.arr()) {
        if (pair.arr()[0].str() == key) return pair.arr()[1].str();
        if (pair.arr()[1].str() == key) return pair.arr()[0].str();
    }
    return "";
}

bool Release::hyperlink(const std::string& key) const { return rule("hyperlinks").str_or(key, "") == "link"; }

json::Value Release::locator_map() const {
    auto uia_type = [&](const ControlDef& c) -> std::string {
        if (hyperlink(c.key)) return "Pane";      // a SysLink: its link is an unnamed Hyperlink child
        switch (c.kind) {
            case Kind::Edit: case Kind::Password: case Kind::Multiline: return "Edit";
            case Kind::Button: case Kind::DefaultButton: return "Button";
            case Kind::CheckBox: return "CheckBox";
            case Kind::Radio: case Kind::RadioFirst: return "RadioButton";
            case Kind::Group: return "Group";
            case Kind::ComboList: return "ComboBox";
            case Kind::ListView: return "List";
            case Kind::DatePicker: return "Pane";
            case Kind::StatusBar: return "StatusBar";
            default: return "Text";
        }
    };
    auto win_class = [&](const ControlDef& c) -> std::string {
        if (hyperlink(c.key)) return "SysLink";
        switch (c.kind) {
            case Kind::Edit: case Kind::Password: case Kind::Multiline: return "Edit";
            case Kind::ComboList: return "ComboBox";
            case Kind::ListView: return "SysListView32";
            case Kind::DatePicker: return "SysDateTimePick32";
            case Kind::StatusBar: return "msctls_statusbar32";
            case Kind::Label: case Kind::Text: return "Static";
            default: return "Button";
        }
    };
    json::Object windows;
    for (const auto& w : kWindows) {
        json::Object controls;
        for (const auto& c : kControls) {
            if (std::string(c.window) != w.key || c.kind == Kind::Label) continue;
            std::string name;
            if (c.label) name = strip_mnemonic(label(control(c.label)->text));
            else if (*c.text) name = strip_mnemonic(text(c.text));
            std::string swapped = swapped_with(c.key);
            controls.emplace_back(c.key, json::Object{
                {"automation_id", std::to_string(id(c.key))},
                {"class_name", win_class(c)},
                {"control_type", uia_type(c)},
                {"name", name.empty() ? json::Value() : json::Value(name)},
                {"swapped_with", swapped.empty() ? json::Value() : json::Value(swapped)},
            });
        }
        windows.emplace_back(w.key, json::Object{{"title", text(w.title)}, {"controls", controls}});
    }
    json::Object menu;
    for (const auto& [top, items] : kMenu) {
        json::Object entries;
        for (const char* item : items) entries.emplace_back(strip_mnemonic(item), strip_mnemonic(text(item)));
        menu.emplace_back(strip_mnemonic(top), entries);
    }
    return json::Object{
        {"release", name_}, {"scheme", scheme()}, {"seed", static_cast<double>(seed_)}, {"generation", generation_},
        {"description", rules_.get("descriptions").str_or(name_, "")},
        {"windows", windows}, {"menu", menu},
        {"notes", json::Object{
            {"automation_id", "A Win32 control's AutomationId is its control ID. Labels are IDC_STATIC: they have none."},
            {"names", "A field's Name comes from the label before it; button, check box and radio Names are their texts without the & mnemonic."},
            {"titles", "{policy} in a title is the policy number."},
            {"hyperlinks", "v4 shows some buttons as SysLink controls: a Pane with the AutomationId, holding a Hyperlink to invoke."},
            {"dialogs", "Issue certificate and Certificates are owned dialogs: UI Automation lists them under the main window."}}},
    };
}

}  // namespace cd
