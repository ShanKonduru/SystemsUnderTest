// Windows service host shared by all services - DESIGN.md section 6.
//
//   <exe>                       started by the SCM as a service
//   <exe> --console             run in the foreground (Ctrl+C / Ctrl+Break stop it)
//   <exe> --install             register the service and its Event Log source (admin)
//   <exe> --uninstall           stop and remove the service and its Event Log source (admin)
//   <exe> ... --config <path>   use another config.ini (default C:\ProgramData\HarborClaims\config.ini)
//   <exe> ... --instance <n>    run as instance n (2-99) of the service, competing for the same input
//                               queue (DESIGN.md section 7, "Concurrency"); --install registers it as
//                               "<name>_<n>". Instance 1 (the default) is the ordinary service.
#pragma once

#include <functional>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>

namespace hc {

enum class HostMode { Service, Console, Install, Uninstall, Help };

inline constexpr int kMaxInstance = 99;

struct HostArgs {
    HostMode mode = HostMode::Service;
    std::optional<std::string> config_path;
    int instance = 1;
};

// Throws std::invalid_argument for unknown or conflicting arguments.
HostArgs ParseHostArgs(const std::vector<std::string>& args);

std::string HostUsage(const std::string& exe_name);

// Manual-reset "stop requested" flag that a worker can poll or wait on.
class StopSignal {
public:
    StopSignal();
    ~StopSignal();
    StopSignal(const StopSignal&) = delete;
    StopSignal& operator=(const StopSignal&) = delete;

    void Request();
    bool Requested() const;
    // Waits up to timeout_ms; returns true if stop was requested.
    bool WaitFor(unsigned long timeout_ms) const;

private:
    void* event_;  // HANDLE
};

struct ServiceInfo {
    std::string name;          // SCM name, e.g. "HarborClaimIntake"
    std::string display_name;  // "Harbor Claim Intake"
    std::string description;
    std::string short_name;    // "Intake": Event Log source "HarborClaims.Intake", log file "intake.log"
};

// The SCM registration of instance n: instance 1 is `info` itself; instance n >= 2 is
// "<name>_<n>" / "<display name> #<n>". short_name stays the same, so the Event Log source,
// claim_events.service and the poison-message attempt counts are shared by every instance.
ServiceInfo InstanceInfo(const ServiceInfo& info, int instance);

// The name that tells one running instance from another: its service_heartbeats row and its
// log file. "Intake" for instance 1, "Intake-2" for instance 2.
std::string InstanceName(const std::string& short_name, int instance);

struct WorkerContext {
    const ServiceInfo& info;
    std::string config_path;
    bool console;
    StopSignal& stop;
    int instance = 1;

    std::string instance_name() const { return InstanceName(info.short_name, instance); }
};

// The service's main loop. Returns the process exit code (0 = clean stop).
using WorkerFn = std::function<int(WorkerContext&)>;

// Parses the command line and runs the requested mode. Use from wmain().
int RunServiceHost(const ServiceInfo& info, int argc, wchar_t** argv, WorkerFn worker);

// Admin operations, also used by RunServiceHost for --install / --uninstall.
// What the SCM does when a service fails (DESIGN.md section 11, "Recovery"): restart it
// after each delay in turn (the last one repeats for later failures), and forget earlier
// failures after reset_period_sec without one. on_non_crash_failures: a service that stops
// itself with a non-zero exit code (a fatal error, e.g. MSMQ gone) counts as a failure too,
// not only a crash. A stop requested through the SCM exits with 0 and is never restarted.
struct RecoveryPolicy {
    std::vector<unsigned long> restart_delays_ms;
    unsigned long reset_period_sec = 0;
    bool on_non_crash_failures = false;
};
RecoveryPolicy DefaultRecoveryPolicy();

// `info` is the base registration; instance n >= 2 is registered as InstanceInfo(info, n) and
// started with "--instance n". Only instance 1 registers / removes the shared Event Log source.
void InstallService(const ServiceInfo& info, const std::wstring& exe_path, int instance = 1);
void UninstallService(const ServiceInfo& info, int instance = 1);
void RegisterEventSourceKey(const std::string& source);
void RemoveEventSourceKey(const std::string& source);

class ServiceHostError : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

}  // namespace hc
