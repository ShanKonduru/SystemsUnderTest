// ClaimFileIngestSvc (HarborClaimFileIngest) - DESIGN.md section 6.4, the "file drop".
//
//   ClaimFileIngestSvc.exe --console [--config <path>]   run in the foreground
//   ClaimFileIngestSvc.exe --install | --uninstall       register / remove the service (admin)
#include <windows.h>

#include <iostream>

#include "claim_store.h"
#include "config.h"
#include "heartbeat.h"
#include "ingestor.h"
#include "logger.h"
#include "message_loop.h"
#include "msmq.h"
#include "service_host.h"
#include "util.h"

using namespace hc;

namespace {

const ServiceInfo kInfo{
    "HarborClaimFileIngest",
    "Harbor Claim File Ingest",
    "Reads X12 837P claim files dropped into the EDI inbox and sends their claims to harbor.claims.intake.",
    "FileIngest",
};

void TickHeartbeat(HeartbeatWriter& heartbeat, Logger& log) {
    try {
        heartbeat.TickIfDue();
    } catch (const std::exception& e) {
        log.Warn(std::string("heartbeat write failed: ") + e.what());
    }
}

// Exit codes: 0 clean stop, 1 fatal runtime error, 3 bad or missing configuration.
int Worker(WorkerContext& ctx) {
    Config config;
    try {
        if (ctx.instance != 1) {
            std::cerr << "FileIngest: --instance is not supported; one ClaimFileIngestSvc owns the inbox "
                         "(DESIGN.md section 7)\n";
            return 3;
        }
        config = Config::Load(ctx.config_path);
    } catch (const std::exception& e) {
        std::cerr << "FileIngest: " << e.what() << "\n";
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
        ingest::MsmqClaimSink sink(MsmqQueue::Open(config.queue_intake, QueueAccess::Send));

        ingest::Settings settings;
        settings.inbox = Utf8ToWide(config.ingest_inbox_dir);
        settings.processing = Utf8ToWide(config.ingest_processing_dir);
        settings.archive = Utf8ToWide(config.ingest_archive_dir);
        settings.rejected = Utf8ToWide(config.ingest_rejected_dir);
        settings.patterns = ingest::SplitPatterns(config.ingest_file_patterns);
        settings.max_file_bytes = config.ingest_max_file_bytes;
        settings.max_claims_per_file = config.ingest_max_claims_per_file;

        ingest::FileIngestor ingestor(*store, sink, log, settings);
        if (config.CrashAfterQueueCommit()) {
            ingestor.SetAfterQueueCommit([&log](const std::string& stored_name) {
                log.Error("TEST HOOK crash_after_queue_commit: terminating after the MSMQ commit of " + stored_name +
                          ", before the database commit");
                TerminateProcess(GetCurrentProcess(), kCrashHookExitCode);
            });
            log.Warn("TEST HOOK crash_after_queue_commit is ON: the service exits after sending each file's claims");
        }
        ingestor.EnsureFolders();

        HeartbeatWriter heartbeat(*store, ctx.info.short_name, HC_VERSION, config.heartbeat_sec * 1000LL);
        heartbeat.Start();
        log.Notice("started (pid " + std::to_string(GetCurrentProcessId()) + ", version " HC_VERSION ", inbox " +
                   config.ingest_inbox_dir + ", output " + config.queue_intake + ", config " + ctx.config_path + ")");

        const auto stop_requested = [&ctx] { return ctx.stop.Requested(); };
        while (!ctx.stop.Requested()) {
            try {
                for (const auto& r : ingestor.Poll(stop_requested)) {
                    heartbeat.RecordProcessed();
                    if (r.status == ingest_status::kRejected) heartbeat.RecordFailed();
                }
            } catch (const std::exception& e) {
                // e.g. a folder that cannot be listed: log it and try again on the next poll
                log.Error(std::string("poll failed: ") + e.what());
            }
            TickHeartbeat(heartbeat, log);
            ctx.stop.WaitFor(static_cast<unsigned long>(config.ingest_poll_sec) * 1000UL);
        }

        heartbeat.WriteNow("STOPPED");
        log.Notice("stopped (files " + std::to_string(heartbeat.processed()) + ", rejected " +
                   std::to_string(heartbeat.failed()) + ")");
        return 0;
    } catch (const std::exception& e) {
        log.Error(std::string("fatal: ") + e.what());
        return 1;
    }
}

}  // namespace

int wmain(int argc, wchar_t** argv) { return RunServiceHost(kInfo, argc, argv, Worker); }
