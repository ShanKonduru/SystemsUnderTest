using HarborMutual.Services.Kit;

namespace HarborMutual.Services.Scheduler;

/// <summary>A contract: the suite and the documents use these policies. The history is what the daily runs up to
/// 2026-11-02 issued (lead 14 days: everything due by 2026-11-16), all paid except HM-2005's October installment and
/// the installment HM-2004 lapsed on.</summary>
public static class Seed
{
    public static readonly DateOnly LastRun = new(2026, 11, 2);

    public static SchedulerRecord Record()
    {
        var r = new SchedulerRecord
        {
            Policies =
            [
                P("HM-2001", "Ada Okafor", Plan.Monthly, 1200.00m, new(2026, 1, 31), "ada.okafor@example.com"),
                P("HM-2002", "Tunde Bello", Plan.Quarterly, 2400.00m, new(2026, 2, 20), "tunde.bello@example.com"),
                P("HM-2003", "Mira Novak", Plan.Monthly, 1000.00m, new(2025, 12, 25), "mira.novak@example.com"),
                P("HM-2004", "Erik Lindqvist", Plan.Monthly, 900.00m, new(2026, 2, 22), "erik.lindqvist@example.com",
                  PolicyStatus.Lapsed),
                P("HM-2005", "Lina Haddad", Plan.Monthly, 1500.00m, new(2026, 3, 24), "lina.haddad@example.com"),
                P("HM-2006", "Kofi Mensah", Plan.Annual, 980.00m, new(2025, 11, 27), null),
            ],
            LastScheduledRun = LastRun,
        };
        Func<string, bool> clean = _ => false;
        var horizon = LastRun.AddDays(14);
        foreach (var p in r.Policies)
        {
            for (var n = 1; ; n++)
            {
                var due = Rules.DueDate(p, n, clean);
                if (due > horizon) break;
                if (p.Status == PolicyStatus.Lapsed && due > new DateOnly(2026, 9, 22)) break;
                var unpaid = (p.PolicyId == "HM-2005" && n == 8) || (p.PolicyId == "HM-2004" && n == 8);
                var issued = due.AddDays(-14).ToDateTime(new TimeOnly(2, 0));
                r.Invoices.Add(new Invoice
                {
                    Id = Rules.InvoiceId(p.PolicyId, n), PolicyId = p.PolicyId, Kind = InvoiceKind.Installment,
                    Installment = n, Amount = Rules.Amount(p, n, clean), DueDate = due,
                    Status = unpaid ? InvoiceStatus.Open : InvoiceStatus.Paid, IssuedAt = issued, RunId = "history",
                    PaidAt = unpaid ? null : due.ToDateTime(new TimeOnly(9, 0)),
                });
            }
        }
        return r;
    }

    static Policy P(string id, string holder, Plan plan, decimal premium, DateOnly start, string? email,
                    PolicyStatus status = PolicyStatus.Active) =>
        new()
        {
            PolicyId = id, Holder = holder, Email = email, Plan = plan, AnnualPremium = premium, StartDate = start,
            Status = status,
        };
}
