using System.Globalization;
using System.Text;
using System.Text.Json;
using HarborMutual.Services.Kit;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.DependencyInjection;

namespace HarborMutual.Services.Relay;

/// <summary>Notification requests (a template, a recipient, the template's variables) arrive as files in data\queue,
/// over POST /api/messages or on the MSMQ queue &lt;prefix&gt;.notifications (where the Premium Scheduler and the Service
/// Monitor send theirs); the relay renders them and "sends" them by writing to data\outbox\email or \sms, deferring
/// SMS in quiet hours, retrying a refusing gateway and dead-lettering what never goes through (data\deadletter and
/// &lt;prefix&gt;.notifications.dead).</summary>
public sealed class RelayService : HarborService<RelayRecord>
{
    public override string Name => "NotificationRelay";
    public override string ServiceName => "HarborNotificationRelay";
    public override string DisplayName => "Harbor Mutual Notification Relay";
    public override string Description => "Sends e-mail and SMS notifications from the queue folder, MSMQ and the API";
    public override string Prefix => "RELAY";
    public override int DefaultPort => 8723;
    public override IReadOnlyList<string> KnownDefects => Rules.Defects;
    protected override string RecordFile => "relay.json";
    protected override IEnumerable<string> WorkFolders => ["queue", "outbox", "deadletter", "rejected"];

    public override IEnumerable<OptionDef> ExtraOptions =>
    [
        OptionDef.Int("poll-ms", 250, 50, 60000, "How often the queue and due retries are checked, in ms"),
        OptionDef.Int("retry-base-ms", 1000, 50, 600000, "First retry delay; it doubles with every failed attempt"),
    ];

    public const string NotificationsQueue = "notifications", DeadQueue = "notifications.dead";

    public override IReadOnlyList<QueueSpec> Queues =>
    [
        new(NotificationsQueue, QueueRole.In, true, "Requests: {\"template\", \"to\", \"data\"}, as in queue\\*.json"),
        new(DeadQueue, QueueRole.Out, true, "Messages dead after 3 refused attempts: label = message id"),
    ];

    protected override RelayRecord Seed() => Relay.Seed.Record();

    // The simulated gateway: recipient → how many more attempts it refuses (POST /sandbox/gateway).
    readonly Dictionary<string, int> refusals = new(StringComparer.OrdinalIgnoreCase);
    readonly HashSet<string> forgotten = [];

    public void Forget(IEnumerable<string> ids)
    {
        lock (forgotten) forgotten.UnionWith(ids);
    }

    public IReadOnlyList<string> Deferred() =>
        Store.Read(r => r.Messages.Where(m => m.Status == MessageStatus.Deferred).Select(m => m.Id).ToList());

    public override void Reset()
    {
        lock (refusals) refusals.Clear();
        lock (forgotten) forgotten.Clear();
        base.Reset();
    }

    /// <summary>Records a request and, unless it is refused, tries to send it at once.</summary>
    public Message Accept(string source, string json, string? queueMessageId = null)
    {
        var now = Ctx.Clock.Now;
        var msg = new Message { Source = source, ReceivedAt = now, Status = MessageStatus.Queued, QueueMessageId = queueMessageId };
        var templates = Store.Read(r => r.Templates.ToList());
        try
        {
            using var doc = JsonDocument.Parse(json);
            var root = doc.RootElement;
            if (root.ValueKind != JsonValueKind.Object) throw new JsonException();
            msg.Template = Text(root, "template");
            msg.To = Text(root, "to");
            if (root.TryGetProperty("data", out var data) && data.ValueKind == JsonValueKind.Object)
                foreach (var p in data.EnumerateObject())
                    msg.Data[p.Name] = p.Value.ValueKind == JsonValueKind.String ? p.Value.GetString()! : p.Value.GetRawText();
        }
        catch (JsonException)
        {
            Refuse(msg, "malformed");
        }

        var template = templates.FirstOrDefault(t => t.Id == msg.Template);
        if (msg.Status == MessageStatus.Queued)
        {
            if (template is null) Refuse(msg, "unknown_template");
            else
            {
                msg.Channel = template.Channel;
                if (msg.To is null || !Rules.ValidRecipient(template.Channel, msg.To)) Refuse(msg, "bad_recipient");
                else if (Missing(template, msg.Data) is { } missing) Refuse(msg, "missing_variable", missing);
                else if (Store.Read(r => Rules.OptedOut(msg.To, r.OptOuts, Has)))
                {
                    msg.Status = MessageStatus.Suppressed;
                    msg.Reason = "opted_out";
                }
            }
        }
        Store.Update(r =>
        {
            msg.Id = "MSG-" + r.NextNumber.ToString("D6", CultureInfo.InvariantCulture);
            r.NextNumber++;
            r.Messages.Add(msg);
            r.Activity.Add(new Activity { At = now, Kind = "message_received", Detail = new { message_id = msg.Id, source, status = msg.Status } });
        });
        if (msg.Status == MessageStatus.Queued) Deliver(msg.Id);
        return Store.Read(r => r.Messages.First(m => m.Id == msg.Id));
    }

    static void Refuse(Message msg, string reason, string? detail = null)
    {
        msg.Status = MessageStatus.Rejected;
        msg.Reason = reason;
        msg.Detail = detail;
    }

    static string? Missing(Template t, IReadOnlyDictionary<string, string> data) =>
        Rules.Render(t.Subject ?? "", data).Missing ?? Rules.Render(t.Body, data).Missing;

    static string? Text(JsonElement root, string name) =>
        root.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString()!.Trim() : null;

    /// <summary>Messages whose quiet hours are over or whose retry is due.</summary>
    public IReadOnlyList<string> Due()
    {
        var now = Ctx.Clock.Now;
        List<string> ids = Store.Read(r => r.Messages
            .Where(m => (m.Status == MessageStatus.Deferred && m.DeliverAfter <= now) ||
                        (m.Status == MessageStatus.Retrying && m.NextAttemptAt <= now))
            .Select(m => m.Id).ToList());
        lock (forgotten) return ids.Where(id => !forgotten.Contains(id)).ToList();
    }

    /// <summary>One delivery attempt: defer in quiet hours, else the gateway takes it or refuses it.</summary>
    public void Deliver(string id)
    {
        var now = Ctx.Clock.Now;
        var (msg, template) = Store.Read(r =>
        {
            var m = r.Messages.First(x => x.Id == id);
            return (m, r.Templates.First(t => t.Id == m.Template));
        });
        if (msg.Channel == Channel.Sms && Rules.InQuietHours(TimeOnly.FromDateTime(now), Has))
        {
            Change(id, now, "message_deferred", m =>
            {
                m.Status = MessageStatus.Deferred;
                m.DeliverAfter = Rules.QuietEnd(now);
            });
            return;
        }

        bool refused;
        lock (refusals)
        {
            refused = refusals.TryGetValue(msg.To!, out var left) && left > 0;
            if (refused) refusals[msg.To!] = left - 1;
        }
        if (refused)
        {
            var next = Rules.NextAttempt(now, msg.Attempts + 1, Ctx.Options.Int("retry-base-ms"), Has);
            if (next is null)
            {
                var dead = Path.Combine("deadletter", id + ".json");
                Change(id, now, "message_dead", m =>
                {
                    m.Attempts++;
                    m.Status = MessageStatus.Dead;
                    m.Reason = "gateway_failed";
                    m.NextAttemptAt = null;
                    m.Outbox = dead;
                });
                var deadJson = Json.Serialize(Store.Read(r => r.Messages.First(x => x.Id == id)));
                File.WriteAllText(Ctx.PathIn(dead), deadJson);
                if (Ctx.Msmq.On)
                {
                    try
                    {
                        Ctx.Msmq.Send(DeadQueue, id, deadJson);
                    }
                    catch (MsmqException e)
                    {
                        Log("dead_letter_not_queued", new { message_id = id, error = e.Message });
                    }
                }
            }
            else
            {
                Change(id, now, "message_retry", m =>
                {
                    m.Attempts++;
                    m.Status = MessageStatus.Retrying;
                    m.NextAttemptAt = next;
                });
            }
            return;
        }

        var body = Rules.Render(template.Body, msg.Data).Text!;
        string file;
        int? segments = null;
        if (msg.Channel == Channel.Email)
        {
            file = Path.Combine("outbox", "email", id + ".eml");
            var mail = new StringBuilder()
                .Append("From: Harbor Mutual <noreply@harbormutual.example>\r\n")
                .Append($"To: {msg.To}\r\n")
                .Append($"Subject: {Rules.Render(template.Subject ?? "", msg.Data).Text}\r\n")
                .Append($"Date: {now.ToString("ddd, dd MMM yyyy HH:mm:ss", CultureInfo.InvariantCulture)}\r\n")
                .Append($"Message-ID: <{id}@harbormutual.example>\r\n\r\n")
                .Append(body.Replace("\n", "\r\n")).Append("\r\n");
            Write(file, mail.ToString());
        }
        else
        {
            file = Path.Combine("outbox", "sms", id + ".txt");
            segments = Rules.Segments(body.Length, Has);
            Write(file, $"To: {msg.To}\r\n" + string.Join("\r\n", Rules.Split(body, segments.Value)) + "\r\n");
        }
        Change(id, now, "message_delivered", m =>
        {
            m.Attempts++;
            m.Status = MessageStatus.Delivered;
            m.DeliveredAt = now;
            m.NextAttemptAt = null;
            m.Segments = segments;
            m.Outbox = file;
        });
    }

    void Write(string relative, string text)
    {
        var path = Ctx.PathIn(relative);
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllText(path, text);
    }

    void Change(string id, DateTime now, string kind, Action<Message> change) => Store.Update(r =>
    {
        var m = r.Messages.First(x => x.Id == id);
        change(m);
        r.Activity.Add(new Activity { At = now, Kind = kind, Detail = new { message_id = id, attempts = m.Attempts } });
    });

    public IEnumerable<string> Queued() =>
        new DirectoryInfo(Ctx.Folder("queue")).EnumerateFiles()
            .Where(f => !f.Name.EndsWith(".partial", StringComparison.OrdinalIgnoreCase) &&
                        !f.Name.EndsWith(".tmp", StringComparison.OrdinalIgnoreCase))
            .OrderBy(f => f.LastWriteTimeUtc).ThenBy(f => f.Name, StringComparer.Ordinal)
            .Select(f => f.FullName).ToList();

    /// <summary>Takes one queue file: false while a writer still has it open.</summary>
    public bool TakeFile(string path)
    {
        string json;
        try
        {
            using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.None);
            using var reader = new StreamReader(stream, Encoding.UTF8, detectEncodingFromByteOrderMarks: true);
            json = reader.ReadToEnd();
        }
        catch (IOException)
        {
            return false;
        }
        var name = Path.GetFileName(path);
        var msg = Accept(name, json);
        if (msg.Status == MessageStatus.Rejected) File.Move(path, Path.Combine(Ctx.Folder("rejected"), $"{msg.Id}_{name}"));
        else File.Delete(path);
        return true;
    }

    /// <summary>A request from the notifications queue. False = put it back (only with a planted defect). A request
    /// already recorded (redelivered after a crash before the commit) is only taken off the queue.</summary>
    public bool TakeQueued(QueueMessage message)
    {
        if (Store.Read(r => r.Messages.Any(m => m.QueueMessageId == message.Id))) return true;
        if (Has("poison_message_blocks_queue") && !Rules.IsJsonObject(message.Body)) return false;
        var msg = Accept("msmq", message.Body, message.Id);
        if (msg.Status == MessageStatus.Rejected)
            File.WriteAllText(Path.Combine(Ctx.Folder("rejected"), $"{msg.Id}_msmq.json"), message.Body);
        return true;
    }

    public override void Configure(IServiceCollection services)
    {
        services.AddSingleton(this);
        services.AddHostedService<RelayWorker>();
        services.AddHostedService<NotificationQueueWorker>();
    }

    public override object Status() => Store.Read(r => new
    {
        messages = r.Messages.Count,
        queued = Queued().Count(),
        queued_msmq = Ctx.Msmq.On ? Ctx.Msmq.Depth(NotificationsQueue) : null,
    });

    public override void Map(WebApplication app)
    {
        app.MapGet("/api/templates", () => Store.Read(r => r.Templates.ToList()));
        app.MapGet("/api/optouts", () => Store.Read(r => r.OptOuts.ToList()));
        app.MapPost("/api/optouts", (OptOutRequest req) =>
        {
            if (string.IsNullOrWhiteSpace(req.Address)) return Results.Json(new { error = "address is required" }, statusCode: 400);
            var now = Ctx.Clock.Now;
            Store.Update(r =>
            {
                if (!r.OptOuts.Contains(req.Address.Trim())) r.OptOuts.Add(req.Address.Trim());
                r.Activity.Add(new Activity { At = now, Kind = "opt_out", Detail = new { address = req.Address.Trim() } });
            });
            return Results.Json(new { address = req.Address.Trim() }, statusCode: 201);
        });
        app.MapGet("/api/messages", ([FromQuery] string? status, [FromQuery] string? to) =>
            Store.Read(r => r.Messages
                .Where(m => status is null || string.Equals(m.Status.ToString(), status, StringComparison.OrdinalIgnoreCase))
                .Where(m => to is null || string.Equals(m.To, to, StringComparison.OrdinalIgnoreCase))
                .ToList()));
        app.MapGet("/api/messages/{id}", (string id) =>
            Store.Read(r => r.Messages.FirstOrDefault(m => m.Id == id)) is { } m
                ? Results.Json(m)
                : Results.Json(new { error = $"no message {id}" }, statusCode: 404));
        app.MapPost("/api/messages", async (HttpRequest request) =>
        {
            using var reader = new StreamReader(request.Body, Encoding.UTF8);
            var json = await reader.ReadToEndAsync();
            await Ctx.Work.WaitAsync();
            try
            {
                var msg = Accept("api", json);
                return Results.Json(msg, statusCode: msg.Status == MessageStatus.Rejected ? 422 : 201);
            }
            finally
            {
                Ctx.Work.Release();
            }
        });
        app.MapGet("/api/stats", () => Store.Read(r => Enum.GetValues<MessageStatus>().ToDictionary(
            s => JsonNamingPolicy.SnakeCaseLower.ConvertName(s.ToString()), s => r.Messages.Count(m => m.Status == s))));

        var sandbox = ServiceRunner.SandboxGroup(app, Ctx);
        sandbox.MapPost("/gateway", (GatewayRequest req) =>
        {
            lock (refusals)
            {
                refusals.Clear();
                foreach (var (to, n) in req.Refuse ?? []) refusals[to] = n;
                return Results.Json(new { refuse = new Dictionary<string, int>(refusals) });
            }
        });
    }

    sealed record OptOutRequest(string? Address);
    sealed record GatewayRequest(Dictionary<string, int>? Refuse);

    public override IEnumerable<SelfCheck> SelfTests()
    {
        Func<string, bool> clean = _ => false;
        yield return new("recipients", () =>
        {
            Check.True(Rules.ValidRecipient(Channel.Email, "ada.okafor@example.com"), "an e-mail address");
            Check.True(!Rules.ValidRecipient(Channel.Email, "ada.okafor"), "not an e-mail address");
            Check.True(Rules.ValidRecipient(Channel.Sms, "+15550100123"), "an E.164 number");
            Check.True(!Rules.ValidRecipient(Channel.Sms, "5550100123"), "no country code");
        });
        yield return new("templates are filled, and a missing variable is named", () =>
        {
            var data = new Dictionary<string, string> { ["name"] = "Ada" };
            Check.Equal("Dear Ada,", Rules.Render("Dear {{name}},", data).Text, "filled");
            Check.Equal("amount", Rules.Render("{{name}} owes {{ amount }}", data).Missing, "missing");
        });
        yield return new("opt-outs: e-mail ignores capitals, numbers match exactly", () =>
        {
            string[] list = ["opted.out@example.com", "+15550100999"];
            Check.True(Rules.OptedOut("Opted.Out@Example.com", list, clean), "e-mail in capitals");
            Check.True(Rules.OptedOut("+15550100999", list, clean), "number");
            Check.True(!Rules.OptedOut("+15550100998", list, clean), "another number");
        });
        yield return new("quiet hours are 21:00 to 08:00", () =>
        {
            Check.True(!Rules.InQuietHours(new TimeOnly(20, 59), clean), "20:59");
            Check.True(Rules.InQuietHours(new TimeOnly(21, 0), clean), "21:00");
            Check.True(Rules.InQuietHours(new TimeOnly(21, 30), clean), "21:30");
            Check.True(Rules.InQuietHours(new TimeOnly(7, 59), clean), "07:59");
            Check.True(!Rules.InQuietHours(new TimeOnly(8, 0), clean), "08:00");
            Check.Equal(new DateTime(2026, 11, 4, 8, 0, 0), Rules.QuietEnd(new DateTime(2026, 11, 3, 21, 30, 0)), "evening");
            Check.Equal(new DateTime(2026, 11, 4, 8, 0, 0), Rules.QuietEnd(new DateTime(2026, 11, 4, 6, 0, 0)), "early morning");
        });
        yield return new("SMS segments", () =>
        {
            Check.Equal(1, Rules.Segments(160, clean), "160 characters");
            Check.Equal(2, Rules.Segments(161, clean), "161 characters");
            Check.Equal(2, Rules.Segments(306, clean), "306 characters");
            Check.Equal(3, Rules.Segments(307, clean), "307 characters");
            Check.Equal(3, Rules.Split(new string('x', 307), 3).Count(), "parts");
        });
        yield return new("a queued request must be a JSON object", () =>
        {
            Check.True(Rules.IsJsonObject("{\"template\":\"x\"}"), "object");
            Check.True(!Rules.IsJsonObject("[1]"), "array");
            Check.True(!Rules.IsJsonObject("<xml/>"), "not JSON");
        });
        yield return new("three attempts, then the dead-letter folder", () =>
        {
            var t = new DateTime(2026, 11, 3, 9, 0, 0);
            Check.Equal(t.AddMilliseconds(1000), Rules.NextAttempt(t, 1, 1000, clean), "after the 1st");
            Check.Equal(t.AddMilliseconds(2000), Rules.NextAttempt(t, 2, 1000, clean), "after the 2nd");
            Check.Equal(null, Rules.NextAttempt(t, 3, 1000, clean), "after the 3rd");
        });
    }
}
