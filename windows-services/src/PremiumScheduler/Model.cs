using HarborMutual.Services.Kit;

namespace HarborMutual.Services.Scheduler;

public enum Plan { Monthly, Quarterly, Annual }

public enum PolicyStatus { Active, Lapsed }

public enum InvoiceKind { Installment, LateFee }

public enum InvoiceStatus { Open, Paid }

public enum RunTrigger { Scheduled, CatchUp, Manual }

public sealed class Policy
{
    public string PolicyId { get; set; } = "";
    public string Holder { get; set; } = "";
    public Plan Plan { get; set; }
    public decimal AnnualPremium { get; set; }
    public DateOnly StartDate { get; set; }
    public PolicyStatus Status { get; set; }
}

public sealed class Invoice
{
    public string Id { get; set; } = "";
    public string PolicyId { get; set; } = "";
    public InvoiceKind Kind { get; set; }
    public int Installment { get; set; }
    public decimal Amount { get; set; }
    public DateOnly DueDate { get; set; }
    public InvoiceStatus Status { get; set; }
    public DateTime IssuedAt { get; set; }
    public string RunId { get; set; } = "";
    public DateTime? PaidAt { get; set; }
    /// <summary>A late fee names the installment invoice it is charged for.</summary>
    public string? ForInvoice { get; set; }
}

public sealed class BillingRun
{
    public string Id { get; set; } = "";
    public RunTrigger Trigger { get; set; }
    public DateOnly Day { get; set; }
    public DateTime StartedAt { get; set; }
    public List<string> Invoices { get; set; } = [];
    public List<string> LateFees { get; set; } = [];
    public decimal Total { get; set; }
}

public sealed class SchedulerRecord : IRecord
{
    public List<Policy> Policies { get; set; } = [];
    public List<Invoice> Invoices { get; set; } = [];
    public List<BillingRun> Runs { get; set; } = [];
    /// <summary>Day of the last scheduled (or caught-up) run; manual runs don't count.</summary>
    public DateOnly? LastScheduledRun { get; set; }
    public List<Activity> Activity { get; set; } = [];
}
