// Harbor Mutual Notification Relay - business rules (pure), checked by --self-test.
//
// Planted defects (--defects / RELAY_DEFECTS), off by default; where each one lives:
//   quiet_hours_off_by_one     Rules.InQuietHours     quiet hours start at 22:00 instead of 21:00
//   sms_segments_160           Rules.Segments         a long SMS is cut in 160-character parts (no room for the
//                                                     part header), so the count is wrong
//   optout_case_sensitive      Rules.OptedOut         an opted-out e-mail address written in other capitals gets mail
//   retry_forever              Rules.NextAttempt      a message the gateway keeps refusing is never dead-lettered
//   deferred_lost_on_restart   RelayWorker            SMS deferred by quiet hours are forgotten after a restart
//   poison_message_blocks_queue  NotificationQueueWorker  a request on the notifications queue that isn't JSON is
//                                                     put back instead of rejected, so it is retried forever and
//                                                     every request behind it waits
using System.Text.RegularExpressions;

namespace HarborMutual.Services.Relay;

public static partial class Rules
{
    public const int MaxAttempts = 3;
    public const int SmsSingle = 160;
    public const int SmsPart = 153;
    public static readonly TimeOnly QuietFrom = new(21, 0);
    public static readonly TimeOnly QuietUntil = new(8, 0);

    public static readonly string[] Defects =
    [
        "quiet_hours_off_by_one", "sms_segments_160", "optout_case_sensitive", "retry_forever", "deferred_lost_on_restart",
        "poison_message_blocks_queue",
    ];

    /// <summary>A request body the relay can read at all: a JSON object.</summary>
    public static bool IsJsonObject(string text)
    {
        try
        {
            using var doc = System.Text.Json.JsonDocument.Parse(text);
            return doc.RootElement.ValueKind == System.Text.Json.JsonValueKind.Object;
        }
        catch (System.Text.Json.JsonException)
        {
            return false;
        }
    }

    [GeneratedRegex(@"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
    private static partial Regex Email();

    [GeneratedRegex(@"^\+[1-9][0-9]{7,14}$")]
    private static partial Regex Phone();

    [GeneratedRegex(@"\{\{\s*([a-z_]+)\s*\}\}")]
    private static partial Regex Placeholder();

    public static bool ValidRecipient(Channel channel, string to) =>
        channel == Channel.Email ? Email().IsMatch(to) : Phone().IsMatch(to);

    /// <summary>Fills {{name}} placeholders; the first missing variable is returned instead.</summary>
    public static (string? Text, string? Missing) Render(string template, IReadOnlyDictionary<string, string> data)
    {
        string? missing = null;
        var text = Placeholder().Replace(template, m =>
        {
            if (data.TryGetValue(m.Groups[1].Value, out var v)) return v;
            missing ??= m.Groups[1].Value;
            return m.Value;
        });
        return missing is null ? (text, null) : (null, missing);
    }

    public static bool OptedOut(string to, IEnumerable<string> optOuts, Func<string, bool> has) =>
        optOuts.Any(o => string.Equals(o, to, has("optout_case_sensitive") || to.StartsWith('+')
                                                  ? StringComparison.Ordinal : StringComparison.OrdinalIgnoreCase));

    /// <summary>SMS are not sent from 21:00 to 08:00 on the service clock (e-mail is).</summary>
    public static bool InQuietHours(TimeOnly t, Func<string, bool> has) =>
        (has("quiet_hours_off_by_one") ? t >= new TimeOnly(22, 0) : t >= QuietFrom) || t < QuietUntil;

    public static DateTime QuietEnd(DateTime now)
    {
        var end = now.Date + QuietUntil.ToTimeSpan();
        return now < end ? end : end.AddDays(1);
    }

    /// <summary>Up to 160 characters is one SMS; longer, each part carries 153 (the rest is the part header).</summary>
    public static int Segments(int length, Func<string, bool> has)
    {
        if (length <= SmsSingle) return 1;
        var part = has("sms_segments_160") ? SmsSingle : SmsPart;
        return (length + part - 1) / part;
    }

    public static IEnumerable<string> Split(string text, int segments)
    {
        if (segments == 1)
        {
            yield return text;
            yield break;
        }
        var size = (text.Length + segments - 1) / segments;
        for (var i = 0; i < segments; i++)
            yield return $"({i + 1}/{segments}) " + text.Substring(i * size, Math.Min(size, text.Length - i * size));
    }

    /// <summary>After a failed attempt: retry after base × 2^(attempts-1), or null = dead after 3 attempts.</summary>
    public static DateTime? NextAttempt(DateTime now, int attempts, int retryBaseMs, Func<string, bool> has)
    {
        if (attempts >= MaxAttempts && !has("retry_forever")) return null;
        return now.AddMilliseconds(retryBaseMs * Math.Pow(2, Math.Min(attempts, 10) - 1));
    }
}
