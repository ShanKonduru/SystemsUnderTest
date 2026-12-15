// Harbor Mutual Premium Scheduler - business rules (pure), checked by --self-test.
//
// Planted defects (--defects / SCHEDULER_DEFECTS), off by default; where each one lives:
//   month_end_drift        Rules.DueDate            due dates step from the previous due date, so a month-end
//                                                   start drifts (Jan 31, Feb 28, Mar 28...)
//   remainder_dropped      Rules.Amount             the last installment of a term doesn't take the rounding
//                                                   remainder, so a term no longer adds up to the premium
//   late_fee_every_run     Rules.LateFeesDue        a late fee is charged on every run, not once
//   lapsed_policy_billed   Rules.InstallmentsDue    lapsed policies are still invoiced
//   no_catch_up            SchedulerWorker          a run missed while the service was stopped is not caught up
//   invoice_feed_resent    Rules.Feed               every run sends all open invoices to the invoices queue (and
//                                                   their reminders) again, not only the ones it issued
using System.Globalization;
using HarborMutual.Services.Kit;

namespace HarborMutual.Services.Scheduler;

public static class Rules
{
    public const decimal LateFee = 15.00m;
    public const int LateAfterDays = 10;

    public static readonly string[] Defects =
    [
        "month_end_drift", "remainder_dropped", "late_fee_every_run", "lapsed_policy_billed", "no_catch_up",
        "invoice_feed_resent",
    ];

    /// <summary>What a run sends to the invoices queue: the invoices it issued, each exactly once.</summary>
    public static List<Invoice> Feed(SchedulerRecord r, BillingRun run, Func<string, bool> has)
    {
        var issued = run.Invoices.Concat(run.LateFees).ToHashSet();
        return r.Invoices.Where(i => issued.Contains(i.Id) ||
                                     (has("invoice_feed_resent") && i.Status == InvoiceStatus.Open))
                         .ToList();
    }

    /// <summary>A payment from the queue or the API: null = it pays the invoice, else why it is refused.</summary>
    public static string? Refusal(Invoice? invoice, decimal amount) =>
        invoice is null ? "unknown_invoice"
        : invoice.Status == InvoiceStatus.Paid ? "already_paid"
        : amount != invoice.Amount ? "wrong_amount"
        : null;

    public static int PerTerm(Plan plan) => plan switch { Plan.Monthly => 12, Plan.Quarterly => 4, _ => 1 };
    static int Months(Plan plan) => 12 / PerTerm(plan);

    /// <summary>Installment n (from 1) falls due n-1 steps after the start, counted from the start date: a start on
    /// the 31st gives the last day of shorter months and comes back to the 31st.</summary>
    public static DateOnly DueDate(Policy p, int n, Func<string, bool> has)
    {
        if (!has("month_end_drift")) return p.StartDate.AddMonths((n - 1) * Months(p.Plan));
        var due = p.StartDate;
        for (var i = 1; i < n; i++) due = due.AddMonths(Months(p.Plan));
        return due;
    }

    /// <summary>The premium split evenly to the cent; the last installment of each term takes the remainder, so a
    /// term adds up to the annual premium exactly.</summary>
    public static decimal Amount(Policy p, int n, Func<string, bool> has)
    {
        var count = PerTerm(p.Plan);
        var even = Money.Round(p.AnnualPremium / count);
        var last = (n - 1) % count == count - 1;
        return last && !has("remainder_dropped") ? p.AnnualPremium - even * (count - 1) : even;
    }

    public static string InvoiceId(string policyId, int n) =>
        $"INV-{policyId}-{n.ToString("D2", CultureInfo.InvariantCulture)}";

    /// <summary>Every installment due on or before today + lead days that has no invoice yet.</summary>
    public static IEnumerable<Invoice> InstallmentsDue(SchedulerRecord r, DateOnly today, int leadDays,
                                                       Func<string, bool> has)
    {
        var horizon = today.AddDays(leadDays);
        foreach (var p in r.Policies)
        {
            if (p.Status == PolicyStatus.Lapsed && !has("lapsed_policy_billed")) continue;
            for (var n = 1; ; n++)
            {
                var due = DueDate(p, n, has);
                if (due > horizon) break;
                var id = InvoiceId(p.PolicyId, n);
                if (r.Invoices.Any(i => i.Id == id)) continue;
                yield return new Invoice
                {
                    Id = id, PolicyId = p.PolicyId, Kind = InvoiceKind.Installment, Installment = n,
                    Amount = Amount(p, n, has), DueDate = due, Status = InvoiceStatus.Open,
                };
            }
        }
    }

    /// <summary>One late fee of 15.00 for an installment still open 10 days after it fell due.</summary>
    public static IEnumerable<Invoice> LateFeesDue(SchedulerRecord r, DateOnly today, Func<string, bool> has)
    {
        foreach (var inv in r.Invoices.Where(i => i.Kind == InvoiceKind.Installment && i.Status == InvoiceStatus.Open)
                                      .ToList())
        {
            if (inv.DueDate.AddDays(LateAfterDays) > today) continue;
            var policy = r.Policies.First(p => p.PolicyId == inv.PolicyId);
            if (policy.Status == PolicyStatus.Lapsed && !has("lapsed_policy_billed")) continue;
            var charged = r.Invoices.Count(i => i.ForInvoice == inv.Id);
            if (charged > 0 && !has("late_fee_every_run")) continue;
            yield return new Invoice
            {
                Id = $"{inv.Id}-LF{charged + 1}", PolicyId = inv.PolicyId, Kind = InvoiceKind.LateFee,
                Installment = inv.Installment, Amount = LateFee, DueDate = today, Status = InvoiceStatus.Open,
                ForInvoice = inv.Id,
            };
        }
    }

    /// <summary>The next moment the daily run is due after <paramref name="after"/>.</summary>
    public static DateTime NextRun(DateTime after, TimeOnly runAt)
    {
        var today = after.Date + runAt.ToTimeSpan();
        return today > after ? today : today.AddDays(1);
    }
}
