using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using HarborMutual.Services.Kit;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.DependencyInjection;

namespace HarborMutual.Services.Intake;

/// <summary>Claim documents dropped into data\inbox or sent to the MSMQ queue &lt;prefix&gt;.documents are checked against
/// the open claims, filed under processed\ or rejected\, and recorded in intake.json; an accepted one gets a receipt.
/// Every filed document's outcome is sent to &lt;prefix&gt;.documents.outcomes.</summary>
public sealed partial class IntakeService : HarborService<IntakeRecord>
{
    public override string Name => "DocumentIntake";
    public override string ServiceName => "HarborDocumentIntake";
    public override string DisplayName => "Harbor Mutual Document Intake";
    public override string Description => "Files claim documents dropped into the inbox folder or sent to its queue";
    public override string Prefix => "INTAKE";
    public override int DefaultPort => 8721;
    public override IReadOnlyList<string> KnownDefects => Rules.Defects;
    protected override string RecordFile => "intake.json";
    protected override IEnumerable<string> WorkFolders => ["inbox", "processed", "rejected", "receipts"];

    public override IEnumerable<OptionDef> ExtraOptions =>
    [
        OptionDef.Int("poll-ms", 1000, 100, 60000, "Inbox scan interval besides the folder watcher, in ms"),
    ];

    public const string DocumentsQueue = "documents", OutcomesQueue = "documents.outcomes";

    public override IReadOnlyList<QueueSpec> Queues =>
    [
        new(DocumentsQueue, QueueRole.In, true, "Claim documents: label = file name, body = the document's JSON"),
        new(OutcomesQueue, QueueRole.Out, true, "One message per filed document: accepted, rejected or duplicate"),
    ];

    protected override IntakeRecord Seed() => Intake.Seed.Record();

    /// <summary>Files still being copied in are named *.partial or *.tmp and are left alone until renamed.</summary>
    public IEnumerable<string> Waiting() =>
        new DirectoryInfo(Ctx.Folder("inbox")).EnumerateFiles()
            .Where(f => !f.Name.EndsWith(".partial", StringComparison.OrdinalIgnoreCase) &&
                        !f.Name.EndsWith(".tmp", StringComparison.OrdinalIgnoreCase))
            .OrderBy(f => f.LastWriteTimeUtc).ThenBy(f => f.Name, StringComparer.Ordinal)
            .Select(f => f.FullName)
            .ToList();

    readonly Dictionary<string, (long, DateTime)> unmovable = new(StringComparer.OrdinalIgnoreCase);

    /// <summary>Files one document. Returns false when the file is busy (still being written) or gone.</summary>
    public bool Handle(string path)
    {
        var name = Path.GetFileName(path);
        byte[] bytes;
        try
        {
            if (Has("partial_read"))
            {
                var info = new FileInfo(path);
                if (unmovable.TryGetValue(name, out var seen) && seen == (info.Length, info.LastWriteTimeUtc)) return false;
                using var shared = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
                bytes = ReadAll(shared);
            }
            else
            {
                // An exclusive open fails while a writer still has the file: try again on the next scan.
                using var exclusive = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.None);
                bytes = ReadAll(exclusive);
            }
        }
        catch (FileNotFoundException)
        {
            return false;
        }
        catch (IOException)
        {
            return false;
        }

        var (id, sha, verdict) = Judge(name, bytes);

        var stored = verdict.Status == DocStatus.Accepted
            ? Path.Combine("processed", verdict.ClaimId!, $"{id}_{name}")
            : Path.Combine("rejected", $"{id}_{name}");
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(Ctx.PathIn(stored))!);
            File.Move(path, Ctx.PathIn(stored));
            unmovable.Remove(name);
        }
        catch (IOException) when (Has("partial_read"))
        {
            var info = new FileInfo(path);
            unmovable[name] = (info.Length, info.LastWriteTimeUtc);
            stored = Path.Combine("inbox", name);
        }
        catch (IOException)
        {
            return false;
        }

        Commit(Entry(id, name, bytes, sha, verdict, stored, "inbox"), null, null);
        return true;
    }

    /// <summary>A document from the documents queue, inside the transaction that takes it: its label is its file
    /// name, and its outcome goes out with the take or not at all. A message already filed (redelivered after a
    /// crash between filing and commit) is only taken off the queue.</summary>
    public void HandleQueued(QueueMessage message, MsmqTransaction tx)
    {
        if (Store.Read(r => r.Documents.Any(d => d.QueueMessageId == message.Id))) return;
        var bytes = Encoding.UTF8.GetBytes(message.Body);
        var label = message.Label.Trim();
        var named = FileName().IsMatch(label) && !label.EndsWith(".partial", StringComparison.OrdinalIgnoreCase) &&
                    !label.EndsWith(".tmp", StringComparison.OrdinalIgnoreCase);
        var (id, sha, verdict) = Judge(named ? label : "msmq.json", bytes);
        if (!named) verdict = new Verdict(DocStatus.Rejected, "bad_label");
        var stored = verdict.Status == DocStatus.Accepted
            ? Path.Combine("processed", verdict.ClaimId!, $"{id}_{label}")
            : Path.Combine("rejected", $"{id}_{(named ? label : "msmq.json")}");
        Directory.CreateDirectory(Path.GetDirectoryName(Ctx.PathIn(stored))!);
        File.WriteAllBytes(Ctx.PathIn(stored), bytes);
        var entry = Entry(id, label, bytes, sha, verdict, stored, "msmq");
        entry.QueueMessageId = message.Id;
        Commit(entry, tx, message.RawId);
    }

    (string Id, string Sha, Verdict Verdict) Judge(string name, byte[] bytes)
    {
        var sha = Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
        var text = Encoding.UTF8.GetString(bytes).TrimStart('\ufeff');
        return Store.Read(r =>
        {
            var v = Rules.Validate(name, bytes.LongLength, text, r.Claims, Has);
            if (v.Status == DocStatus.Accepted && Rules.FindDuplicate(name, sha, r.Documents, Has) is { } original)
                v = v with { Status = DocStatus.Duplicate, Reason = "duplicate", DuplicateOf = original.Id, NeedsReview = false };
            return (Rules.DocumentId(r.NextNumber), sha, v);
        });
    }

    DocumentEntry Entry(string id, string name, byte[] bytes, string sha, Verdict verdict, string stored, string source) => new()
    {
        Id = id, File = name, Source = source, Bytes = bytes.LongLength, Sha256 = sha, Status = verdict.Status,
        Reason = verdict.Reason, DuplicateOf = verdict.DuplicateOf, ClaimId = verdict.ClaimId,
        PolicyId = verdict.PolicyId, DocType = verdict.DocType, Pages = verdict.Pages, Amount = verdict.Amount,
        NeedsReview = verdict.NeedsReview, ReceivedAt = Ctx.Clock.Now, StoredAs = stored,
    };

    /// <summary>Records the document, writes its receipt or reason and sends its outcome: inside tx for a queued
    /// document (before the record, so a failed send files nothing), on its own afterwards for a dropped file.</summary>
    void Commit(DocumentEntry entry, MsmqTransaction? tx, byte[]? correlationId)
    {
        var id = entry.Id;
        var now = entry.ReceivedAt;
        if (tx is not null) SendOutcome(entry, tx, correlationId);
        Store.Update(r =>
        {
            r.NextNumber++;
            r.Documents.Add(entry);
            r.Activity.Add(new Activity
            {
                At = now,
                Kind = "document_" + entry.Status.ToString().ToLowerInvariant(),
                Detail = new { document_id = id, file = entry.File, reason = entry.Reason, source = entry.Source },
            });
        });
        if (entry.Status == DocStatus.Accepted)
        {
            var receipt = new
            {
                document_id = id, claim_id = entry.ClaimId, policy_id = entry.PolicyId, doc_type = entry.DocType,
                received_at = now, needs_review = entry.NeedsReview,
            };
            File.WriteAllText(Ctx.PathIn("receipts", id + ".json"), Json.Serialize(receipt));
        }
        else
        {
            File.WriteAllText(Ctx.PathIn("rejected", id + ".reason.txt"), entry.Reason + Environment.NewLine);
        }
        if (tx is null && Ctx.Msmq.On)
        {
            try
            {
                SendOutcome(entry, null, null);
            }
            catch (MsmqException e)
            {
                Log("outcome_not_sent", new { document_id = id, error = e.Message });
            }
        }
    }

    void SendOutcome(DocumentEntry e, MsmqTransaction? tx, byte[]? correlationId)
    {
        if (!Ctx.Msmq.On || !Rules.SendsOutcome(e.Status, Has)) return;
        var outcome = new
        {
            document_id = e.Id, file = e.File, source = e.Source, status = e.Status, reason = e.Reason,
            duplicate_of = e.DuplicateOf, claim_id = e.ClaimId, policy_id = e.PolicyId, doc_type = e.DocType,
            needs_review = e.NeedsReview, received_at = e.ReceivedAt,
        };
        Ctx.Msmq.Send(OutcomesQueue, e.Id, Json.Serialize(outcome), tx, correlationId);
    }

    static byte[] ReadAll(Stream stream)
    {
        using var copy = new MemoryStream();
        stream.CopyTo(copy);
        return copy.ToArray();
    }

    [GeneratedRegex("^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")]
    private static partial Regex FileName();

    public override void Configure(IServiceCollection services)
    {
        services.AddSingleton(this);
        services.AddHostedService<IntakeWorker>();
        services.AddHostedService<DocumentQueueWorker>();
    }

    public override object Status() => new
    {
        documents = Store.Read(r => r.Documents.Count),
        waiting = Waiting().Count(),
        queued = Ctx.Msmq.On ? Ctx.Msmq.Depth(DocumentsQueue) : null,
    };

    public override void Map(WebApplication app)
    {
        app.MapGet("/api/claims", () => Store.Read(r => r.Claims.ToList()));
        app.MapGet("/api/documents", ([FromQuery] string? status, [FromQuery(Name = "claim_id")] string? claimId) =>
            Store.Read(r => r.Documents
                .Where(d => status is null || string.Equals(d.Status.ToString(), status, StringComparison.OrdinalIgnoreCase))
                .Where(d => claimId is null || d.ClaimId == claimId)
                .ToList()));
        app.MapGet("/api/documents/{id}", (string id) =>
            Store.Read(r => r.Documents.FirstOrDefault(d => d.Id == id)) is { } d
                ? Results.Json(d)
                : Results.Json(new { error = $"no document {id}" }, statusCode: 404));
        app.MapGet("/api/stats", () => Store.Read(r => new
        {
            accepted = r.Documents.Count(d => d.Status == DocStatus.Accepted),
            rejected = r.Documents.Count(d => d.Status == DocStatus.Rejected),
            duplicate = r.Documents.Count(d => d.Status == DocStatus.Duplicate),
            needs_review = r.Documents.Count(d => d.NeedsReview),
            waiting = Waiting().Count(),
        }));
        // The same inbox over HTTP: the body is written to inbox\<name> (as *.partial, then renamed) and filed by the
        // worker like any dropped file.
        app.MapPost("/api/inbox/{name}", async (string name, HttpRequest request) =>
        {
            if (!FileName().IsMatch(name) || name.EndsWith(".partial", StringComparison.OrdinalIgnoreCase) ||
                name.EndsWith(".tmp", StringComparison.OrdinalIgnoreCase))
                return Results.Json(new { error = "bad file name" }, statusCode: 400);
            var target = Path.Combine(Ctx.Folder("inbox"), name);
            if (File.Exists(target)) return Results.Json(new { error = $"{name} is already waiting" }, statusCode: 409);
            using var body = new MemoryStream();
            await request.Body.CopyToAsync(body);
            if (body.Length > Rules.MaxBytes + 1024 * 1024)
                return Results.Json(new { error = "too large to queue" }, statusCode: 413);
            await File.WriteAllBytesAsync(target + ".partial", body.ToArray());
            File.Move(target + ".partial", target);
            return Results.Json(new { file = name, queued = true }, statusCode: 202);
        });
    }

    public override IEnumerable<SelfCheck> SelfTests()
    {
        var claims = Intake.Seed.Record().Claims;
        Func<string, bool> clean = _ => false;
        Verdict V(string json, string file = "doc.json", long bytes = 100) => Rules.Validate(file, bytes, json, claims, clean);
        const string ok = "{\"claim_id\":\"CL-10001\",\"policy_id\":\"HM-4001\",\"doc_type\":\"estimate\",\"pages\":3,\"amount\":4250.00}";
        yield return new("an estimate for an open claim is accepted", () =>
        {
            var v = V(ok);
            Check.Equal(DocStatus.Accepted, v.Status, "status");
            Check.Equal(4250.00m, v.Amount, "amount");
            Check.Equal(false, v.NeedsReview, "needs review");
        });
        yield return new("only .json files are taken", () => Check.Equal("unsupported_type", V(ok, "doc.pdf").Reason, "reason"));
        yield return new("1 MiB is the size limit", () =>
        {
            Check.Equal(DocStatus.Accepted, V(ok, bytes: Rules.MaxBytes).Status, "at 1 MiB");
            Check.Equal("too_large", V(ok, bytes: Rules.MaxBytes + 1).Reason, "over 1 MiB");
        });
        yield return new("malformed JSON is rejected", () => Check.Equal("malformed", V("{\"claim_id\":").Reason, "reason"));
        yield return new("claim, policy and type are required", () =>
            Check.Equal("missing_field", V("{\"claim_id\":\"CL-10001\",\"doc_type\":\"photo_set\",\"pages\":1}").Reason, "reason"));
        yield return new("an unknown document type is rejected", () =>
            Check.Equal("bad_doc_type", V(ok.Replace("estimate", "selfie")).Reason, "reason"));
        yield return new("pages from 1 to 200", () =>
        {
            Check.Equal("bad_pages", V(ok.Replace("\"pages\":3", "\"pages\":0")).Reason, "0 pages");
            Check.Equal(DocStatus.Accepted, V(ok.Replace("\"pages\":3", "\"pages\":200")).Status, "200 pages");
            Check.Equal("bad_pages", V(ok.Replace("\"pages\":3", "\"pages\":201")).Reason, "201 pages");
        });
        yield return new("estimates and invoices carry 0.01 to 250,000.00", () =>
        {
            Check.Equal(DocStatus.Accepted, V(ok.Replace("4250.00", "250000.00")).Status, "250,000.00");
            Check.Equal("bad_amount", V(ok.Replace("4250.00", "250000.01")).Reason, "250,000.01");
            Check.Equal("bad_amount", V(ok.Replace("4250.00", "12.345")).Reason, "three decimals");
            Check.Equal("bad_amount", V(ok.Replace(",\"amount\":4250.00", "")).Reason, "no amount");
        });
        yield return new("25,000.00 or more needs review", () =>
        {
            Check.Equal(true, V(ok.Replace("4250.00", "25000.00")).NeedsReview, "25,000.00");
            Check.Equal(false, V(ok.Replace("4250.00", "24999.99")).NeedsReview, "24,999.99");
        });
        yield return new("unknown, closed and mismatched claims are rejected", () =>
        {
            Check.Equal("unknown_claim", V(ok.Replace("CL-10001", "CL-99999")).Reason, "unknown");
            Check.Equal("claim_closed", V(ok.Replace("CL-10001", "CL-10003").Replace("HM-4001", "HM-4003")).Reason, "closed");
            Check.Equal("policy_mismatch", V(ok.Replace("CL-10001", "CL-10002")).Reason, "mismatch");
        });
        yield return new("duplicates are found by content", () =>
        {
            var docs = new List<DocumentEntry> { new() { Id = "DOC-000001", File = "a.json", Sha256 = "abc", Status = DocStatus.Accepted } };
            Check.Equal("DOC-000001", Rules.FindDuplicate("b.json", "abc", docs, clean)?.Id, "same content, new name");
            Check.Equal(null, Rules.FindDuplicate("a.json", "def", docs, clean)?.Id, "same name, new content");
        });
        yield return new("every filed document gets an outcome message", () =>
        {
            foreach (var status in Enum.GetValues<DocStatus>())
                Check.True(Rules.SendsOutcome(status, clean), status.ToString());
        });
    }
}
