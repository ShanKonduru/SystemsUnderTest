// Harbor Mutual Service Monitor - rules (pure), checked by --self-test.
//
// Planted defects (--defects / MONITOR_DEFECTS), off by default; where each one lives:
//   alert_on_first_failure   Rules.ShouldOpen        an alert opens on the first failed check, not the third
//   never_resolves           Rules.ShouldResolve     an alert stays open after the target is back
//   slow_counts_as_up        Rules.Classify          a slow answer counts as up, not degraded
//   no_check_timeout         MonitorWorker           checks run one after another with no timeout, so one hung
//                                                    target stalls every check
using System.Globalization;

namespace HarborMutual.Services.Monitor;

public static class Rules
{
    public static readonly string[] Defects =
    [
        "alert_on_first_failure", "never_resolves", "slow_counts_as_up", "no_check_timeout",
    ];

    public const string DefaultTargets =
        "intake=http://127.0.0.1:8721,scheduler=http://127.0.0.1:8722,relay=http://127.0.0.1:8723";

    /// <summary>name=endpoint pairs, comma-separated; an endpoint is http(s)://... or scm:ServiceName.</summary>
    public static List<(string Name, string Endpoint)> ParseTargets(string text)
    {
        var list = new List<(string, string)>();
        foreach (var part in text.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            var eq = part.IndexOf('=');
            if (eq <= 0) throw new FormatException($"\"{part}\" is not name=endpoint");
            var name = part[..eq].Trim();
            var endpoint = part[(eq + 1)..].Trim().TrimEnd('/');
            var ok = endpoint.StartsWith("scm:", StringComparison.OrdinalIgnoreCase) && endpoint.Length > 4 ||
                     Uri.TryCreate(endpoint, UriKind.Absolute, out var uri) && (uri.Scheme == "http" || uri.Scheme == "https");
            if (!ok) throw new FormatException($"\"{endpoint}\" is neither http(s)://... nor scm:ServiceName");
            if (list.Any(t => t.Item1 == name)) throw new FormatException($"target {name} is named twice");
            list.Add((name, endpoint));
        }
        return list;
    }

    public static string? CheckTargets(string text)
    {
        try
        {
            ParseTargets(text);
            return null;
        }
        catch (FormatException e)
        {
            return "name=http://host:port or name=scm:ServiceName, comma-separated (" + e.Message + ")";
        }
    }

    /// <summary>A healthy answer slower than --slow-ms is degraded.</summary>
    public static TargetState Classify(bool healthy, int latencyMs, int slowMs, Func<string, bool> has) =>
        !healthy ? TargetState.Down
        : latencyMs >= slowMs && !has("slow_counts_as_up") ? TargetState.Degraded
        : TargetState.Up;

    /// <summary>An alert opens after --fail-threshold failed checks in a row.</summary>
    public static bool ShouldOpen(int consecutiveFailures, int threshold, Func<string, bool> has) =>
        consecutiveFailures >= (has("alert_on_first_failure") ? 1 : threshold);

    /// <summary>An open alert is resolved by one check that reaches the target (up or degraded).</summary>
    public static bool ShouldResolve(TargetState state, Func<string, bool> has) =>
        state is TargetState.Up or TargetState.Degraded && !has("never_resolves");

    public static string AlertId(int number) => "ALR-" + number.ToString("D4", CultureInfo.InvariantCulture);

    /// <summary>The overall status: down if any target is down, degraded if any is degraded, else ok.</summary>
    public static string Overall(IEnumerable<TargetState> states)
    {
        var all = states.ToList();
        return all.Contains(TargetState.Down) ? "down"
            : all.Contains(TargetState.Degraded) ? "degraded"
            : all.Contains(TargetState.Unknown) ? "unknown"
            : "ok";
    }
}
