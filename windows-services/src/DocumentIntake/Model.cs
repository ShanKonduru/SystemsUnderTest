using HarborMutual.Services.Kit;

namespace HarborMutual.Services.Intake;

public enum ClaimStatus { Open, Closed }

public enum DocStatus { Accepted, Rejected, Duplicate }

public sealed class Claim
{
    public string ClaimId { get; set; } = "";
    public string PolicyId { get; set; } = "";
    public string Holder { get; set; } = "";
    public ClaimStatus Status { get; set; }
}

public sealed class DocumentEntry
{
    public string Id { get; set; } = "";
    /// <summary>The file name (for a queued document, its message label).</summary>
    public string File { get; set; } = "";
    /// <summary>inbox (a dropped or POSTed file) or msmq (the documents queue).</summary>
    public string Source { get; set; } = "inbox";
    /// <summary>MSMQ message id of a queued document.</summary>
    public string? QueueMessageId { get; set; }
    public long Bytes { get; set; }
    public string Sha256 { get; set; } = "";
    public DocStatus Status { get; set; }
    public string? Reason { get; set; }
    public string? DuplicateOf { get; set; }
    public string? ClaimId { get; set; }
    public string? PolicyId { get; set; }
    public string? DocType { get; set; }
    public int? Pages { get; set; }
    public decimal? Amount { get; set; }
    public bool NeedsReview { get; set; }
    public DateTime ReceivedAt { get; set; }
    /// <summary>Where the file went, relative to the data folder.</summary>
    public string StoredAs { get; set; } = "";
}

public sealed class IntakeRecord : IRecord
{
    public List<Claim> Claims { get; set; } = [];
    public List<DocumentEntry> Documents { get; set; } = [];
    public int NextNumber { get; set; } = 1;
    public List<Activity> Activity { get; set; } = [];
}

public static class Seed
{
    /// <summary>A contract: the suite and the documents use these claims.</summary>
    public static IntakeRecord Record() => new()
    {
        Claims =
        [
            new() { ClaimId = "CL-10001", PolicyId = "HM-4001", Holder = "Ada Okafor", Status = ClaimStatus.Open },
            new() { ClaimId = "CL-10002", PolicyId = "HM-4002", Holder = "Tunde Bello", Status = ClaimStatus.Open },
            new() { ClaimId = "CL-10003", PolicyId = "HM-4003", Holder = "Mira Novak", Status = ClaimStatus.Closed },
            new() { ClaimId = "CL-10004", PolicyId = "HM-4004", Holder = "Erik Lindqvist", Status = ClaimStatus.Open },
            new() { ClaimId = "CL-10005", PolicyId = "HM-4001", Holder = "Ada Okafor", Status = ClaimStatus.Open },
            new() { ClaimId = "CL-10006", PolicyId = "HM-4006", Holder = "Lina Haddad", Status = ClaimStatus.Closed },
        ],
    };
}
