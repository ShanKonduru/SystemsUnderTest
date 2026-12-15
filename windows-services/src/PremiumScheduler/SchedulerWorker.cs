using HarborMutual.Services.Kit;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;

namespace HarborMutual.Services.Scheduler;

/// <summary>Fires the billing run when the service clock passes --run-at. On start, a day whose run was missed while
/// the service was stopped (the clock is past --run-at and today has no scheduled run) is caught up once.</summary>
public sealed class SchedulerWorker(SchedulerService svc, ServiceContext ctx, ILogger<SchedulerWorker> log) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stop)
    {
        var now = ctx.Clock.Now;
        var today = DateOnly.FromDateTime(now);
        if (!ctx.Defects.Has("no_catch_up") && svc.LastScheduledRun < today &&
            TimeOnly.FromDateTime(now) >= svc.RunAt)
            await RunAsync(RunTrigger.CatchUp, stop);

        var previous = ctx.Clock.Now;
        while (!stop.IsCancellationRequested)
        {
            try
            {
                await Task.Delay(250, stop);
            }
            catch (OperationCanceledException)
            {
                break;
            }
            now = ctx.Clock.Now;
            if (now >= previous)
            {
                var due = Rules.NextRun(previous, svc.RunAt);
                if (due <= now && svc.LastScheduledRun != DateOnly.FromDateTime(due))
                    await RunAsync(RunTrigger.Scheduled, stop);
            }
            previous = now;   // the clock moved back (POST /sandbox/clock): start counting from here
        }
    }

    async Task RunAsync(RunTrigger trigger, CancellationToken stop)
    {
        try
        {
            await ctx.Work.WaitAsync(stop);
        }
        catch (OperationCanceledException)
        {
            return;
        }
        try
        {
            var run = svc.Run(trigger);
            log.LogInformation("Billing run {Run} ({Trigger}): {Invoices} invoice(s), {Fees} late fee(s), total {Total}",
                               run.Id, trigger, run.Invoices.Count, run.LateFees.Count, run.Total);
        }
        catch (IOException e)
        {
            log.LogError("Billing run failed: {Error}", e.Message);
        }
        finally
        {
            ctx.Work.Release();
        }
    }
}

/// <summary>Takes payments from the &lt;prefix&gt;.billing.payments queue, one MSMQ transaction each.</summary>
public sealed class PaymentQueueWorker(SchedulerService svc, ServiceContext ctx, ILogger<PaymentQueueWorker> log)
    : QueueConsumer(ctx, log)
{
    protected override string QueueName => SchedulerService.PaymentsQueue;

    protected override bool Handle(QueueMessage message, MsmqTransaction tx)
    {
        svc.PayQueued(message);
        return true;
    }
}
