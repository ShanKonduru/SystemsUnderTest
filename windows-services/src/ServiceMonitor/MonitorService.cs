using Stopwatch = System.Diagnostics.Stopwatch;
using System.Net.Http.Json;
using System.ServiceProcess;
using System.Text.Json;
using HarborMutual.Services.Kit;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.DependencyInjection;

namespace HarborMutual.Services.Monitor;

/// <summary>Checks every target each --interval-ms (GET /health, the Service Control Manager for scm: targets, the
/// backlog of an MSMQ queue for msmq: targets), opens an alert after --fail-threshold failures in a row, resolves it
/// when the target answers again, and sends both as e-mail through the Notification Relay: over HTTP when --relay-url
/// is set, else on the relay's MSMQ queue &lt;prefix&gt;.notifications.</summary>
public sealed class MonitorService : HarborService<MonitorRecord>
{
    public override string Name => "ServiceMonitor";
    public override string ServiceName => "HarborServiceMonitor";
    public override string DisplayName => "Harbor Mutual Service Monitor";
    public override string Description => "Watches the Harbor Mutual services and raises alerts";
    public override string Prefix => "MONITOR";
    public override int DefaultPort => 8724;
    public override IReadOnlyList<string> KnownDefects => Rules.Defects;
    protected override string RecordFile => "monitor.json";
    protected override IEnumerable<string> WorkFolders => [];

    public override IEnumerable<OptionDef> ExtraOptions =>
    [
        new("targets", Rules.DefaultTargets,
            "What to watch: name=http://host:port, name=scm:ServiceName or name=msmq:queue, comma-separated",
            Check: Rules.CheckTargets),
        OptionDef.Int("interval-ms", 5000, 200, 600000, "Time between two rounds of checks"),
        OptionDef.Int("timeout-ms", 2000, 100, 60000, "A check that takes longer has failed"),
        OptionDef.Int("slow-ms", 1000, 10, 60000, "A healthy answer this slow or slower is degraded"),
        OptionDef.Int("fail-threshold", 3, 1, 20, "Failed checks in a row that open an alert"),
        OptionDef.Int("backlog-warn", 100, 1, 1000000, "An msmq: target with this many messages waiting is degraded"),
        OptionDef.Text("relay-url", "", "Notification Relay to send alerts through over HTTP (empty = its MSMQ queue)"),
        OptionDef.Text("alert-to", "ops@harbormutual.example", "Recipient of the alert notices"),
    ];

    public const string NotificationsQueue = "notifications";

    public override IReadOnlyList<QueueSpec> Queues =>
    [
        new(NotificationsQueue, QueueRole.Out, false, "Alert notices for the Notification Relay (service_alert)"),
    ];

    protected override MonitorRecord Seed() => new()
    {
        Targets = Rules.ParseTargets(Ctx.Options["targets"]).Select(t => new Target { Name = t.Name, Endpoint = t.Endpoint }).ToList(),
    };

    static readonly HttpClient http = new() { Timeout = Timeout.InfiniteTimeSpan };

    /// <summary>The record follows --targets: a target kept with the same endpoint keeps its state.</summary>
    public void SyncTargets()
    {
        var wanted = Rules.ParseTargets(Ctx.Options["targets"]);
        Store.Update(r =>
        {
            r.Targets = wanted.Select(w => r.Targets.FirstOrDefault(t => t.Name == w.Name && t.Endpoint == w.Endpoint)
                                           ?? new Target { Name = w.Name, Endpoint = w.Endpoint }).ToList();
        });
    }

    public IReadOnlyList<(string Name, string Endpoint)> Targets() =>
        Store.Read(r => r.Targets.Select(t => (t.Name, t.Endpoint)).ToList());

    /// <summary>One check of one target. A null timeout waits as long as the target takes.</summary>
    public async Task CheckAsync(string name, string endpoint, TimeSpan? timeout, CancellationToken stop)
    {
        var watch = Stopwatch.StartNew();
        bool healthy;
        string? error = null;
        if (endpoint.StartsWith("msmq:", StringComparison.OrdinalIgnoreCase))
        {
            var (messages, problem) = await Task.Run(() => Queue(endpoint[5..]), stop);
            var queueState = Rules.ClassifyQueue(messages, Ctx.Options.Int("backlog-warn"), Has);
            await Record(name, queueState, (int)watch.ElapsedMilliseconds,
                         problem ?? (queueState == TargetState.Degraded ? $"{messages} messages waiting" : null), messages);
            return;
        }
        if (endpoint.StartsWith("scm:", StringComparison.OrdinalIgnoreCase))
        {
            (healthy, error) = Scm(endpoint[4..]);
        }
        else
        {
            using var cts = CancellationTokenSource.CreateLinkedTokenSource(stop);
            if (timeout is { } t) cts.CancelAfter(t);
            try
            {
                using var response = await http.GetAsync(endpoint + "/health", cts.Token);
                var body = await response.Content.ReadAsStringAsync(cts.Token);
                healthy = response.IsSuccessStatusCode && Running(body);
                if (!healthy) error = $"HTTP {(int)response.StatusCode}";
            }
            catch (OperationCanceledException) when (!stop.IsCancellationRequested)
            {
                healthy = false;
                error = "timeout";
            }
            catch (HttpRequestException e)
            {
                healthy = false;
                error = e.HttpRequestError == HttpRequestError.ConnectionError ? "connection refused" : e.Message;
            }
        }
        var latency = (int)watch.ElapsedMilliseconds;
        var state = Rules.Classify(healthy, latency, Ctx.Options.Int("slow-ms"), Has);
        await Record(name, state, latency, error);
    }

    (int? Messages, string? Problem) Queue(string queue)
    {
        if (!Ctx.Msmq.On) return (null, Ctx.Msmq.State == Msmq.Off ? "msmq is off" : "msmq unavailable: " + Ctx.Msmq.Problem);
        try
        {
            return Ctx.Msmq.Depth(queue) is { } n ? (n, null) : (null, "queue not found");
        }
        catch (MsmqException e)
        {
            return (null, e.Message);
        }
    }

    static bool Running(string body)
    {
        try
        {
            using var doc = JsonDocument.Parse(body);
            return doc.RootElement.TryGetProperty("status", out var s) && s.GetString() == "running";
        }
        catch (JsonException)
        {
            return false;
        }
    }

    static (bool, string?) Scm(string serviceName)
    {
        try
        {
            using var sc = new ServiceController(serviceName);
            var status = sc.Status;
            return status == ServiceControllerStatus.Running ? (true, null) : (false, "service " + status.ToString().ToLowerInvariant());
        }
        catch (InvalidOperationException)
        {
            return (false, "service not installed");
        }
    }

    async Task Record(string name, TargetState state, int latency, string? error, int? messages = null)
    {
        var now = Ctx.Clock.Now;
        var threshold = Ctx.Options.Int("fail-threshold");
        Alert? opened = null, resolved = null;
        Store.Update(r =>
        {
            var t = r.Targets.FirstOrDefault(x => x.Name == name);
            if (t is null) return;    // a reset while the check was out
            var before = t.State;
            t.State = state;
            t.LastChecked = now;
            t.LatencyMs = latency;
            t.Error = error;
            t.Messages = messages;
            t.Checks++;
            t.ConsecutiveFailures = state == TargetState.Down ? t.ConsecutiveFailures + 1 : 0;
            if (before != state)
                r.Activity.Add(new Activity { At = now, Kind = "state_changed", Detail = new { target = name, from = before, to = state } });
            var open = r.Alerts.FirstOrDefault(a => a.Target == name && a.ResolvedAt is null);
            if (open is null && state == TargetState.Down && Rules.ShouldOpen(t.ConsecutiveFailures, threshold, Has))
            {
                opened = new Alert { Id = Rules.AlertId(r.Alerts.Count + 1), Target = name, OpenedAt = now, Failures = t.ConsecutiveFailures, Error = error };
                r.Alerts.Add(opened);
                r.Activity.Add(new Activity { At = now, Kind = "alert_opened", Detail = new { alert_id = opened.Id, target = name } });
            }
            else if (open is not null && Rules.ShouldResolve(state, Has))
            {
                open.ResolvedAt = now;
                resolved = open;
                r.Activity.Add(new Activity { At = now, Kind = "alert_resolved", Detail = new { alert_id = open.Id, target = name } });
            }
        });
        if (opened is not null) await Notify(opened, "down", opened.OpenedAt);
        if (resolved is not null) await Notify(resolved, "up again", resolved.ResolvedAt!.Value);
    }

    async Task Notify(Alert alert, string state, DateTime since)
    {
        var relay = Ctx.Options["relay-url"].TrimEnd('/');
        if (relay.Length == 0 && !Ctx.Msmq.On) return;
        var request = new
        {
            template = "service_alert",
            to = Ctx.Options["alert-to"],
            data = new Dictionary<string, string>
            {
                ["severity"] = state == "down" ? "CRITICAL" : "RESOLVED",
                ["service"] = alert.Target,
                ["state"] = state,
                ["since"] = since.ToString("yyyy-MM-dd HH:mm:ss"),
                ["detail"] = $"Alert {alert.Id}: {alert.Error ?? "no error"}",
            },
        };
        string? id = null, problem = null;
        if (relay.Length == 0)
        {
            try
            {
                var queued = Ctx.Msmq.Send(NotificationsQueue, alert.Id, Json.Serialize(request));
                Store.Update(r =>
                {
                    var a = r.Alerts.FirstOrDefault(x => x.Id == alert.Id);
                    a?.QueuedNotices.Add(queued);
                    a?.NoticeError = null;
                });
            }
            catch (MsmqException e)
            {
                Store.Update(r => r.Alerts.FirstOrDefault(x => x.Id == alert.Id)?.NoticeError = "notifications queue: " + e.Message);
            }
            return;
        }
        try
        {
            using var cts = new CancellationTokenSource(TimeSpan.FromSeconds(5));
            using var response = await http.PostAsJsonAsync(relay + "/api/messages", request, cts.Token);
            using var doc = JsonDocument.Parse(await response.Content.ReadAsStringAsync(cts.Token));
            if (response.IsSuccessStatusCode && doc.RootElement.TryGetProperty("id", out var v)) id = v.GetString();
            else problem = $"relay answered HTTP {(int)response.StatusCode}";
        }
        catch (Exception e) when (e is HttpRequestException or OperationCanceledException or JsonException)
        {
            problem = "relay unreachable: " + e.Message;
        }
        Store.Update(r =>
        {
            var a = r.Alerts.FirstOrDefault(x => x.Id == alert.Id);
            if (a is null) return;
            if (id is not null) a.Notices.Add(id);
            a.NoticeError = problem;
        });
    }

    public override void Configure(IServiceCollection services)
    {
        services.AddSingleton(this);
        services.AddHostedService<MonitorWorker>();
    }

    public override object Status() => Store.Read(r => new
    {
        overall = Rules.Overall(r.Targets.Select(t => t.State)),
        open_alerts = r.Alerts.Count(a => a.ResolvedAt is null),
    });

    public override void Map(WebApplication app)
    {
        app.MapGet("/api/status", () => Store.Read(r => new
        {
            overall = Rules.Overall(r.Targets.Select(t => t.State)),
            targets = r.Targets.ToDictionary(t => t.Name, t => t.State),
            open_alerts = r.Alerts.Count(a => a.ResolvedAt is null),
        }));
        app.MapGet("/api/targets", () => Store.Read(r => r.Targets.ToList()));
        app.MapGet("/api/alerts", ([FromQuery] bool? open) => Store.Read(r => r.Alerts
            .Where(a => open is null || (a.ResolvedAt is null) == open).ToList()));
    }

    public override IEnumerable<SelfCheck> SelfTests()
    {
        Func<string, bool> clean = _ => false;
        yield return new("targets", () =>
        {
            var t = Rules.ParseTargets("intake=http://127.0.0.1:8721/, svc=scm:HarborDocumentIntake");
            Check.Equal("intake http://127.0.0.1:8721 | svc scm:HarborDocumentIntake",
                        string.Join(" | ", t.Select(x => $"{x.Name} {x.Endpoint}")), "parsed");
            Check.True(Rules.CheckTargets("x=ftp://host") is not null, "ftp is refused");
            Check.True(Rules.CheckTargets(Rules.DefaultTargets) is null, "the default targets");
            Check.True(Rules.CheckTargets(@"q=msmq:billing.payments,r=msmq:.\private$\other.queue") is null, "msmq targets");
            Check.True(Rules.CheckTargets("q=msmq:") is not null, "a queue without a name");
            Check.True(Rules.CheckTargets("a=scm:A,a=scm:B") is not null, "a name twice is refused");
        });
        yield return new("up, degraded, down", () =>
        {
            Check.Equal(TargetState.Up, Rules.Classify(true, 999, 1000, clean), "999 ms");
            Check.Equal(TargetState.Degraded, Rules.Classify(true, 1000, 1000, clean), "1000 ms");
            Check.Equal(TargetState.Down, Rules.Classify(false, 5, 1000, clean), "unhealthy");
        });
        yield return new("a queue backlog is degraded, a missing queue down", () =>
        {
            Check.Equal(TargetState.Up, Rules.ClassifyQueue(99, 100, clean), "99 waiting");
            Check.Equal(TargetState.Degraded, Rules.ClassifyQueue(100, 100, clean), "100 waiting");
            Check.Equal(TargetState.Down, Rules.ClassifyQueue(null, 100, clean), "no queue");
        });
        yield return new("an alert opens on the third failure in a row", () =>
        {
            Check.True(!Rules.ShouldOpen(2, 3, clean), "two");
            Check.True(Rules.ShouldOpen(3, 3, clean), "three");
        });
        yield return new("a target that answers resolves its alert", () =>
        {
            Check.True(Rules.ShouldResolve(TargetState.Up, clean), "up");
            Check.True(Rules.ShouldResolve(TargetState.Degraded, clean), "degraded");
            Check.True(!Rules.ShouldResolve(TargetState.Down, clean), "down");
        });
        yield return new("overall status", () =>
        {
            Check.Equal("ok", Rules.Overall([TargetState.Up, TargetState.Up]), "all up");
            Check.Equal("degraded", Rules.Overall([TargetState.Up, TargetState.Degraded]), "one slow");
            Check.Equal("down", Rules.Overall([TargetState.Degraded, TargetState.Down]), "one down");
        });
    }
}
