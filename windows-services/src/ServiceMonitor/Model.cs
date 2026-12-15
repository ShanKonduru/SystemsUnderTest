using HarborMutual.Services.Kit;

namespace HarborMutual.Services.Monitor;

public enum TargetState { Unknown, Up, Degraded, Down }

public sealed class Target
{
    public string Name { get; set; } = "";
    /// <summary>http://host:port (checks GET /health), scm:ServiceName (asks the Service Control Manager) or
    /// msmq:queue (counts the messages waiting on an MSMQ queue).</summary>
    public string Endpoint { get; set; } = "";
    public TargetState State { get; set; }
    public DateTime? LastChecked { get; set; }
    public int? LatencyMs { get; set; }
    /// <summary>Messages waiting, for an msmq: target.</summary>
    public int? Messages { get; set; }
    public string? Error { get; set; }
    public int ConsecutiveFailures { get; set; }
    public int Checks { get; set; }
}

public sealed class Alert
{
    public string Id { get; set; } = "";
    public string Target { get; set; } = "";
    public DateTime OpenedAt { get; set; }
    public DateTime? ResolvedAt { get; set; }
    public int Failures { get; set; }
    public string? Error { get; set; }
    /// <summary>The relay message ids of the "down" and "up again" notices, when a relay is configured.</summary>
    public List<string> Notices { get; set; } = [];
    /// <summary>The MSMQ message ids of the notices sent to the relay's notifications queue (no --relay-url).</summary>
    public List<string> QueuedNotices { get; set; } = [];
    public string? NoticeError { get; set; }
}

public sealed class MonitorRecord : IRecord
{
    public List<Target> Targets { get; set; } = [];
    public List<Alert> Alerts { get; set; } = [];
    public List<Activity> Activity { get; set; } = [];
}
