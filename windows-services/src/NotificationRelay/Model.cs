using HarborMutual.Services.Kit;

namespace HarborMutual.Services.Relay;

public enum Channel { Email, Sms }

public enum MessageStatus { Queued, Deferred, Retrying, Delivered, Dead, Suppressed, Rejected }

public sealed class Template
{
    public string Id { get; set; } = "";
    public Channel Channel { get; set; }
    public string? Subject { get; set; }
    public string Body { get; set; } = "";
}

public sealed class Message
{
    public string Id { get; set; } = "";
    /// <summary>The queue file it came from, "api", or "msmq" (the notifications queue).</summary>
    public string Source { get; set; } = "";
    /// <summary>MSMQ message id of a request taken from the notifications queue.</summary>
    public string? QueueMessageId { get; set; }
    public Channel? Channel { get; set; }
    public string? To { get; set; }
    public string? Template { get; set; }
    public Dictionary<string, string> Data { get; set; } = [];
    public MessageStatus Status { get; set; }
    public string? Reason { get; set; }
    public string? Detail { get; set; }
    public int Attempts { get; set; }
    public int? Segments { get; set; }
    public DateTime ReceivedAt { get; set; }
    public DateTime? DeliverAfter { get; set; }
    public DateTime? NextAttemptAt { get; set; }
    public DateTime? DeliveredAt { get; set; }
    /// <summary>The delivered (or dead-lettered) file, relative to the data folder.</summary>
    public string? Outbox { get; set; }
}

public sealed class RelayRecord : IRecord
{
    public List<Template> Templates { get; set; } = [];
    public List<string> OptOuts { get; set; } = [];
    public List<Message> Messages { get; set; } = [];
    public int NextNumber { get; set; } = 1;
    public List<Activity> Activity { get; set; } = [];
}

/// <summary>A contract: the suite, the monitor and the documents use these templates and opt-outs.</summary>
public static class Seed
{
    public static RelayRecord Record() => new()
    {
        Templates =
        [
            new()
            {
                Id = "payment_reminder", Channel = Channel.Email,
                Subject = "Your Harbor Mutual payment of {{amount}} is due on {{due_date}}",
                Body = "Dear {{name}},\n\nYour installment of {{amount}} for policy {{policy_id}} is due on {{due_date}}.\n\nHarbor Mutual Billing",
            },
            new()
            {
                Id = "payment_reminder_sms", Channel = Channel.Sms,
                Body = "Harbor Mutual: {{amount}} for policy {{policy_id}} is due {{due_date}}. Reply STOP to opt out.",
            },
            new()
            {
                Id = "claim_received", Channel = Channel.Email,
                Subject = "We received your claim {{claim_id}}",
                Body = "Dear {{name}},\n\nWe received claim {{claim_id}} and will contact you within two business days.\n\nHarbor Mutual Claims",
            },
            new()
            {
                Id = "claim_update_sms", Channel = Channel.Sms,
                Body = "Harbor Mutual: claim {{claim_id}}: {{note}}",
            },
            new()
            {
                Id = "service_alert", Channel = Channel.Email,
                Subject = "[{{severity}}] {{service}} is {{state}}",
                Body = "{{service}} is {{state}} since {{since}}.\n\n{{detail}}\n\nHarbor Mutual Service Monitor",
            },
        ],
        OptOuts = ["opted.out@example.com", "+15550100999"],
    };
}
