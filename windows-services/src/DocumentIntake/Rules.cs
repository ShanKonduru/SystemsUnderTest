// Harbor Mutual Document Intake - business rules (pure: no files, no clock), checked by --self-test.
//
// Planted defects (--defects / INTAKE_DEFECTS), off by default; where each one lives:
//   duplicate_by_name           Rules.FindDuplicate     duplicates found by file name instead of content
//   review_threshold_exclusive  Rules.NeedsReview       an amount of exactly 25,000.00 is not flagged for review
//   closed_claim_accepted       Rules.Validate          documents for a closed claim are accepted
//   partial_read                IntakeWorker.Handle     a file still being written is read as it is
//   backlog_ignored             IntakeWorker            files already in the inbox when the service starts are skipped
//   outcome_only_when_accepted  Rules.SendsOutcome      only accepted documents get a message on the outcomes queue,
//                                                       so a sender never hears of a rejection or a duplicate
using System.Globalization;
using System.Text.Json;

namespace HarborMutual.Services.Intake;

public sealed record Verdict(DocStatus Status, string? Reason, string? ClaimId = null, string? PolicyId = null,
                             string? DocType = null, int? Pages = null, decimal? Amount = null, bool NeedsReview = false,
                             string? DuplicateOf = null);

public static class Rules
{
    public const long MaxBytes = 1024 * 1024;
    public const decimal MaxAmount = 250_000.00m;
    public const decimal ReviewAt = 25_000.00m;
    public const int MaxPages = 200;

    public static readonly string[] DocTypes = ["estimate", "invoice", "photo_set", "police_report", "medical_report"];
    public static readonly string[] AmountTypes = ["estimate", "invoice"];

    public static readonly string[] Defects =
    [
        "duplicate_by_name", "review_threshold_exclusive", "closed_claim_accepted", "partial_read", "backlog_ignored",
        "outcome_only_when_accepted",
    ];

    /// <summary>Every filed document, whatever its status, gets an outcome message.</summary>
    public static bool SendsOutcome(DocStatus status, Func<string, bool> has) =>
        status == DocStatus.Accepted || !has("outcome_only_when_accepted");

    public static bool NeedsReview(decimal amount, Func<string, bool> has) =>
        has("review_threshold_exclusive") ? amount > ReviewAt : amount >= ReviewAt;

    /// <summary>Everything but duplicates: the file's name, size and content against the claims.</summary>
    public static Verdict Validate(string fileName, long bytes, string text, IReadOnlyList<Claim> claims,
                                   Func<string, bool> has)
    {
        if (!fileName.EndsWith(".json", StringComparison.OrdinalIgnoreCase)) return Reject("unsupported_type");
        if (bytes > MaxBytes) return Reject("too_large");
        JsonElement doc;
        try
        {
            using var parsed = JsonDocument.Parse(text);
            doc = parsed.RootElement.Clone();
        }
        catch (JsonException)
        {
            return Reject("malformed");
        }
        if (doc.ValueKind != JsonValueKind.Object) return Reject("malformed");

        var claimId = Str(doc, "claim_id");
        var policyId = Str(doc, "policy_id");
        var docType = Str(doc, "doc_type");
        if (claimId is null || policyId is null || docType is null) return Reject("missing_field");
        if (!DocTypes.Contains(docType)) return Reject("bad_doc_type", claimId, policyId, docType);

        int? pages = doc.TryGetProperty("pages", out var p) && p.ValueKind == JsonValueKind.Number &&
                     p.TryGetInt32(out var n) ? n : null;
        if (pages is null or < 1 or > MaxPages) return Reject("bad_pages", claimId, policyId, docType);

        decimal? amount = null;
        if (AmountTypes.Contains(docType))
        {
            if (!doc.TryGetProperty("amount", out var a) || a.ValueKind != JsonValueKind.Number ||
                !a.TryGetDecimal(out var value) || value < 0.01m || value > MaxAmount || value != Math.Round(value, 2))
                return Reject("bad_amount", claimId, policyId, docType, pages);
            amount = value;
        }

        var claim = claims.FirstOrDefault(c => c.ClaimId == claimId);
        if (claim is null) return Reject("unknown_claim", claimId, policyId, docType, pages, amount);
        if (claim.Status == ClaimStatus.Closed && !has("closed_claim_accepted"))
            return Reject("claim_closed", claimId, policyId, docType, pages, amount);
        if (claim.PolicyId != policyId) return Reject("policy_mismatch", claimId, policyId, docType, pages, amount);

        return new Verdict(DocStatus.Accepted, null, claimId, policyId, docType, pages, amount,
                           amount is { } v2 && NeedsReview(v2, has));
    }

    /// <summary>An accepted document with the same content (SHA-256) makes this one a duplicate.</summary>
    public static DocumentEntry? FindDuplicate(string fileName, string sha256, IEnumerable<DocumentEntry> documents,
                                               Func<string, bool> has) =>
        documents.FirstOrDefault(d => d.Status == DocStatus.Accepted &&
                                      (has("duplicate_by_name")
                                          ? string.Equals(d.File, fileName, StringComparison.OrdinalIgnoreCase)
                                          : d.Sha256 == sha256));

    public static string DocumentId(int number) => "DOC-" + number.ToString("D6", CultureInfo.InvariantCulture);

    static string? Str(JsonElement doc, string name) =>
        doc.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String && v.GetString()!.Trim().Length > 0
            ? v.GetString()!.Trim() : null;

    static Verdict Reject(string reason, string? claimId = null, string? policyId = null, string? docType = null,
                          int? pages = null, decimal? amount = null) =>
        new(DocStatus.Rejected, reason, claimId, policyId, docType, pages, amount);
}
