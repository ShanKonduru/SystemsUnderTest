using HarborMutual.Services.Kit;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;

namespace HarborMutual.Services.Relay;

/// <summary>Takes queue files (FileSystemWatcher plus a scan every --poll-ms) and sends what is due: SMS whose quiet
/// hours are over and retries whose time has come. Deferred and retrying messages live in the record, so a restart
/// picks them up again.</summary>
public sealed class RelayWorker(RelayService svc, ServiceContext ctx, ILogger<RelayWorker> log) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stop)
    {
        if (ctx.Defects.Has("deferred_lost_on_restart")) svc.Forget(svc.Deferred());
        using var signal = new SemaphoreSlim(0, 1);
        void Poke(object? sender, FileSystemEventArgs e)
        {
            try
            {
                signal.Release();
            }
            catch (SemaphoreFullException)
            {
            }
        }
        using var watcher = new FileSystemWatcher(ctx.Folder("queue"))
        {
            NotifyFilter = NotifyFilters.FileName | NotifyFilters.LastWrite | NotifyFilters.Size,
        };
        watcher.Created += Poke;
        watcher.Changed += Poke;
        watcher.Renamed += Poke;
        watcher.EnableRaisingEvents = true;

        var pollMs = ctx.Options.Int("poll-ms");
        while (!stop.IsCancellationRequested)
        {
            foreach (var path in svc.Queued())
                if (!await Step(() => svc.TakeFile(path), stop)) break;
            foreach (var id in svc.Due())
                if (!await Step(() => svc.Deliver(id), stop)) break;
            try
            {
                await signal.WaitAsync(pollMs, stop);
            }
            catch (OperationCanceledException)
            {
                break;
            }
        }
    }

    /// <summary>One item under the work lock; false once the service is stopping.</summary>
    async Task<bool> Step(Action action, CancellationToken stop)
    {
        if (stop.IsCancellationRequested) return false;
        try
        {
            await ctx.Work.WaitAsync(stop);
        }
        catch (OperationCanceledException)
        {
            return false;
        }
        try
        {
            action();
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            log.LogWarning("Relay step failed: {Error}", e.Message);
        }
        finally
        {
            ctx.Work.Release();
        }
        return true;
    }
}

/// <summary>Takes requests from the &lt;prefix&gt;.notifications queue, one MSMQ transaction each.</summary>
public sealed class NotificationQueueWorker(RelayService svc, ServiceContext ctx, ILogger<NotificationQueueWorker> log)
    : QueueConsumer(ctx, log)
{
    protected override string QueueName => RelayService.NotificationsQueue;
    protected override int RetryMs => Ctx.Options.Int("poll-ms");

    protected override bool Handle(QueueMessage message, MsmqTransaction tx) => svc.TakeQueued(message);
}
