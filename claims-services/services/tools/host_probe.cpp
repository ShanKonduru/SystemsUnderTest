// hc_host_probe - the smallest possible Harbor service.
//
// It processes no messages. It runs the shared skeleton end to end (service host,
// config, logger, ClaimStore, heartbeat) so that the skeleton can be tested before
// the real services exist, both in --console mode and under the SCM.
#include <windows.h>

#include <iostream>

#include "claim_store.h"
#include "config.h"
#include "heartbeat.h"
#include "logger.h"
#include "service_host.h"

using namespace hc;

namespace {

const ServiceInfo kInfo{
    "HCHostProbe",
    "Harbor Host Probe (test)",
    "Test-only service that exercises the Harbor service skeleton.",
    "HostProbe",
};

int Worker(WorkerContext& ctx) {
    Config config;
    try {
        config = Config::Load(ctx.config_path);
    } catch (const std::exception& e) {
        std::cerr << "HostProbe: " << e.what() << "\n";
        return 3;
    }

    LoggerOptions lo;
    lo.service = ctx.info.short_name;
    lo.log_dir = config.log_dir;
    lo.level = ParseLogLevel(config.log_level);
    lo.console = ctx.console;
    Logger log(lo);

    try {
        auto store = SqliteClaimStore::Open(config.db_path);
        HeartbeatWriter hb(*store, ctx.info.short_name, HC_VERSION, config.heartbeat_sec * 1000LL);
        hb.Start();
        log.Notice("started (pid " + std::to_string(GetCurrentProcessId()) + ", config " + ctx.config_path + ")");

        while (!ctx.stop.WaitFor(200)) {
            hb.TickIfDue();
        }

        hb.WriteNow("STOPPED");
        log.Notice("stopped");
        return 0;
    } catch (const std::exception& e) {
        log.Error(std::string("fatal: ") + e.what());
        return 1;
    }
}

}  // namespace

int wmain(int argc, wchar_t** argv) { return RunServiceHost(kInfo, argc, argv, Worker); }
