#include "service_host.h"

#include <windows.h>

#include <algorithm>

#include <atomic>
#include <iostream>
#include <vector>

#include "config.h"
#include "util.h"

namespace hc {

// --- Arguments --------------------------------------------------------------------

HostArgs ParseHostArgs(const std::vector<std::string>& args) {
    HostArgs out;
    bool mode_set = false;
    auto set_mode = [&](HostMode m, const std::string& flag) {
        if (mode_set && out.mode != m) throw std::invalid_argument("conflicting option " + flag);
        out.mode = m;
        mode_set = true;
    };
    for (std::size_t i = 0; i < args.size(); ++i) {
        const std::string a = ToLowerAscii(args[i]);
        if (a == "--console" || a == "-c") {
            set_mode(HostMode::Console, args[i]);
        } else if (a == "--install") {
            set_mode(HostMode::Install, args[i]);
        } else if (a == "--uninstall") {
            set_mode(HostMode::Uninstall, args[i]);
        } else if (a == "--help" || a == "-h" || a == "/?") {
            set_mode(HostMode::Help, args[i]);
        } else if (a == "--config") {
            if (i + 1 >= args.size() || args[i + 1].empty()) throw std::invalid_argument("--config needs a path");
            out.config_path = args[++i];
        } else if (a == "--instance") {
            if (i + 1 >= args.size()) throw std::invalid_argument("--instance needs a number");
            const std::string& v = args[++i];
            const bool digits = !v.empty() && v.size() <= 2 &&
                                std::all_of(v.begin(), v.end(), [](char c) { return c >= '0' && c <= '9'; });
            const int n = digits ? std::stoi(v) : 0;
            if (n < 1 || n > kMaxInstance) {
                throw std::invalid_argument("--instance must be a number from 1 to " + std::to_string(kMaxInstance) +
                                            ", not '" + v + "'");
            }
            out.instance = n;
        } else {
            throw std::invalid_argument("unknown option " + args[i]);
        }
    }
    return out;
}

std::string HostUsage(const std::string& exe) {
    return "Usage:\n"
           "  " + exe + " --console [--config <path>]   run in the foreground (Ctrl+C stops)\n"
           "  " + exe + " --install [--config <path>]   register the Windows service (admin)\n"
           "  " + exe + " --uninstall                   remove the Windows service (admin)\n"
           "  " + exe + " ... --instance <n>            instance n (2-99), competing for the same queue\n"
           "  " + exe + "                               (started by the Service Control Manager)\n";
}

ServiceInfo InstanceInfo(const ServiceInfo& info, int instance) {
    if (instance < 1 || instance > kMaxInstance) throw std::invalid_argument("instance out of range");
    if (instance == 1) return info;
    ServiceInfo out = info;
    out.name += "_" + std::to_string(instance);
    out.display_name += " #" + std::to_string(instance);
    return out;
}

std::string InstanceName(const std::string& short_name, int instance) {
    if (instance < 1 || instance > kMaxInstance) throw std::invalid_argument("instance out of range");
    return instance == 1 ? short_name : short_name + "-" + std::to_string(instance);
}

RecoveryPolicy DefaultRecoveryPolicy() {
    RecoveryPolicy p;
    p.restart_delays_ms = {5'000, 5'000, 30'000};
    p.reset_period_sec = 24 * 60 * 60;
    p.on_non_crash_failures = true;
    return p;
}

// --- StopSignal ----------------------------------------------------------------------

StopSignal::StopSignal() : event_(CreateEventW(nullptr, TRUE, FALSE, nullptr)) {
    if (!event_) throw ServiceHostError("CreateEvent failed: " + Win32ErrorText(GetLastError()));
}

StopSignal::~StopSignal() { CloseHandle(static_cast<HANDLE>(event_)); }

void StopSignal::Request() { SetEvent(static_cast<HANDLE>(event_)); }

bool StopSignal::Requested() const { return WaitForSingleObject(static_cast<HANDLE>(event_), 0) == WAIT_OBJECT_0; }

bool StopSignal::WaitFor(unsigned long timeout_ms) const {
    return WaitForSingleObject(static_cast<HANDLE>(event_), timeout_ms) == WAIT_OBJECT_0;
}

// --- Service plumbing (one service per process, so process-wide state is fine) ---

namespace {

struct HostState {
    const ServiceInfo* info = nullptr;
    WorkerFn worker;
    std::string config_path;
    int instance = 1;
    StopSignal* stop = nullptr;
    SERVICE_STATUS_HANDLE status_handle = nullptr;
    SERVICE_STATUS status{};
    int exit_code = 0;
};

HostState g_host;
std::atomic<StopSignal*> g_console_stop{nullptr};

void ReportStatus(DWORD state, DWORD exit_code = NO_ERROR, DWORD wait_hint_ms = 0) {
    static DWORD checkpoint = 1;
    auto& s = g_host.status;
    s.dwServiceType = SERVICE_WIN32_OWN_PROCESS;
    s.dwCurrentState = state;
    s.dwControlsAccepted = state == SERVICE_RUNNING ? (SERVICE_ACCEPT_STOP | SERVICE_ACCEPT_SHUTDOWN) : 0;
    if (exit_code != NO_ERROR) {
        s.dwWin32ExitCode = ERROR_SERVICE_SPECIFIC_ERROR;
        s.dwServiceSpecificExitCode = exit_code;
    } else {
        s.dwWin32ExitCode = NO_ERROR;
        s.dwServiceSpecificExitCode = 0;
    }
    s.dwWaitHint = wait_hint_ms;
    s.dwCheckPoint = (state == SERVICE_RUNNING || state == SERVICE_STOPPED) ? 0 : checkpoint++;
    SetServiceStatus(g_host.status_handle, &s);
}

DWORD WINAPI ControlHandler(DWORD control, DWORD, LPVOID, LPVOID) {
    switch (control) {
        case SERVICE_CONTROL_STOP:
        case SERVICE_CONTROL_SHUTDOWN:
            // Section 6: finish the current message, then exit within 5 s.
            ReportStatus(SERVICE_STOP_PENDING, NO_ERROR, 10000);
            if (g_host.stop) g_host.stop->Request();
            return NO_ERROR;
        case SERVICE_CONTROL_INTERROGATE:
            return NO_ERROR;
        default:
            return ERROR_CALL_NOT_IMPLEMENTED;
    }
}

void WINAPI ServiceMain(DWORD, LPWSTR*) {
    g_host.status_handle =
        RegisterServiceCtrlHandlerExW(Utf8ToWide(g_host.info->name).c_str(), ControlHandler, nullptr);
    if (!g_host.status_handle) return;
    ReportStatus(SERVICE_START_PENDING, NO_ERROR, 10000);

    StopSignal stop;
    g_host.stop = &stop;
    ReportStatus(SERVICE_RUNNING);
    int rc = 1;
    try {
        WorkerContext ctx{*g_host.info, g_host.config_path, false, stop, g_host.instance};
        rc = g_host.worker(ctx);
    } catch (...) {
        rc = 1;  // the worker logs its own errors; never let an exception escape to the SCM
    }
    g_host.stop = nullptr;
    g_host.exit_code = rc;
    ReportStatus(SERVICE_STOPPED, static_cast<DWORD>(rc));
}

BOOL WINAPI ConsoleCtrlHandler(DWORD type) {
    switch (type) {
        case CTRL_C_EVENT:
        case CTRL_BREAK_EVENT:
        case CTRL_CLOSE_EVENT:
        case CTRL_SHUTDOWN_EVENT:
            if (StopSignal* s = g_console_stop.load()) {
                s->Request();
                return TRUE;
            }
            return FALSE;
        default:
            return FALSE;
    }
}

std::wstring CurrentExePath() {
    std::wstring buf(MAX_PATH, L'\0');
    for (;;) {
        const DWORD n = GetModuleFileNameW(nullptr, buf.data(), static_cast<DWORD>(buf.size()));
        if (n == 0) throw ServiceHostError("GetModuleFileName failed: " + Win32ErrorText(GetLastError()));
        if (n < buf.size()) {
            buf.resize(n);
            return buf;
        }
        buf.resize(buf.size() * 2);
    }
}

struct ScHandle {
    SC_HANDLE h;
    explicit ScHandle(SC_HANDLE handle) : h(handle) {}
    ~ScHandle() {
        if (h) CloseServiceHandle(h);
    }
    ScHandle(const ScHandle&) = delete;
    ScHandle& operator=(const ScHandle&) = delete;
};

const wchar_t* kEventLogKeyBase = L"SYSTEM\\CurrentControlSet\\Services\\EventLog\\Application\\";
// Ships with .NET Framework 4 on every supported Windows; maps every event ID to "%1".
const wchar_t* kEventMessageFile = L"%SystemRoot%\\Microsoft.NET\\Framework64\\v4.0.30319\\EventLogMessages.dll";

}  // namespace

// --- Install / uninstall --------------------------------------------------------------

void RegisterEventSourceKey(const std::string& source) {
    const std::wstring key = kEventLogKeyBase + Utf8ToWide(source);
    HKEY h = nullptr;
    LSTATUS st = RegCreateKeyExW(HKEY_LOCAL_MACHINE, key.c_str(), 0, nullptr, 0, KEY_SET_VALUE, nullptr, &h, nullptr);
    if (st != ERROR_SUCCESS) throw ServiceHostError("register Event Log source " + source + ": " + Win32ErrorText(st));
    const std::wstring file = kEventMessageFile;
    const DWORD types = EVENTLOG_ERROR_TYPE | EVENTLOG_WARNING_TYPE | EVENTLOG_INFORMATION_TYPE;
    st = RegSetValueExW(h, L"EventMessageFile", 0, REG_EXPAND_SZ, reinterpret_cast<const BYTE*>(file.c_str()),
                        static_cast<DWORD>((file.size() + 1) * sizeof(wchar_t)));
    if (st == ERROR_SUCCESS) {
        st = RegSetValueExW(h, L"TypesSupported", 0, REG_DWORD, reinterpret_cast<const BYTE*>(&types), sizeof(types));
    }
    RegCloseKey(h);
    if (st != ERROR_SUCCESS) throw ServiceHostError("register Event Log source " + source + ": " + Win32ErrorText(st));
}

void RemoveEventSourceKey(const std::string& source) {
    const std::wstring key = kEventLogKeyBase + Utf8ToWide(source);
    const LSTATUS st = RegDeleteKeyW(HKEY_LOCAL_MACHINE, key.c_str());
    if (st != ERROR_SUCCESS && st != ERROR_FILE_NOT_FOUND) {
        throw ServiceHostError("remove Event Log source " + source + ": " + Win32ErrorText(st));
    }
}

void InstallService(const ServiceInfo& base, const std::wstring& exe_path, int instance) {
    const ServiceInfo info = InstanceInfo(base, instance);
    ScHandle scm(OpenSCManagerW(nullptr, nullptr, SC_MANAGER_CREATE_SERVICE));
    if (!scm.h) throw ServiceHostError("open Service Control Manager: " + Win32ErrorText(GetLastError()));

    std::wstring cmd = L"\"" + exe_path + L"\"";
    if (instance > 1) cmd += L" --instance " + std::to_wstring(instance);
    ScHandle svc(CreateServiceW(scm.h, Utf8ToWide(info.name).c_str(), Utf8ToWide(info.display_name).c_str(),
                                SERVICE_ALL_ACCESS, SERVICE_WIN32_OWN_PROCESS, SERVICE_AUTO_START,
                                SERVICE_ERROR_NORMAL, cmd.c_str(), nullptr, nullptr,
                                L"MSMQ\0\0",  // start after MSMQ
                                nullptr,      // LocalSystem
                                nullptr));
    if (!svc.h) throw ServiceHostError("create service " + info.name + ": " + Win32ErrorText(GetLastError()));

    std::wstring desc = Utf8ToWide(info.description);
    SERVICE_DESCRIPTIONW sd{desc.data()};
    ChangeServiceConfig2W(svc.h, SERVICE_CONFIG_DESCRIPTION, &sd);

    // Recovery: the SCM restarts a service that crashes or stops itself with an error.
    const RecoveryPolicy policy = DefaultRecoveryPolicy();
    std::vector<SC_ACTION> actions;
    for (const auto delay : policy.restart_delays_ms) actions.push_back({SC_ACTION_RESTART, delay});
    SERVICE_FAILURE_ACTIONSW fa{};
    fa.dwResetPeriod = policy.reset_period_sec;
    fa.cActions = static_cast<DWORD>(actions.size());
    fa.lpsaActions = actions.data();
    if (!ChangeServiceConfig2W(svc.h, SERVICE_CONFIG_FAILURE_ACTIONS, &fa)) {
        throw ServiceHostError("set recovery actions of " + info.name + ": " + Win32ErrorText(GetLastError()));
    }
    SERVICE_FAILURE_ACTIONS_FLAG flag{policy.on_non_crash_failures ? TRUE : FALSE};
    if (!ChangeServiceConfig2W(svc.h, SERVICE_CONFIG_FAILURE_ACTIONS_FLAG, &flag)) {
        throw ServiceHostError("set recovery flag of " + info.name + ": " + Win32ErrorText(GetLastError()));
    }

    if (instance == 1) RegisterEventSourceKey("HarborClaims." + info.short_name);
}

void UninstallService(const ServiceInfo& base, int instance) {
    const ServiceInfo info = InstanceInfo(base, instance);
    ScHandle scm(OpenSCManagerW(nullptr, nullptr, SC_MANAGER_CONNECT));
    if (!scm.h) throw ServiceHostError("open Service Control Manager: " + Win32ErrorText(GetLastError()));
    ScHandle svc(OpenServiceW(scm.h, Utf8ToWide(info.name).c_str(), SERVICE_STOP | SERVICE_QUERY_STATUS | DELETE));
    if (!svc.h) {
        const DWORD err = GetLastError();
        if (err != ERROR_SERVICE_DOES_NOT_EXIST) {
            throw ServiceHostError("open service " + info.name + ": " + Win32ErrorText(err));
        }
    } else {
        SERVICE_STATUS st{};
        if (ControlService(svc.h, SERVICE_CONTROL_STOP, &st)) {
            for (int i = 0; i < 100 && st.dwCurrentState != SERVICE_STOPPED; ++i) {
                Sleep(100);
                if (!QueryServiceStatus(svc.h, &st)) break;
            }
        }
        if (!DeleteService(svc.h) && GetLastError() != ERROR_SERVICE_MARKED_FOR_DELETE) {
            throw ServiceHostError("delete service " + info.name + ": " + Win32ErrorText(GetLastError()));
        }
    }
    if (instance == 1) RemoveEventSourceKey("HarborClaims." + info.short_name);
}

// --- Entry point ------------------------------------------------------------------------

int RunServiceHost(const ServiceInfo& info, int argc, wchar_t** argv, WorkerFn worker) {
    std::vector<std::string> args;
    for (int i = 1; i < argc; ++i) args.push_back(WideToUtf8(argv[i]));
    const std::string exe = WideToUtf8(argv[0]);

    HostArgs parsed;
    try {
        parsed = ParseHostArgs(args);
    } catch (const std::invalid_argument& e) {
        std::cerr << e.what() << "\n\n" << HostUsage(exe);
        return 2;
    }
    const std::string config_path = parsed.config_path.value_or(kDefaultConfigPath);
    const ServiceInfo instance_info = InstanceInfo(info, parsed.instance);

    try {
        switch (parsed.mode) {
            case HostMode::Help:
                std::cout << HostUsage(exe);
                return 0;

            case HostMode::Install:
                if (parsed.config_path) {
                    std::cerr << "--config is not stored by --install; services read " << kDefaultConfigPath << "\n";
                    return 2;
                }
                InstallService(info, CurrentExePath(), parsed.instance);
                std::cout << "Installed service " << instance_info.name << "\n";
                return 0;

            case HostMode::Uninstall:
                UninstallService(info, parsed.instance);
                std::cout << "Removed service " << instance_info.name << "\n";
                return 0;

            case HostMode::Console: {
                StopSignal stop;
                g_console_stop = &stop;
                SetConsoleCtrlHandler(ConsoleCtrlHandler, TRUE);
                WorkerContext ctx{instance_info, config_path, true, stop, parsed.instance};
                const int rc = worker(ctx);
                SetConsoleCtrlHandler(ConsoleCtrlHandler, FALSE);
                g_console_stop = nullptr;
                return rc;
            }

            case HostMode::Service: {
                g_host.info = &instance_info;
                g_host.instance = parsed.instance;
                g_host.worker = std::move(worker);
                g_host.config_path = config_path;
                std::wstring name = Utf8ToWide(info.name);
                SERVICE_TABLE_ENTRYW table[] = {{name.data(), ServiceMain}, {nullptr, nullptr}};
                if (!StartServiceCtrlDispatcherW(table)) {
                    const DWORD err = GetLastError();
                    if (err == ERROR_FAILED_SERVICE_CONTROLLER_CONNECT) {
                        std::cerr << "Not started by the Service Control Manager.\n\n" << HostUsage(exe);
                        return 2;
                    }
                    std::cerr << "StartServiceCtrlDispatcher failed: " << Win32ErrorText(err) << "\n";
                    return 1;
                }
                return g_host.exit_code;
            }
        }
    } catch (const std::exception& e) {
        std::cerr << "Error: " << e.what() << "\n";
        return 1;
    }
    return 1;
}

}  // namespace hc
