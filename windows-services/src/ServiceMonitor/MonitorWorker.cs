using HarborMutual.Services.Kit;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;

namespace HarborMutual.Services.Monitor;

/// <summary>A round of checks every --interval-ms: all targets at once, each with its own timeout, so one hung target
/// can't hold up the others.</summary>
public sealed class MonitorWorker(MonitorService svc, ServiceContext ctx, ILogger<MonitorWorker> log) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stop)
    {
        svc.SyncTargets();
        var interval = ctx.Options.Int("interval-ms");
        var timeout = TimeSpan.FromMilliseconds(ctx.Options.Int("timeout-ms"));
        log.LogInformation("Watching {Count} target(s)", svc.Targets().Count);
        while (!stop.IsCancellationRequested)
        {
            var targets = svc.Targets();
            try
            {
                if (ctx.Defects.Has("no_check_timeout"))
                    foreach (var (name, endpoint) in targets) await svc.CheckAsync(name, endpoint, null, stop);
                else
                    await Task.WhenAll(targets.Select(t => svc.CheckAsync(t.Name, t.Endpoint, timeout, stop)));
                await Task.Delay(interval, stop);
            }
            catch (OperationCanceledException)
            {
                break;
            }
            catch (IOException e)
            {
                log.LogError("Check round failed: {Error}", e.Message);
            }
        }
    }
}
