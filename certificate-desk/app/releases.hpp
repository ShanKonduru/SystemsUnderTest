// Harbor Mutual Certificate Desk - the control catalogue and UI releases.
//
// Every control of every window is declared once, in kControls, with its authored (v1) key, control ID, class, text
// and position. The windows create their controls from this table, and the release in force (releases.json) decides
// what a driver sees: the control ID (= the UI Automation AutomationId of a Win32 control), the texts and labels (=
// the Names), the positions (swaps) and, in v4, the control class (some buttons become SysLink hyperlinks). The
// locator map is computed from the same table, so it is exactly what the windows show.
#pragma once

#include <map>
#include <string>
#include <vector>

#include "json.hpp"

namespace cd {

enum class Kind { Label, Edit, Password, Multiline, Button, DefaultButton, CheckBox, Radio, RadioFirst, Group,
                  ComboList, ListView, DatePicker, StatusBar, Text };

struct ControlDef {
    const char* key;        // the authored name, e.g. "txtHolder"; a Label's key is never an AutomationId
    int id;                 // v1 control ID; labels are IDC_STATIC (-1)
    const char* window;     // signin, main, issue, certs
    Kind kind;
    const char* text;       // authored text (labels, buttons, check boxes); "" for edits
    int x, y, w, h;         // client pixels
    const char* label;      // the key of the label that names this control, or nullptr
};

extern const std::vector<ControlDef> kControls;
const ControlDef* control(const std::string& key);

struct WindowDef { const char* key; const char* title; int w, h; };
extern const std::vector<WindowDef> kWindows;       // authored titles; {policy} is replaced at run time
extern const std::vector<std::pair<const char*, std::vector<const char*>>> kMenu;   // authored menu texts

std::string strip_mnemonic(const std::string& s);   // "&Find" -> "Find" (what UI Automation reports)

// The names of one release, for one launch (seed) and drift generation (0 = no drift yet).
class Release {
public:
    static json::Value load_rules(const std::wstring& file);     // throws on a missing or bad file
    Release(json::Value rules, std::string name, unsigned seed, int generation = 0);

    const std::string& name() const { return name_; }
    std::string scheme() const;
    unsigned seed() const { return seed_; }
    int generation() const { return generation_; }

    int id(const std::string& key) const;                         // the control ID now; -1 for labels
    std::string key_of(int id) const;                             // the authored key of a control ID, or ""
    std::string text(const std::string& authored) const;          // texts: buttons, titles, menus
    std::string label(const std::string& authored) const;         // labels (so the Names of the fields they label)
    std::string swapped_with(const std::string& key) const;       // a field swapped with another, or ""
    bool hyperlink(const std::string& key) const;                 // v4: a button shown as a SysLink

    json::Value locator_map() const;
    const json::Value& rules() const { return rules_; }

private:
    json::Value rules_;
    std::string name_;
    unsigned seed_;
    int generation_;
    std::map<std::string, int> ids_;
    std::map<int, std::string> keys_;
    const json::Value& rule(const char* kind) const;
};

}  // namespace cd
