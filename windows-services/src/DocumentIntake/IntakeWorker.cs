using HarborMutual.Services.Kit;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;

namespace HarborMutual.Services.Intake;

/// <summary>Watches the inbox (FileSystemWatcher, plus a scan every --poll-ms) and files one document at a time. On
/// stop it finishes the document in hand and leaves the rest in the inbox for the next start.</summary>
public sealed class IntakeWorker(IntakeService svc, ServiceContext ctx, ILogger<IntakeWorker> log) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stop)
    {
        var inbox = ctx.Folder("inbox");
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
        using var watcher = new FileSystemWatcher(inbox)
        {
            NotifyFilter = NotifyFilters.FileName | NotifyFilters.LastWrite | NotifyFilters.Size,
        };
        watcher.Created += Poke;
        watcher.Changed += Poke;
        watcher.Renamed += Poke;
        watcher.EnableRaisingEvents = true;

        var skip = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        if (ctx.Defects.Has("backlog_ignored"))
            foreach (var path in svc.Waiting()) skip.Add(Path.GetFileName(path));
        log.LogInformation("Watching {Inbox}", inbox);

        var pollMs = ctx.Options.Int("poll-ms");
        while (!stop.IsCancellationRequested)
        {
            foreach (var path in svc.Waiting())
            {
                if (stop.IsCancellationRequested) break;
                if (skip.Contains(Path.GetFileName(path))) continue;
                try
                {
                    await ctx.Work.WaitAsync(stop);
                }
                catch (OperationCanceledException)
                {
                    break;
                }
                try
                {
                    if (svc.Handle(path)) log.LogInformation("Filed {File}", Path.GetFileName(path));
                }
                catch (Exception e) when (e is IOException or UnauthorizedAccessException)
                {
                    log.LogWarning("Could not file {File}: {Error}", Path.GetFileName(path), e.Message);
                }
                finally
                {
                    ctx.Work.Release();
                }
            }
            try
            {
                await signal.WaitAsync(pollMs, stop);
            }
            catch (OperationCanceledException)
            {
                break;
            }
        }
        log.LogInformation("Intake stopped; {Count} file(s) left in the inbox", svc.Waiting().Count());
    }
}

/// <summary>Takes documents from the &lt;prefix&gt;.documents queue, each in its own MSMQ transaction together with its
/// outcome message.</summary>
public sealed class DocumentQueueWorker(IntakeService svc, ServiceContext ctx, ILogger<DocumentQueueWorker> log)
    : QueueConsumer(ctx, log)
{
    protected override string QueueName => IntakeService.DocumentsQueue;

    protected override bool Handle(QueueMessage message, MsmqTransaction tx)
    {
        svc.HandleQueued(message, tx);
        log.LogInformation("Filed queued document {Label}", message.Label);
        return true;
    }
}
