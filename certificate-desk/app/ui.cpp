// Harbor Mutual Certificate Desk - the windows: sign-in, the main window (policy list), the Issue certificate and
// Certificates dialogs, the native Save dialog and message boxes, the menu, accelerators and live drift.
//
// Every control comes from kControls (releases.cpp) and is created with the ID, text, label and position of the
// release in force; commands are dispatched by authored key (Release::key_of), so a renumbered control still works.
#include "ui.hpp"

#include <windows.h>
#include <commctrl.h>
#include <commdlg.h>
#include <shlobj.h>
#include <windowsx.h>

#include <algorithm>
#include <fstream>
#include <memory>

#include "domain.hpp"
#include "releases.hpp"

namespace cd {

namespace {

// ---- application state ------------------------------------------------------------------------------------------

constexpr UINT kDriftTimer = 1;
constexpr int IDM_EXPORT = 40001, IDM_SIGN_OUT = 40002, IDM_EXIT = 40003, IDM_ISSUE = 40011, IDM_VIEW = 40012,
              IDM_REFRESH = 40013, IDM_ABOUT = 40021;

struct App {
    HINSTANCE inst = nullptr;
    Options options;
    std::unique_ptr<Store> store;
    json::Value rules;
    std::unique_ptr<Release> release;
    std::string user;
    int failures = 0;
    HWND main = nullptr;
    HFONT font = nullptr;
    std::vector<HWND> windows;          // every open window that has catalogue controls
} g;

struct WindowState {
    std::string key;                    // signin, main, issue, certs
    std::map<std::string, HWND> controls;
    std::string policy;                 // issue and certs dialogs
    std::string result;                 // issue dialog: the certificate number issued
};

WindowState* state(HWND hwnd) { return reinterpret_cast<WindowState*>(GetWindowLongPtrW(hwnd, GWLP_USERDATA)); }
HWND ctl(HWND hwnd, const char* key) { auto* s = state(hwnd); auto it = s->controls.find(key); return it == s->controls.end() ? nullptr : it->second; }

std::wstring W(const std::string& s) { return widen(s); }

std::string get_text(HWND h) {
    int n = GetWindowTextLengthW(h);
    std::wstring w(static_cast<size_t>(n) + 1, L'\0');
    GetWindowTextW(h, w.data(), n + 1);
    w.resize(static_cast<size_t>(n));
    return narrow(w);
}
void set_text(HWND h, const std::string& s) { SetWindowTextW(h, W(s).c_str()); }

std::string title(const char* window_key, const std::string& policy = "") {
    for (const auto& w : kWindows) {
        if (std::string(w.key) != window_key) continue;
        std::string t = g.release->text(w.title);
        size_t at = t.find("{policy}");
        if (at != std::string::npos) t.replace(at, 8, policy);
        return t;
    }
    return "";
}

void write_locator_map() {
    std::wstring file = g.options.data + L"\\locator-map.json", tmp = file + L".tmp";
    {
        std::ofstream out(tmp, std::ios::binary | std::ios::trunc);
        out << json::dump(g.release->locator_map()) << "\n";
    }
    MoveFileExW(tmp.c_str(), file.c_str(), MOVEFILE_REPLACE_EXISTING);
}

// ---- controls from the catalogue --------------------------------------------------------------------------------

RECT rect_of(const ControlDef& c) { return {c.x, c.y, c.x + c.w, c.y + c.h}; }

// Where a control sits in this release: a swapped field takes its partner's place, and so does its label.
RECT placed(const ControlDef& c) {
    std::string partner = g.release->swapped_with(c.key);
    if (!partner.empty()) return rect_of(*control(partner));
    if (c.kind == Kind::Label) {
        for (const auto& f : kControls) {
            if (f.label && std::string(f.label) == c.key) {
                std::string p = g.release->swapped_with(f.key);
                if (!p.empty()) {
                    const ControlDef& other = *control(control(p)->label);
                    return rect_of(other);
                }
            }
        }
    }
    return rect_of(c);
}

HWND create_control(HWND parent, WindowState* s, const ControlDef& c) {
    RECT r = placed(c);
    const wchar_t* cls = L"STATIC";
    DWORD style = WS_CHILD | WS_VISIBLE, ex = 0;
    std::string text;
    bool link = g.release->hyperlink(c.key);
    switch (c.kind) {
        case Kind::Label: text = g.release->label(c.text); style |= SS_LEFT; break;
        case Kind::Text: text = c.text; style |= SS_LEFT | SS_NOPREFIX; break;
        case Kind::Edit: cls = L"EDIT"; style |= WS_TABSTOP | ES_AUTOHSCROLL; ex = WS_EX_CLIENTEDGE; break;
        case Kind::Password: cls = L"EDIT"; style |= WS_TABSTOP | ES_AUTOHSCROLL | ES_PASSWORD; ex = WS_EX_CLIENTEDGE; break;
        case Kind::Multiline: cls = L"EDIT"; style |= WS_TABSTOP | ES_MULTILINE | ES_AUTOVSCROLL | ES_WANTRETURN | WS_VSCROLL; ex = WS_EX_CLIENTEDGE; break;
        case Kind::Button: cls = L"BUTTON"; style |= WS_TABSTOP | BS_PUSHBUTTON; text = g.release->text(c.text); break;
        case Kind::DefaultButton: cls = L"BUTTON"; style |= WS_TABSTOP | BS_DEFPUSHBUTTON; text = g.release->text(c.text); break;
        case Kind::CheckBox: cls = L"BUTTON"; style |= WS_TABSTOP | BS_AUTOCHECKBOX; text = g.release->text(c.text); break;
        case Kind::RadioFirst: cls = L"BUTTON"; style |= WS_TABSTOP | WS_GROUP | BS_AUTORADIOBUTTON; text = g.release->text(c.text); break;
        case Kind::Radio: cls = L"BUTTON"; style |= BS_AUTORADIOBUTTON; text = g.release->text(c.text); break;
        case Kind::Group: cls = L"BUTTON"; style |= BS_GROUPBOX; text = c.text; break;
        case Kind::ComboList: cls = L"COMBOBOX"; style |= WS_TABSTOP | WS_VSCROLL | CBS_DROPDOWNLIST; break;
        case Kind::ListView: cls = WC_LISTVIEWW; style |= WS_TABSTOP | LVS_REPORT | LVS_SINGLESEL | LVS_SHOWSELALWAYS; ex = WS_EX_CLIENTEDGE; break;
        case Kind::DatePicker: cls = DATETIMEPICK_CLASSW; style |= WS_TABSTOP | DTS_SHORTDATEFORMAT; break;
        case Kind::StatusBar: cls = STATUSCLASSNAMEW; style |= SBARS_SIZEGRIP; break;
    }
    if (link) {
        cls = WC_LINK;
        style = WS_CHILD | WS_VISIBLE | WS_TABSTOP;
        text = "<a>" + strip_mnemonic(text) + "</a>";
        r.top += 5;
    }
    int id = g.release->id(c.key);
    HWND h = CreateWindowExW(ex, cls, W(text).c_str(), style, r.left, r.top, r.right - r.left, r.bottom - r.top,
                             parent, reinterpret_cast<HMENU>(static_cast<INT_PTR>(id)), g.inst, nullptr);
    SendMessageW(h, WM_SETFONT, reinterpret_cast<WPARAM>(g.font), TRUE);
    s->controls[c.key] = h;
    return h;
}

// Creates a window's controls in tab order. A field's label is created just before it, so UI Automation names the
// field after the label (email_label_missing creates the Email label after its box, so the box has no name).
void create_controls(HWND parent, WindowState* s) {
    for (const auto& c : kControls) {
        if (s->key != c.window || c.kind == Kind::Label) continue;
        bool late_label = defect("email_label_missing") && std::string(c.key) == "txtEmail";
        if (c.label && !late_label) create_control(parent, s, *control(c.label));
        create_control(parent, s, c);
        if (c.label && late_label) create_control(parent, s, *control(c.label));
    }
    g.windows.push_back(parent);
}

// Drift: every control of every open window gets its ID in the new release.
void apply_ids(HWND hwnd) {
    for (auto& [key, h] : state(hwnd)->controls) {
        int id = g.release->id(key);
        SetWindowLongPtrW(h, GWLP_ID, id);
    }
    auto* s = state(hwnd);
    const char* def = s->key == "signin" ? "btnSignIn" : s->key == "issue" ? "btnIssueOk" : s->key == "certs" ? "btnCertsClose" : nullptr;
    if (def) SendMessageW(hwnd, DM_SETDEFID, static_cast<WPARAM>(g.release->id(def)), 0);
}

void drift() {
    g.release = std::make_unique<Release>(g.rules, g.release->name(), g.release->seed(), g.release->generation() + 1);
    for (HWND w : g.windows) if (IsWindow(w)) apply_ids(w);
    write_locator_map();
    g.store->log("system", "drift", "generation " + std::to_string(g.release->generation()));
}

void forget(HWND hwnd) {
    g.windows.erase(std::remove(g.windows.begin(), g.windows.end(), hwnd), g.windows.end());
}

// The command's authored key: a control ID in the release now, or a SysLink click.
std::string command_key(WPARAM wp) { return g.release->key_of(LOWORD(wp)); }
std::string notify_key(LPARAM lp) {
    auto* n = reinterpret_cast<NMHDR*>(lp);
    if (n->code != NM_CLICK && n->code != NM_RETURN) return "";
    return g.release->key_of(static_cast<int>(n->idFrom));
}

// ---- in-memory dialog template: an empty #32770 dialog sized and filled in WM_INITDIALOG ------------------------

INT_PTR modal(HWND owner, DLGPROC proc, WindowState* s) {
    struct alignas(4) Tmpl { DLGTEMPLATE t; WORD menu, cls, title; } tmpl{};
    tmpl.t.style = WS_POPUP | WS_CAPTION | WS_SYSMENU | DS_MODALFRAME | DS_CENTER;
    tmpl.t.cx = 100; tmpl.t.cy = 50;
    return DialogBoxIndirectParamW(g.inst, &tmpl.t, owner, proc, reinterpret_cast<LPARAM>(s));
}

void size_dialog(HWND hwnd, const char* window_key, HWND owner) {
    for (const auto& w : kWindows) {
        if (std::string(w.key) != window_key) continue;
        RECT r{0, 0, w.w, w.h};
        AdjustWindowRectEx(&r, static_cast<DWORD>(GetWindowLongPtrW(hwnd, GWL_STYLE)), FALSE,
                           static_cast<DWORD>(GetWindowLongPtrW(hwnd, GWL_EXSTYLE)));
        RECT o{0, 0, GetSystemMetrics(SM_CXSCREEN), GetSystemMetrics(SM_CYSCREEN)};
        if (owner && IsWindowVisible(owner)) GetWindowRect(owner, &o);
        int cx = r.right - r.left, cy = r.bottom - r.top;
        SetWindowPos(hwnd, nullptr, o.left + ((o.right - o.left) - cx) / 2, o.top + ((o.bottom - o.top) - cy) / 2, cx, cy,
                     SWP_NOZORDER);
    }
}

// ---- sign-in ----------------------------------------------------------------------------------------------------

INT_PTR CALLBACK signin_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    switch (msg) {
        case WM_INITDIALOG: {
            auto* s = reinterpret_cast<WindowState*>(lp);
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, lp);
            SendMessageW(hwnd, WM_SETFONT, reinterpret_cast<WPARAM>(g.font), FALSE);
            set_text(hwnd, title("signin"));
            size_dialog(hwnd, "signin", nullptr);
            create_controls(hwnd, s);
            SendMessageW(hwnd, DM_SETDEFID, static_cast<WPARAM>(g.release->id("btnSignIn")), 0);
            SetFocus(ctl(hwnd, "txtUser"));
            SetForegroundWindow(hwnd);
            return FALSE;
        }
        case WM_COMMAND: {
            if (LOWORD(wp) == IDCANCEL) { EndDialog(hwnd, 0); return TRUE; }
            std::string key = command_key(wp);
            if (key == "btnSignInCancel") { EndDialog(hwnd, 0); return TRUE; }
            if (key != "btnSignIn" && LOWORD(wp) != IDOK) return FALSE;
            bool locks = !defect("no_lockout");
            if (locks && g.failures >= kMaxAttempts) return TRUE;
            std::string user = trim(get_text(ctl(hwnd, "txtUser")));
            if (user.empty()) {
                set_text(ctl(hwnd, "lblSignInError"), "Enter your user name.");
                SetFocus(ctl(hwnd, "txtUser"));
                return TRUE;
            }
            if (get_text(ctl(hwnd, "txtPassword")) != g.options.password) {
                ++g.failures;
                g.store->log(user, "sign_in_failed", "attempt " + std::to_string(g.failures) + " of " + std::to_string(kMaxAttempts));
                if (locks && g.failures >= kMaxAttempts) {
                    set_text(ctl(hwnd, "lblSignInError"), "Too many attempts. Restart Certificate Desk.");
                    EnableWindow(ctl(hwnd, "btnSignIn"), FALSE);
                    EnableWindow(ctl(hwnd, "txtPassword"), FALSE);
                    return TRUE;
                }
                set_text(ctl(hwnd, "lblSignInError"), "Invalid user name or password.");
                SendMessageW(ctl(hwnd, "txtPassword"), EM_SETSEL, 0, -1);
                SetFocus(ctl(hwnd, "txtPassword"));
                return TRUE;
            }
            g.failures = 0;
            g.user = user;
            g.store->log(user, "sign_in", "");
            EndDialog(hwnd, 1);
            return TRUE;
        }
        case WM_DESTROY: forget(hwnd); return FALSE;
    }
    return FALSE;
}

bool sign_in() {
    WindowState s;
    s.key = "signin";
    return modal(g.main, signin_proc, &s) == 1;
}

// ---- main window ------------------------------------------------------------------------------------------------

std::string selected_policy(HWND hwnd) {
    HWND lv = ctl(hwnd, "lvPolicies");
    int i = ListView_GetNextItem(lv, -1, LVNI_SELECTED);
    if (i < 0) return "";
    wchar_t buf[64];
    ListView_GetItemText(lv, i, 0, buf, 64);
    return narrow(buf);
}

void status(HWND hwnd, const std::string& text) {
    SendMessageW(ctl(hwnd, "sbMain"), SB_SETTEXTW, 0, reinterpret_cast<LPARAM>(W(text).c_str()));
}

void update_buttons(HWND hwnd) {
    std::string number = selected_policy(hwnd);
    const Policy* p = number.empty() ? nullptr : g.store->policy(number);
    EnableWindow(ctl(hwnd, "btnIssue"), p && can_issue(*p));
    EnableWindow(ctl(hwnd, "btnView"), p != nullptr);
    HMENU menu = GetMenu(hwnd);
    EnableMenuItem(menu, IDM_ISSUE, p && can_issue(*p) ? MF_ENABLED : MF_GRAYED);
    EnableMenuItem(menu, IDM_VIEW, p ? MF_ENABLED : MF_GRAYED);
}

void fill_policies(HWND hwnd, const std::string& keep = "") {
    HWND lv = ctl(hwnd, "lvPolicies");
    std::string q = trim(get_text(ctl(hwnd, "txtSearch")));
    std::transform(q.begin(), q.end(), q.begin(), [](unsigned char c) { return static_cast<char>(tolower(c)); });
    int line = static_cast<int>(SendMessageW(ctl(hwnd, "cboLine"), CB_GETCURSEL, 0, 0));
    bool active = Button_GetCheck(ctl(hwnd, "chkActiveOnly")) == BST_CHECKED;
    ListView_DeleteAllItems(lv);
    int row = 0;
    for (const auto& p : g.store->policies) {
        std::string hay = p.number + " " + p.insured;
        std::transform(hay.begin(), hay.end(), hay.begin(), [](unsigned char c) { return static_cast<char>(tolower(c)); });
        if (!q.empty() && hay.find(q) == std::string::npos) continue;
        if (line > 0 && p.line != kLines[static_cast<size_t>(line - 1)]) continue;
        if (active && p.status != "Active") continue;
        std::wstring cells[] = {W(p.number), W(p.insured), W(p.line), W(p.status), W(p.expiry),
                                std::to_wstring(g.store->issued_count(p.number))};
        LVITEMW item{};
        item.mask = LVIF_TEXT;
        item.iItem = row;
        item.pszText = cells[0].data();
        ListView_InsertItem(lv, &item);
        for (int k = 1; k < 6; ++k) ListView_SetItemText(lv, row, k, cells[k].data());
        if (p.number == keep) ListView_SetItemState(lv, row, LVIS_SELECTED | LVIS_FOCUSED, LVIS_SELECTED | LVIS_FOCUSED);
        ++row;
    }
    std::wstring count = std::to_wstring(row) + (row == 1 ? L" policy" : L" policies");
    SendMessageW(ctl(hwnd, "sbMain"), SB_SETTEXTW, 1, reinterpret_cast<LPARAM>(count.c_str()));
    update_buttons(hwnd);
}

void open_issue(HWND hwnd);
void open_certificates(HWND hwnd);

void export_log(HWND hwnd) {
    wchar_t file[MAX_PATH * 2] = L"";
    std::wstring name = L"certificates-" + W(g.store->today) + L".csv";
    wcscpy_s(file, name.c_str());
    std::wstring dir = g.options.export_dir;
    if (dir.empty()) {
        wchar_t docs[MAX_PATH];
        if (SUCCEEDED(SHGetFolderPathW(nullptr, CSIDL_PERSONAL, nullptr, 0, docs))) dir = docs;
    }
    OPENFILENAMEW ofn{};
    ofn.lStructSize = sizeof ofn;
    ofn.hwndOwner = hwnd;
    ofn.lpstrFilter = L"CSV files (*.csv)\0*.csv\0All files (*.*)\0*.*\0";
    ofn.lpstrFile = file;
    ofn.nMaxFile = MAX_PATH * 2;
    ofn.lpstrInitialDir = dir.c_str();
    ofn.lpstrTitle = L"Export the certificate log";
    ofn.lpstrDefExt = L"csv";
    ofn.Flags = OFN_OVERWRITEPROMPT | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR;
    if (!GetSaveFileNameW(&ofn)) { status(hwnd, "Export canceled."); return; }
    std::string csv = to_csv(g.store->certificates, *g.store);
    {
        std::ofstream out(file, std::ios::binary | std::ios::trunc);
        out << csv;
    }
    int n = static_cast<int>(g.store->certificates.size());
    g.store->exported(g.user, n, file);
    status(hwnd, "Exported " + std::to_string(n) + " certificates to " + narrow(file) + ".");
}

HMENU build_menu() {
    HMENU bar = CreateMenu();
    const int ids[][3] = {{IDM_EXPORT, IDM_SIGN_OUT, IDM_EXIT}, {IDM_ISSUE, IDM_VIEW, IDM_REFRESH}, {IDM_ABOUT, 0, 0}};
    for (size_t t = 0; t < kMenu.size(); ++t) {
        HMENU sub = CreatePopupMenu();
        for (size_t k = 0; k < kMenu[t].second.size(); ++k) {
            if (t == 0 && k == 1) AppendMenuW(sub, MF_SEPARATOR, 0, nullptr);
            AppendMenuW(sub, MF_STRING, static_cast<UINT_PTR>(ids[t][k]), W(g.release->text(kMenu[t].second[k])).c_str());
        }
        AppendMenuW(bar, MF_POPUP, reinterpret_cast<UINT_PTR>(sub), W(kMenu[t].first).c_str());
    }
    return bar;
}

void layout(HWND hwnd) {
    HWND sb = ctl(hwnd, "sbMain");
    SendMessageW(sb, WM_SIZE, 0, 0);
    RECT r;
    GetClientRect(hwnd, &r);
    int parts[] = {r.right - 330, r.right - 230, r.right - 100, -1};
    SendMessageW(sb, SB_SETPARTS, 4, reinterpret_cast<LPARAM>(parts));
}

void show_signed_in(HWND hwnd) {
    std::wstring user = W(g.user), rel = L"Release " + W(g.release->name());
    SendMessageW(ctl(hwnd, "sbMain"), SB_SETTEXTW, 2, reinterpret_cast<LPARAM>(user.c_str()));
    SendMessageW(ctl(hwnd, "sbMain"), SB_SETTEXTW, 3, reinterpret_cast<LPARAM>(rel.c_str()));
    status(hwnd, "Signed in as " + g.user + ".");
}

void sign_out(HWND hwnd) {
    g.store->log(g.user, "sign_out", "");
    g.user.clear();
    ShowWindow(hwnd, SW_HIDE);
    if (!sign_in()) { DestroyWindow(hwnd); return; }
    show_signed_in(hwnd);
    ShowWindow(hwnd, SW_SHOW);
    SetForegroundWindow(hwnd);
}

void main_command(HWND hwnd, const std::string& key, int menu_id) {
    if (key == "btnFind" || menu_id == IDM_REFRESH) fill_policies(hwnd, selected_policy(hwnd));
    else if (key == "btnIssue" || menu_id == IDM_ISSUE) { if (IsWindowEnabled(ctl(hwnd, "btnIssue"))) open_issue(hwnd); }
    else if (key == "btnView" || menu_id == IDM_VIEW) { if (IsWindowEnabled(ctl(hwnd, "btnView"))) open_certificates(hwnd); }
    else if (key == "btnExport" || menu_id == IDM_EXPORT) export_log(hwnd);
    else if (menu_id == IDM_SIGN_OUT) sign_out(hwnd);
    else if (menu_id == IDM_EXIT) DestroyWindow(hwnd);
    else if (menu_id == IDM_ABOUT) {
        std::string about = "Harbor Mutual Certificate Desk\nVersion 1.0, UI release " + g.release->name() + "\nToday is " + g.store->today;
        MessageBoxW(hwnd, W(about).c_str(), W(strip_mnemonic(g.release->text("&About Certificate Desk\tF1"))).c_str(), MB_OK | MB_ICONINFORMATION);
    }
}

LRESULT CALLBACK main_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    switch (msg) {
        case WM_CREATE: {
            auto* s = new WindowState{"main", {}, {}, {}};
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(s));
            create_controls(hwnd, s);
            HWND lv = ctl(hwnd, "lvPolicies");
            ListView_SetExtendedListViewStyle(lv, LVS_EX_FULLROWSELECT | LVS_EX_GRIDLINES);
            const std::pair<const wchar_t*, int> cols[] = {{L"Policy", 100}, {L"Insured", 260}, {L"Line", 160},
                                                           {L"Status", 100}, {L"Expires", 110}, {L"Certificates", 100}};
            for (int k = 0; k < 6; ++k) {
                LVCOLUMNW col{};
                col.mask = LVCF_TEXT | LVCF_WIDTH;
                col.pszText = const_cast<wchar_t*>(cols[k].first);
                col.cx = cols[k].second;
                ListView_InsertColumn(lv, k, &col);
            }
            HWND line = ctl(hwnd, "cboLine");
            SendMessageW(line, CB_ADDSTRING, 0, reinterpret_cast<LPARAM>(L"All lines"));
            for (const auto& l : kLines) SendMessageW(line, CB_ADDSTRING, 0, reinterpret_cast<LPARAM>(W(l).c_str()));
            SendMessageW(line, CB_SETCURSEL, 0, 0);
            layout(hwnd);
            fill_policies(hwnd);
            if (g.options.drift) SetTimer(hwnd, kDriftTimer, static_cast<UINT>(g.options.drift) * 1000, nullptr);
            return 0;
        }
        case WM_SIZE: if (state(hwnd)) layout(hwnd); return 0;
        case WM_TIMER: if (wp == kDriftTimer) drift(); return 0;
        case WM_COMMAND: {
            std::string key = command_key(wp);
            WORD code = HIWORD(wp);
            if (key == "cboLine" && code == CBN_SELCHANGE) { fill_policies(hwnd); return 0; }
            if (key == "chkActiveOnly" && code == BN_CLICKED) { fill_policies(hwnd); return 0; }
            if (key == "txtSearch" && code == EN_CHANGE) return 0;
            main_command(hwnd, key, LOWORD(wp) >= 40000 ? LOWORD(wp) : 0);
            return 0;
        }
        case WM_NOTIFY: {
            auto* n = reinterpret_cast<NMHDR*>(lp);
            std::string key = g.release->key_of(static_cast<int>(n->idFrom));
            if (key == "lvPolicies" && n->code == LVN_ITEMCHANGED) update_buttons(hwnd);
            else if (key == "lvPolicies" && n->code == NM_DBLCLK && !selected_policy(hwnd).empty()) open_certificates(hwnd);
            else if (!notify_key(lp).empty()) main_command(hwnd, notify_key(lp), 0);
            return 0;
        }
        case WM_CLOSE: DestroyWindow(hwnd); return 0;
        case WM_DESTROY:
            forget(hwnd);
            delete state(hwnd);
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, 0);
            PostQuitMessage(0);
            return 0;
    }
    return DefWindowProcW(hwnd, msg, wp, lp);
}

// ---- issue certificate dialog -----------------------------------------------------------------------------------

CertificateRequest read_request(HWND hwnd) {
    CertificateRequest r;
    r.holder = get_text(ctl(hwnd, "txtHolder"));
    r.address = get_text(ctl(hwnd, "txtAddress"));
    r.city = get_text(ctl(hwnd, "txtCity"));
    int st = static_cast<int>(SendMessageW(ctl(hwnd, "cboState"), CB_GETCURSEL, 0, 0));
    r.state = st > 0 ? kStates[static_cast<size_t>(st - 1)] : "";
    r.zip = get_text(ctl(hwnd, "txtZip"));
    r.operations = get_text(ctl(hwnd, "txtOperations"));
    SYSTEMTIME t{};
    if (DateTime_GetSystemtime(ctl(hwnd, "dtpEffective"), &t) == GDT_VALID) {
        char buf[16];
        snprintf(buf, sizeof buf, "%04d-%02d-%02d", t.wYear, t.wMonth, t.wDay);
        r.effective = buf;
    }
    r.additional_insured = Button_GetCheck(ctl(hwnd, "chkAdditionalInsured")) == BST_CHECKED;
    r.waiver = Button_GetCheck(ctl(hwnd, "chkWaiver")) == BST_CHECKED;
    r.mail = Button_GetCheck(ctl(hwnd, "rbMail")) == BST_CHECKED;
    r.email = get_text(ctl(hwnd, "txtEmail"));
    return r;
}

void issue_command(HWND hwnd, const std::string& key) {
    auto* s = state(hwnd);
    if (key == "rbEmail" || key == "rbMail") {
        EnableWindow(ctl(hwnd, "txtEmail"), Button_GetCheck(ctl(hwnd, "rbEmail")) == BST_CHECKED);
    } else if (key == "btnPreview") {
        set_text(ctl(hwnd, "lblFee"), "Fee: " + money(fee(read_request(hwnd))));
    } else if (key == "btnIssueOk") {
        CertificateRequest r = read_request(hwnd);
        set_text(ctl(hwnd, "lblFee"), "Fee: " + money(fee(r)));
        try {
            Certificate c = g.store->issue(g.user, s->policy, r);
            s->result = c.number;
            EndDialog(hwnd, 1);
        } catch (const std::exception& e) {
            set_text(ctl(hwnd, "lblIssueError"), e.what());
        }
    } else if (key == "btnIssueCancel") {
        EndDialog(hwnd, 0);
    }
}

INT_PTR CALLBACK issue_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    switch (msg) {
        case WM_INITDIALOG: {
            auto* s = reinterpret_cast<WindowState*>(lp);
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, lp);
            const Policy& p = *g.store->policy(s->policy);
            set_text(hwnd, title("issue", p.number));
            size_dialog(hwnd, "issue", GetParent(hwnd));
            create_controls(hwnd, s);
            set_text(ctl(hwnd, "lblPolicyInfo"), p.number + " \xC2\xB7 " + p.insured + " \xC2\xB7 " + p.line +
                                                     " \xC2\xB7 " + p.effective + " to " + p.expiry);
            HWND st = ctl(hwnd, "cboState");
            SendMessageW(st, CB_ADDSTRING, 0, reinterpret_cast<LPARAM>(L"Choose..."));
            for (const auto& x : kStates) SendMessageW(st, CB_ADDSTRING, 0, reinterpret_cast<LPARAM>(W(x).c_str()));
            SendMessageW(st, CB_SETCURSEL, 0, 0);
            EnableWindow(ctl(hwnd, "chkAdditionalInsured"), additional_insured_allowed(p));
            HWND dtp = ctl(hwnd, "dtpEffective");
            DateTime_SetFormat(dtp, L"yyyy'-'MM'-'dd");
            SYSTEMTIME t{};
            t.wYear = static_cast<WORD>(std::stoi(g.store->today.substr(0, 4)));
            t.wMonth = static_cast<WORD>(std::stoi(g.store->today.substr(5, 2)));
            t.wDay = static_cast<WORD>(std::stoi(g.store->today.substr(8, 2)));
            DateTime_SetSystemtime(dtp, GDT_VALID, &t);
            Button_SetCheck(ctl(hwnd, "rbEmail"), BST_CHECKED);
            SendMessageW(hwnd, DM_SETDEFID, static_cast<WPARAM>(g.release->id("btnIssueOk")), 0);
            SetFocus(ctl(hwnd, "txtHolder"));
            return FALSE;
        }
        case WM_COMMAND:
            if (LOWORD(wp) == IDCANCEL) { EndDialog(hwnd, 0); return TRUE; }
            if (LOWORD(wp) == IDOK) { issue_command(hwnd, "btnIssueOk"); return TRUE; }
            if (HIWORD(wp) == BN_CLICKED) issue_command(hwnd, command_key(wp));
            return TRUE;
        case WM_NOTIFY:
            if (!notify_key(lp).empty()) issue_command(hwnd, notify_key(lp));
            return TRUE;
        case WM_DESTROY: forget(hwnd); return FALSE;
    }
    return FALSE;
}

void open_issue(HWND hwnd) {
    WindowState s;
    s.key = "issue";
    s.policy = selected_policy(hwnd);
    if (s.policy.empty()) return;
    INT_PTR r = modal(hwnd, issue_proc, &s);
    if (r == -1) {
        std::wstring err = L"The Issue certificate dialog failed to open (error " + std::to_wstring(GetLastError()) + L").";
        MessageBoxW(hwnd, err.c_str(), L"Certificate Desk", MB_OK | MB_ICONERROR);
        return;
    }
    if (r == 1) {
        if (!defect("list_not_refreshed")) fill_policies(hwnd, s.policy);
        status(hwnd, "Issued " + s.result + ".");
    }
}

// ---- certificates dialog ----------------------------------------------------------------------------------------

void fill_certificates(HWND hwnd) {
    HWND lv = ctl(hwnd, "lvCertificates");
    ListView_DeleteAllItems(lv);
    int row = 0;
    for (const Certificate* c : g.store->certificates_of(state(hwnd)->policy)) {
        std::wstring cells[] = {W(c->number), W(c->holder), W(c->effective), W(money(c->fee)), W(c->status)};
        LVITEMW item{};
        item.mask = LVIF_TEXT;
        item.iItem = row;
        item.pszText = cells[0].data();
        ListView_InsertItem(lv, &item);
        for (int k = 1; k < 5; ++k) ListView_SetItemText(lv, row, k, cells[k].data());
        ++row;
    }
}

void void_selected(HWND hwnd) {
    HWND lv = ctl(hwnd, "lvCertificates");
    int i = ListView_GetNextItem(lv, -1, LVNI_SELECTED);
    if (i < 0) { set_text(ctl(hwnd, "lblCertsFor"), "Select a certificate first."); return; }
    wchar_t num[64];
    ListView_GetItemText(lv, i, 0, num, 64);
    std::wstring ask = std::wstring(L"Void certificate ") + num + L"? This can't be undone.";
    if (MessageBoxW(hwnd, ask.c_str(), L"Void certificate", MB_YESNO | MB_ICONQUESTION | MB_DEFBUTTON2) != IDYES) return;
    try {
        g.store->void_cert(g.user, narrow(num));
        ListView_SetItemText(lv, i, 4, const_cast<wchar_t*>(L"Voided"));
        set_text(ctl(hwnd, "lblCertsFor"), "Certificate " + narrow(num) + " voided.");
    } catch (const std::exception& e) {
        MessageBoxW(hwnd, W(e.what()).c_str(), L"Void certificate", MB_OK | MB_ICONWARNING);
    }
}

INT_PTR CALLBACK certs_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    switch (msg) {
        case WM_INITDIALOG: {
            auto* s = reinterpret_cast<WindowState*>(lp);
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, lp);
            const Policy& p = *g.store->policy(s->policy);
            set_text(hwnd, title("certs", p.number));
            size_dialog(hwnd, "certs", GetParent(hwnd));
            create_controls(hwnd, s);
            set_text(ctl(hwnd, "lblCertsFor"), p.number + " \xC2\xB7 " + p.insured);
            HWND lv = ctl(hwnd, "lvCertificates");
            ListView_SetExtendedListViewStyle(lv, LVS_EX_FULLROWSELECT | LVS_EX_GRIDLINES);
            const std::pair<const wchar_t*, int> cols[] = {{L"Certificate", 120}, {L"Holder", 220}, {L"Effective", 100},
                                                           {L"Fee", 70}, {L"Status", 80}};
            for (int k = 0; k < 5; ++k) {
                LVCOLUMNW col{};
                col.mask = LVCF_TEXT | LVCF_WIDTH | LVCF_FMT;
                col.fmt = k == 3 ? LVCFMT_RIGHT : LVCFMT_LEFT;
                col.pszText = const_cast<wchar_t*>(cols[k].first);
                col.cx = cols[k].second;
                ListView_InsertColumn(lv, k, &col);
            }
            fill_certificates(hwnd);
            SendMessageW(hwnd, DM_SETDEFID, static_cast<WPARAM>(g.release->id("btnCertsClose")), 0);
            return TRUE;
        }
        case WM_COMMAND: {
            if (LOWORD(wp) == IDCANCEL || LOWORD(wp) == IDOK) { EndDialog(hwnd, 0); return TRUE; }
            std::string key = command_key(wp);
            if (key == "btnVoid") void_selected(hwnd);
            else if (key == "btnCertsClose") EndDialog(hwnd, 0);
            return TRUE;
        }
        case WM_DESTROY: forget(hwnd); return FALSE;
    }
    return FALSE;
}

void open_certificates(HWND hwnd) {
    WindowState s;
    s.key = "certs";
    s.policy = selected_policy(hwnd);
    if (s.policy.empty()) return;
    modal(hwnd, certs_proc, &s);
    fill_policies(hwnd, s.policy);
}

}  // namespace

// ---- entry ------------------------------------------------------------------------------------------------------

int run_app(HINSTANCE inst, const Options& options, const std::wstring& app_dir) {
    g.inst = inst;
    g.options = options;
    set_defects(options.defects);
    INITCOMMONCONTROLSEX icc{sizeof icc, ICC_LISTVIEW_CLASSES | ICC_DATE_CLASSES | ICC_BAR_CLASSES | ICC_LINK_CLASS | ICC_STANDARD_CLASSES};
    InitCommonControlsEx(&icc);
    NONCLIENTMETRICSW ncm{};
    ncm.cbSize = sizeof ncm;
    SystemParametersInfoW(SPI_GETNONCLIENTMETRICS, sizeof ncm, &ncm, 0);
    g.font = CreateFontIndirectW(&ncm.lfMessageFont);

    g.rules = Release::load_rules(app_dir + L"\\releases.json");
    unsigned seed = options.release_seed ? *options.release_seed : (GetTickCount() ^ GetCurrentProcessId()) % 2147483647u;
    g.release = std::make_unique<Release>(g.rules, options.release, seed);
    g.store = std::make_unique<Store>(Store::open(options.data, options.today, options.reset));
    g.store->log("system", "launch", "release " + options.release + ", seed " + std::to_string(seed) + ", drift " +
                                        std::to_string(options.drift) + " s");
    write_locator_map();

    WNDCLASSEXW wc{sizeof wc};
    wc.lpfnWndProc = main_proc;
    wc.hInstance = inst;
    wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
    wc.hbrBackground = reinterpret_cast<HBRUSH>(COLOR_BTNFACE + 1);
    wc.lpszClassName = L"HarborMutualCertificateDesk";
    wc.hIcon = LoadIconW(nullptr, IDI_APPLICATION);
    RegisterClassExW(&wc);

    RECT r{0, 0, 920, 520};
    DWORD style = WS_OVERLAPPEDWINDOW;
    AdjustWindowRectEx(&r, style, TRUE, 0);
    g.main = CreateWindowExW(0, wc.lpszClassName, W(title("main")).c_str(), style, CW_USEDEFAULT, CW_USEDEFAULT,
                             r.right - r.left, r.bottom - r.top, nullptr, build_menu(), inst, nullptr);
    if (!sign_in()) { DestroyWindow(g.main); return 0; }
    show_signed_in(g.main);
    ShowWindow(g.main, SW_SHOW);
    SetForegroundWindow(g.main);

    ACCEL keys[] = {{FCONTROL | FVIRTKEY, 'E', IDM_EXPORT}, {FCONTROL | FVIRTKEY, 'I', IDM_ISSUE},
                    {FCONTROL | FVIRTKEY, 'L', IDM_VIEW}, {FVIRTKEY, VK_F5, IDM_REFRESH}, {FVIRTKEY, VK_F1, IDM_ABOUT}};
    HACCEL accel = CreateAcceleratorTableW(keys, 5);
    MSG msg;
    while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
        if (TranslateAcceleratorW(g.main, accel, &msg)) continue;
        if (IsDialogMessageW(g.main, &msg)) continue;
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    DestroyAcceleratorTable(accel);
    return 0;
}

}  // namespace cd
