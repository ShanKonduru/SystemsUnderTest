// ClaimAdjudicatorSvc (HarborClaimAdjudicator) - DESIGN.md section 6.3, "pricing & payment".
//
//   ClaimAdjudicatorSvc.exe --console [--config <path>]   run in the foreground
//   ClaimAdjudicatorSvc.exe --install | --uninstall       register / remove the service (admin)
#include <windows.h>

#include <iostream>

#include "adjudicator_handler.h"
#include "claim_store.h"
#include "config.h"
#include "heartbeat.h"
#include "logger.h"
#include "message_loop.h"
#include "msmq.h"
#include "service_host.h"

using namespace hc;

namespace {

const ServiceInfo kInfo{
    "HarborClaimAdjudicator",
    "Harbor Claim Adjudicator",
    "Prices validated claims from harbor.claims.adjudicate, applies deductibles and publishes results to harbor.claims.result.",
    adjudicator::kService,
};

// Exit codes: 0 clean stop, 1 fatal runtime error, 3 bad or missing configuration.
int Worker(WorkerContext& ctx) {
    Config config;
    try {
        config = Config::Load(ctx.config_path);
    } catch (const std::exception& e) {
        std::cerr << "Adjudicator: " << e.what() << "\n";
        return 3;
    }

    LoggerOptions lo;
    lo.service = ctx.instance_name();  // "Validator-2": its own log file (section 7)
    lo.event_source = "HarborClaims." + ctx.info.short_name;
    lo.log_dir = config.log_dir;
    lo.level = ParseLogLevel(config.log_level);
    lo.console = ctx.console;
    Logger log(lo);

    try {
        auto store = SqliteClaimStore::Open(config.db_path);
        auto input = MsmqQueue::Open(config.queue_adjudicate, QueueAccess::Receive);
        MsmqOutput output;
        output.AddRoute(Route::Result, MsmqQueue::Open(config.queue_result, QueueAccess::Send));
        output.AddRoute(Route::Error, MsmqQueue::Open(config.queue_error, QueueAccess::Send));

        HeartbeatWriter heartbeat(*store, ctx.instance_name(), HC_VERSION, config.heartbeat_sec * 1000LL);
        adjudicator::AdjudicatorHandler handler(*store, config.queue_adjudicate, log);
        handler.SetDefects(config.defects);
        if (!config.defects.empty()) log.Warn("PLANTED DEFECTS are ON: " + config.defects.ToString());

        heartbeat.Start();
        log.Notice("started (pid " + std::to_string(GetCurrentProcessId()) + ", version " HC_VERSION ", input " +
                   config.queue_adjudicate + ", config " + ctx.config_path + ")");

        AttemptTracker attempts(*store, ctx.info.short_name, config.queue_adjudicate, config.max_attempts, log);
        MessageLoopOptions loop;
        loop.attempts = &attempts;
        if (config.CrashAfterDbCommit()) {
            loop.after_handle = CrashAfterDbCommitHook(log);
            log.Warn("TEST HOOK crash_after_db_commit is ON: the service exits after every database commit");
        }

        FaultInjector faults(config.FailSends(), config.FailCommits(),
                             static_cast<std::uint32_t>(config.DelayBeforeCommitMs()), log);
        if (faults.active()) {
            output.SetBeforeSend([&faults](Route r) { faults.BeforeSend(r); });
            loop.before_commit = [&faults](const ReceivedMessage& m) { faults.BeforeCommit(m); };
            log.Warn("TEST HOOKS fault injection is ON: " + faults.Describe());
        }

        RunMessageLoop(input, output, handler, heartbeat, log, ctx.stop, loop);

        heartbeat.WriteNow("STOPPED");
        log.Notice("stopped (processed " + std::to_string(heartbeat.processed()) + ", failed " +
                   std::to_string(heartbeat.failed()) + ")");
        return 0;
    } catch (const std::exception& e) {
        log.Error(std::string("fatal: ") + e.what());
        return 1;
    }
}

}  // namespace

int wmain(int argc, wchar_t** argv) { return RunServiceHost(kInfo, argc, argv, Worker); }
