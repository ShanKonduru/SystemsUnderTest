using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;

namespace HarborMutual.Services.Kit;

/// <summary>Takes the messages of one MSMQ queue, one at a time, each in a transaction of its own under the service's
/// work lock (so a reset or a stop never lands mid-message). Handle returns true to commit: the message is gone and
/// what Handle sent inside the transaction goes out; false aborts it: the message goes back to the front of the queue
/// and is tried again after --poll-ms. With MSMQ off or unavailable it does nothing.</summary>
public abstract class QueueConsumer(ServiceContext context, ILogger log) : BackgroundService
{
    protected ServiceContext Ctx { get; } = context;

    protected abstract string QueueName { get; }
    protected virtual int RetryMs => 1000;

    protected abstract bool Handle(QueueMessage message, MsmqTransaction tx);

    protected override async Task ExecuteAsync(CancellationToken stop)
    {
        if (!Ctx.Msmq.On) return;
        MsmqQueue? queue = null;
        try
        {
            while (!stop.IsCancellationRequested)
            {
                var pause = false;
                try
                {
                    queue ??= Ctx.Msmq.OpenToReceive(QueueName);
                    var q = queue;
                    if (!await Task.Run(() => q.Peek(TimeSpan.FromMilliseconds(250)), stop)) continue;
                    await Ctx.Work.WaitAsync(stop);
                    try
                    {
                        using var tx = Ctx.Msmq.Begin();
                        if (q.Receive(tx) is { } message)
                        {
                            if (Handle(message, tx)) tx.Commit();
                            else
                            {
                                tx.Abort();
                                pause = true;
                            }
                        }
                    }
                    finally
                    {
                        Ctx.Work.Release();
                    }
                }
                catch (OperationCanceledException)
                {
                    break;
                }
                catch (Exception e) when (e is MsmqException or IOException or UnauthorizedAccessException)
                {
                    log.LogWarning("Queue {Queue}: {Error}", QueueName, e.Message);
                    queue?.Dispose();
                    queue = null;
                    pause = true;
                }
                if (pause)
                {
                    try
                    {
                        await Task.Delay(RetryMs, stop);
                    }
                    catch (OperationCanceledException)
                    {
                        break;
                    }
                }
            }
        }
        finally
        {
            queue?.Dispose();
        }
    }
}
