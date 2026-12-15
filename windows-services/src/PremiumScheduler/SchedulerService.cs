using System.Globalization;
using HarborMutual.Services.Kit;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.DependencyInjection;

namespace HarborMutual.Services.Scheduler;

/// <summary>The nightly billing run: at --run-at every day it invoices the installments falling due within
/// --lead-days and charges late fees, writing each invoice to data\invoices and the run to scheduler.json. Over MSMQ it
/// sends each run's invoices to &lt;prefix&gt;.billing.invoices and a payment reminder per installment to the
/// Notification Relay's &lt;prefix&gt;.notifications, and takes payments from &lt;prefix&gt;.billing.payments.</summary>
public sealed class SchedulerService : HarborService<SchedulerRecord>
{
    public override string Name => "PremiumScheduler";
    public override string ServiceName => "HarborPremiumScheduler";
    public override string DisplayName => "Harbor Mutual Premium Scheduler";
    public override string Description => "Issues premium installment invoices and late fees in a nightly billing run";
    public override string Prefix => "SCHEDULER";
    public override int DefaultPort => 8722;
    public override string DefaultClock => "2026-11-03T01:00:00";
    public override IReadOnlyList<string> KnownDefects => Rules.Defects;
    protected override string RecordFile => "scheduler.json";
    protected override IEnumerable<string> WorkFolders => ["invoices"];

    public override IEnumerable<OptionDef> ExtraOptions =>
    [
        OptionDef.TimeOfDay("run-at", "02:00", "Time of the daily billing run on the service clock"),
        OptionDef.Int("lead-days", 14, 0, 90, "Invoice installments falling due within this many days"),
    ];

    public const string PaymentsQueue = "billing.payments", InvoicesQueue = "billing.invoices",
                        NotificationsQueue = "notifications";

    public override IReadOnlyList<QueueSpec> Queues =>
    [
        new(PaymentsQueue, QueueRole.In, true, "Payments: {\"invoice_id\", \"amount\"}"),
        new(InvoicesQueue, QueueRole.Out, true, "Every invoice a run issues, once: label = invoice id"),
        new(NotificationsQueue, QueueRole.Out, false, "Payment reminders for the Notification Relay (payment_reminder)"),
    ];

    protected override SchedulerRecord Seed() => Scheduler.Seed.Record();

    public TimeOnly RunAt => Ctx.Options.Time("run-at");
    public DateOnly? LastScheduledRun => Store.Read(r => r.LastScheduledRun);

    /// <summary>One billing run on the service clock's day. Scheduled and catch-up runs mark the day as done.</summary>
    public BillingRun Run(RunTrigger trigger)
    {
        var now = Ctx.Clock.Now;
        var today = DateOnly.FromDateTime(now);
        var lead = Ctx.Options.Int("lead-days");
        var run = Store.Update(r =>
        {
            var issued = Rules.InstallmentsDue(r, today, lead, Has).ToList();
            issued.AddRange(Rules.LateFeesDue(r, today, Has));
            var id = "RUN-" + (r.Runs.Count + 1).ToString("D4", CultureInfo.InvariantCulture);
            foreach (var inv in issued)
            {
                inv.IssuedAt = now;
                inv.RunId = id;
                r.Invoices.Add(inv);
            }
            var billing = new BillingRun
            {
                Id = id, Trigger = trigger, Day = today, StartedAt = now,
                Invoices = issued.Where(i => i.Kind == InvoiceKind.Installment).Select(i => i.Id).ToList(),
                LateFees = issued.Where(i => i.Kind == InvoiceKind.LateFee).Select(i => i.Id).ToList(),
                Total = issued.Sum(i => i.Amount),
            };
            r.Runs.Add(billing);
            if (trigger != RunTrigger.Manual) r.LastScheduledRun = today;
            r.Activity.Add(new Activity
            {
                At = now, Kind = "billing_run",
                Detail = new { run_id = id, trigger, invoices = billing.Invoices.Count, late_fees = billing.LateFees.Count },
            });
            return billing;
        });
        foreach (var id in run.Invoices.Concat(run.LateFees))
        {
            var inv = Store.Read(r => r.Invoices.First(i => i.Id == id));
            File.WriteAllText(Ctx.PathIn("invoices", id + ".json"), Json.Serialize(inv));
        }
        Publish(run);
        return run;
    }

    /// <summary>The run's invoices to the invoices queue and their reminders to the relay, in one MSMQ transaction:
    /// all of them go out or none does. A failure is recorded (run_not_published); the run itself stands.</summary>
    void Publish(BillingRun run)
    {
        if (!Ctx.Msmq.On) return;
        var (feed, policies) = Store.Read(r => (Rules.Feed(r, run, Has), r.Policies.ToDictionary(p => p.PolicyId)));
        var reminders = 0;
        try
        {
            using var tx = Ctx.Msmq.Begin();
            foreach (var inv in feed)
            {
                Ctx.Msmq.Send(InvoicesQueue, inv.Id, Json.Serialize(inv), tx);
                var policy = policies[inv.PolicyId];
                if (inv.Kind != InvoiceKind.Installment || policy.Email is null) continue;
                var reminder = new
                {
                    template = "payment_reminder",
                    to = policy.Email,
                    data = new Dictionary<string, string>
                    {
                        ["name"] = policy.Holder,
                        ["amount"] = inv.Amount.ToString("0.00", CultureInfo.InvariantCulture),
                        ["policy_id"] = policy.PolicyId,
                        ["due_date"] = inv.DueDate.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture),
                    },
                };
                Ctx.Msmq.Send(NotificationsQueue, inv.Id, Json.Serialize(reminder), tx);
                reminders++;
            }
            tx.Commit();
            Log("run_published", new { run_id = run.Id, invoices = feed.Count, reminders });
        }
        catch (MsmqException e)
        {
            Log("run_not_published", new { run_id = run.Id, error = e.Message });
        }
    }

    /// <summary>Applies one payment (API or queue) and records it, applied or refused.</summary>
    public Payment Pay(string source, string? invoiceId, decimal? amount, string? queueMessageId, string? malformed = null)
    {
        var now = Ctx.Clock.Now;
        return Store.Update(r =>
        {
            var inv = r.Invoices.FirstOrDefault(i => i.Id == invoiceId);
            var reason = malformed ?? Rules.Refusal(inv, amount ?? 0m);
            var pay = new Payment
            {
                Id = "PAY-" + (r.Payments.Count + 1).ToString("D6", CultureInfo.InvariantCulture),
                Source = source, InvoiceId = invoiceId, Amount = amount, At = now, QueueMessageId = queueMessageId,
                Status = reason is null ? PaymentStatus.Applied : PaymentStatus.Refused, Reason = reason,
            };
            r.Payments.Add(pay);
            if (reason is null)
            {
                inv!.Status = InvoiceStatus.Paid;
                inv.PaidAt = now;
                r.Activity.Add(new Activity { At = now, Kind = "payment", Detail = new { invoice_id = inv.Id, amount = inv.Amount, source } });
            }
            else
            {
                r.Activity.Add(new Activity { At = now, Kind = "payment_refused", Detail = new { payment_id = pay.Id, invoice_id = invoiceId, reason, source } });
            }
            return pay;
        });
    }

    /// <summary>A payment from the payments queue; one already taken (a redelivery) is only taken off the queue.</summary>
    public void PayQueued(QueueMessage message)
    {
        if (Store.Read(r => r.Payments.Any(p => p.QueueMessageId == message.Id))) return;
        string? invoiceId = null;
        decimal? amount = null;
        try
        {
            using var doc = System.Text.Json.JsonDocument.Parse(message.Body);
            var root = doc.RootElement;
            if (root.ValueKind == System.Text.Json.JsonValueKind.Object)
            {
                if (root.TryGetProperty("invoice_id", out var i) && i.ValueKind == System.Text.Json.JsonValueKind.String)
                    invoiceId = i.GetString();
                if (root.TryGetProperty("amount", out var a) && a.ValueKind == System.Text.Json.JsonValueKind.Number &&
                    a.TryGetDecimal(out var d))
                    amount = d;
            }
        }
        catch (System.Text.Json.JsonException)
        {
        }
        Pay("msmq", invoiceId, amount, message.Id, invoiceId is null || amount is null ? "malformed" : null);
    }

    public override void Configure(IServiceCollection services)
    {
        services.AddSingleton(this);
        services.AddHostedService<SchedulerWorker>();
        services.AddHostedService<PaymentQueueWorker>();
    }

    public override object Status() => Store.Read(r => new
    {
        runs = r.Runs.Count,
        last_scheduled_run = r.LastScheduledRun,
        open_invoices = r.Invoices.Count(i => i.Status == InvoiceStatus.Open),
        queued_payments = Ctx.Msmq.On ? Ctx.Msmq.Depth(PaymentsQueue) : null,
    });

    public override void Map(WebApplication app)
    {
        app.MapGet("/api/policies", () => Store.Read(r => r.Policies.ToList()));
        app.MapGet("/api/policies/{id}/schedule", (string id, [FromQuery] int? count) =>
        {
            var p = Store.Read(r => r.Policies.FirstOrDefault(x => x.PolicyId == id));
            if (p is null) return Results.Json(new { error = $"no policy {id}" }, statusCode: 404);
            var n = Math.Clamp(count ?? Rules.PerTerm(p.Plan), 1, 60);
            return Results.Json(Enumerable.Range(1, n).Select(k => new
            {
                installment = k, due_date = Rules.DueDate(p, k, Has), amount = Rules.Amount(p, k, Has),
            }).ToList());
        });
        app.MapGet("/api/invoices", ([FromQuery(Name = "policy_id")] string? policyId, [FromQuery] string? status,
                                     [FromQuery(Name = "run_id")] string? runId) =>
            Store.Read(r => r.Invoices
                .Where(i => policyId is null || i.PolicyId == policyId)
                .Where(i => status is null || string.Equals(i.Status.ToString(), status, StringComparison.OrdinalIgnoreCase))
                .Where(i => runId is null || i.RunId == runId)
                .ToList()));
        app.MapGet("/api/runs", () => Store.Read(r => new { last_scheduled_run = r.LastScheduledRun, runs = r.Runs.ToList() }));
        app.MapPost("/api/runs", async () =>
        {
            await Ctx.Work.WaitAsync();
            try
            {
                return Results.Json(Run(RunTrigger.Manual), statusCode: 201);
            }
            finally
            {
                Ctx.Work.Release();
            }
        });
        app.MapGet("/api/payments", ([FromQuery] string? status, [FromQuery] string? source) =>
            Store.Read(r => r.Payments
                .Where(p => status is null || string.Equals(p.Status.ToString(), status, StringComparison.OrdinalIgnoreCase))
                .Where(p => source is null || p.Source == source)
                .ToList()));
        app.MapPost("/api/payments", async (PaymentRequest req) =>
        {
            await Ctx.Work.WaitAsync();
            try
            {
                var pay = Pay("api", req.InvoiceId, req.Amount, null);
                var inv = Store.Read(r => r.Invoices.FirstOrDefault(i => i.Id == req.InvoiceId));
                return pay.Reason switch
                {
                    null => Results.Json(inv),
                    "unknown_invoice" => Results.Json(new { error = $"no invoice {req.InvoiceId}" }, statusCode: 404),
                    "already_paid" => Results.Json(new { error = "already paid" }, statusCode: 409),
                    _ => Results.Json(new { error = $"pay exactly {inv!.Amount.ToString("0.00", CultureInfo.InvariantCulture)}" }, statusCode: 422),
                };
            }
            finally
            {
                Ctx.Work.Release();
            }
        });
    }

    sealed record PaymentRequest(string? InvoiceId, decimal Amount);

    public override IEnumerable<SelfCheck> SelfTests()
    {
        Func<string, bool> clean = _ => false;
        var monthEnd = new Policy { PolicyId = "T-1", Plan = Plan.Monthly, AnnualPremium = 1000.00m, StartDate = new(2026, 1, 31) };
        yield return new("month-end starts fall on the last day of shorter months", () =>
        {
            Check.Equal(new DateOnly(2026, 2, 28), Rules.DueDate(monthEnd, 2, clean), "February");
            Check.Equal(new DateOnly(2026, 3, 31), Rules.DueDate(monthEnd, 3, clean), "March");
            Check.Equal(new DateOnly(2026, 11, 30), Rules.DueDate(monthEnd, 11, clean), "November");
            Check.Equal(new DateOnly(2027, 2, 28), Rules.DueDate(monthEnd, 14, clean), "next February");
        });
        yield return new("a term adds up to the annual premium", () =>
        {
            Check.Equal(83.33m, Rules.Amount(monthEnd, 1, clean), "first");
            Check.Equal(83.37m, Rules.Amount(monthEnd, 12, clean), "last takes the remainder");
            Check.Equal(83.33m, Rules.Amount(monthEnd, 13, clean), "next term starts even");
            Check.Equal(1000.00m, Enumerable.Range(1, 12).Sum(n => Rules.Amount(monthEnd, n, clean)), "term total");
        });
        yield return new("quarterly and annual plans", () =>
        {
            var q = new Policy { Plan = Plan.Quarterly, AnnualPremium = 1000.00m, StartDate = new(2026, 2, 20) };
            Check.Equal(new DateOnly(2026, 11, 20), Rules.DueDate(q, 4, clean), "4th quarter");
            Check.Equal(250.00m, Rules.Amount(q, 4, clean), "quarter");
            var a = new Policy { Plan = Plan.Annual, AnnualPremium = 980.00m, StartDate = new(2025, 11, 27) };
            Check.Equal(new DateOnly(2026, 11, 27), Rules.DueDate(a, 2, clean), "renewal");
            Check.Equal(980.00m, Rules.Amount(a, 2, clean), "annual");
        });
        yield return new("a run with 30 days' lead issues the seed's next installments", () =>
        {
            var r = Scheduler.Seed.Record();
            var due = Rules.InstallmentsDue(r, new DateOnly(2026, 11, 3), 30, clean).ToList();
            Check.Equal("INV-HM-2001-11 INV-HM-2002-04 INV-HM-2003-12 INV-HM-2005-09 INV-HM-2006-02",
                        string.Join(" ", due.Select(i => i.Id)), "invoices");
            Check.Equal(83.37m, due.Single(i => i.Id == "INV-HM-2003-12").Amount, "HM-2003 term end");
        });
        yield return new("an installment 10 days overdue gets one late fee", () =>
        {
            var r = Scheduler.Seed.Record();
            Check.Equal(0, Rules.LateFeesDue(r, new DateOnly(2026, 11, 2), clean).Count(), "9 days");
            var fees = Rules.LateFeesDue(r, new DateOnly(2026, 11, 3), clean).ToList();
            Check.Equal("INV-HM-2005-08-LF1", string.Join(" ", fees.Select(f => f.Id)), "10 days (lapsed HM-2004 skipped)");
            r.Invoices.AddRange(fees);
            Check.Equal(0, Rules.LateFeesDue(r, new DateOnly(2026, 11, 4), clean).Count(), "charged once");
        });
        yield return new("a run's feed is the invoices it issued, once", () =>
        {
            var r = Scheduler.Seed.Record();
            var run = new BillingRun { Invoices = ["INV-HM-2001-01"], LateFees = [] };
            Check.Equal("INV-HM-2001-01", string.Join(" ", Rules.Feed(r, run, clean).Select(i => i.Id)), "feed");
        });
        yield return new("a payment pays exactly its open invoice", () =>
        {
            var open = new Invoice { Id = "I", Amount = 125.00m, Status = InvoiceStatus.Open };
            Check.Equal(null, Rules.Refusal(open, 125.00m), "exact");
            Check.Equal("wrong_amount", Rules.Refusal(open, 125.01m), "too much");
            Check.Equal("unknown_invoice", Rules.Refusal(null, 1m), "no invoice");
            Check.Equal("already_paid", Rules.Refusal(new Invoice { Status = InvoiceStatus.Paid }, 0m), "paid");
        });
        yield return new("the daily run time", () =>
        {
            var at = new TimeOnly(2, 0);
            Check.Equal(new DateTime(2026, 11, 3, 2, 0, 0), Rules.NextRun(new DateTime(2026, 11, 3, 1, 0, 0), at), "later today");
            Check.Equal(new DateTime(2026, 11, 4, 2, 0, 0), Rules.NextRun(new DateTime(2026, 11, 3, 2, 0, 0), at), "tomorrow");
        });
    }
}
