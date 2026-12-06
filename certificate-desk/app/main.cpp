// Harbor Mutual Certificate Desk - entry points. The same sources build two programs (build.bat):
//   CertificateDesk.exe   the Win32 app (wWinMain)
//   certdesk-cli.exe      the console build (wmain, /DCONSOLE) for --self-test, --locator-map and --help
#include <windows.h>
#include <shellapi.h>

#include <cstdio>
#include <fstream>
#include <string>
#include <vector>

#include "domain.hpp"
#include "releases.hpp"
#include "selftest.hpp"
#include "ui.hpp"

// Common Controls 6: themed controls, SysLink. Per-monitor DPI stays off: coordinates are the authored pixels.
#pragma comment(linker, "\"/manifestdependency:type='win32' name='Microsoft.Windows.Common-Controls' version='6.0.0.0' processorArchitecture='*' publicKeyToken='6595b64144ccf1df' language='*'\"")

namespace {

std::wstring exe_dir() {
    wchar_t path[MAX_PATH * 2];
    DWORD n = GetModuleFileNameW(nullptr, path, MAX_PATH * 2);
    std::wstring p(path, n);
    return p.substr(0, p.find_last_of(L"\\/"));
}

// The app folder is the one above bin\ (data\ sits next to app\, as in policy-desk).
std::wstring app_dir() {
    std::wstring bin = exe_dir();
    std::wstring parent = bin.substr(0, bin.find_last_of(L"\\/"));
    return parent.substr(0, parent.find_last_of(L"\\/"));
}

}  // namespace

#ifdef CONSOLE

int wmain(int argc, wchar_t** argv) {
    std::vector<std::wstring> args(argv + 1, argv + argc);
    cd::Options o;
    try {
        o = cd::parse_options(args, app_dir());
    } catch (const cd::OptionsError& e) {
        fprintf(stderr, "%s\n", e.what());
        return 2;
    }
    if (o.help) { fputs(cd::kHelp, stdout); return 0; }
    if (o.self_test) return cd::self_test(exe_dir());
    if (!o.locator_map.empty()) {
        cd::set_defects({});
        unsigned seed = o.release_seed ? *o.release_seed : GetTickCount() % 2147483647u;
        std::string text = json::dump(cd::Release(cd::Release::load_rules(exe_dir() + L"\\releases.json"), o.locator_map, seed).locator_map()) + "\n";
        if (o.out.empty()) fputs(text.c_str(), stdout);
        else { std::ofstream out(o.out, std::ios::binary | std::ios::trunc); out << text; }
        return 0;
    }
    fputs("Nothing to do here: launch CertificateDesk.exe (see --help).\n", stdout);
    return 2;
}

#else

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE, PWSTR, int) {
    std::vector<std::wstring> args;
    int argc = 0;
    LPWSTR* argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    for (int i = 1; i < argc; ++i) args.emplace_back(argv[i]);
    LocalFree(argv);
    cd::Options o;
    try {
        o = cd::parse_options(args, app_dir());
    } catch (const cd::OptionsError& e) {
        MessageBoxW(nullptr, cd::widen(e.what()).c_str(), L"Harbor Mutual Certificate Desk", MB_OK | MB_ICONERROR);
        return 2;
    }
    if (o.help) {
        MessageBoxW(nullptr, cd::widen(cd::kHelp).c_str(), L"Harbor Mutual Certificate Desk", MB_OK | MB_ICONINFORMATION);
        return 0;
    }
    try {
        return cd::run_app(inst, o, exe_dir());
    } catch (const std::exception& e) {
        MessageBoxW(nullptr, cd::widen(e.what()).c_str(), L"Harbor Mutual Certificate Desk", MB_OK | MB_ICONERROR);
        return 1;
    }
}

#endif
