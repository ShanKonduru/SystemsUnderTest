// ClaimValidatorSvc (HarborClaimValidator) - DESIGN.md section 6.2, "business rules".
//
//   ClaimValidatorSvc.exe --console [--config <path>]   run in the foreground
//   ClaimValidatorSvc.exe --install | --uninstall       register / remove the service (admin)
#include <windows.h>

#include <iostream>

#include "claim_store.h"
#include "config.h"
#include "heartbeat.h"
#include "logger.h"
#include "message_loop.h"
#include "msmq.h"
#include "service_host.h"
#include "validator_handler.h"

using namespace hc;

namespace {

const ServiceInfo kInfo{
    "HarborClaimValidator",
    "Harbor Claim Validator",
    "Applies the business rules to claims from harbor.claims.validate and sends them to adjudication or the result queue.",
    validator::kService,
};

// Exit codes: 0 clean stop, 1 fatal runtime error, 3 bad or missing configuration.
int Worker(WorkerContext& ctx) {
    Config config;
    try {
        config = Config::Load(ctx.config_path);
    } catch (const std::exception& e) {
        std::cerr << "Validator: " << e.what() << "\n";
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
        auto input = MsmqQueue::Open(config.queue_validate, QueueAccess::Receive);
        MsmqOutput output;
        output.AddRoute(Route::Adjudicate, MsmqQueue::Open(config.queue_adjudicate, QueueAccess::Send));
        output.AddRoute(Route::Result, MsmqQueue::Open(config.queue_result, QueueAccess::Send));
        output.AddRoute(Route::Error, MsmqQueue::Open(config.queue_error, QueueAccess::Send));

        HeartbeatWriter heartbeat(*store, ctx.instance_name(), HC_VERSION, config.heartbeat_sec * 1000LL);
        validator::RuleSettings rules{config.timely_filing_days, config.max_billed_cents, config.defects};
        if (!config.defects.empty()) log.Warn("PLANTED DEFECTS are ON: " + config.defects.ToString());
        validator::ValidatorHandler handler(*store, config.queue_validate, rules, log);

        heartbeat.Start();
        log.Notice("started (pid " + std::to_string(GetCurrentProcessId()) + ", version " HC_VERSION ", input " +
                   config.queue_validate + ", timely_filing_days " + std::to_string(rules.timely_filing_days) +
                   ", max_billed_cents " + std::to_string(rules.max_billed_cents) + ", config " + ctx.config_path +
                   ")");

        AttemptTracker attempts(*store, ctx.info.short_name, config.queue_validate, config.max_attempts, log);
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
