// Message Queuing (MSMQ) for the Harbor Mutual services, through the Windows MSMQ COM API (mqoa.dll): .NET 8 and 10
// have no System.Messaging, and the services take no third-party package for it. Every queue is a local private,
// transactional queue named .\private$\<prefix>.<name>, the prefix coming from --msmq (default "harbor"; "off" turns
// MSMQ off). A service creates the queues it uses when it starts, and empties the ones it owns on a reset.
using System.Globalization;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;

namespace HarborMutual.Services.Kit;

public enum QueueRole { In, Out }

/// <summary>A queue a service reads (In) or writes (Out). The queues a service owns are emptied by its reset; a
/// service that writes to another service's input queue doesn't own it.</summary>
public sealed record QueueSpec(string Name, QueueRole Role, bool Owned, string Help);

/// <summary>A message taken from a queue. Id is MSMQ's message id ({guid}\{number}); RawId is its 20 bytes, for
/// a reply's CorrelationId.</summary>
public sealed record QueueMessage(string Id, byte[] RawId, string Label, string Body, string? CorrelationId);

public sealed class MsmqException(string message, Exception? inner = null) : Exception(message, inner);

/// <summary>A transaction that takes a message and sends the replies together: commit, or abort and the message goes
/// back to the front of its queue. Disposed without a commit, it aborts.</summary>
public sealed class MsmqTransaction : IDisposable
{
    internal dynamic Com { get; }
    bool done;

    internal MsmqTransaction(dynamic com) => Com = com;

    public void Commit()
    {
        Msmq.Call(() => Com.Commit(), "commit");
        done = true;
    }

    public void Abort()
    {
        if (done) return;
        done = true;
        Msmq.Call(() => Com.Abort(), "abort");
    }

    public void Dispose()
    {
        try
        {
            Abort();
        }
        catch (MsmqException)
        {
        }
        Msmq.Release(Com);
    }
}

/// <summary>One open queue handle.</summary>
public sealed class MsmqQueue : IDisposable
{
    internal dynamic Com { get; }
    public string Path { get; }

    internal MsmqQueue(dynamic com, string path)
    {
        Com = com;
        Path = path;
    }

    /// <summary>Waits up to timeout for a message to arrive; true when one is waiting.</summary>
    public bool Peek(TimeSpan timeout) => Msmq.Call(() =>
    {
        object? m = Com.Peek(false, false, (int)timeout.TotalMilliseconds);
        Msmq.Release(m);
        return m is not null;
    }, "peek at " + Path);

    /// <summary>Takes the first message, inside tx; null when the queue is empty.</summary>
    public QueueMessage? Receive(MsmqTransaction tx) => Msmq.Call(() =>
    {
        object? m = Com.Receive(tx.Com, false, true, 0);
        return m is null ? null : Msmq.Read(m);
    }, "receive from " + Path);

    public void Dispose()
    {
        try
        {
            Com.Close();
        }
        catch (COMException)
        {
        }
        Msmq.Release(Com);
    }
}

public sealed partial class Msmq
{
    public const string Off = "off";
    public const string DefaultPrefix = "harbor";

    // MSMQ COM constants (mqoa.idl).
    const int ReceiveAccess = 1, SendAccess = 2, PeekAccess = 32, DenyNone = 0, SingleMessage = 3;
    const int QueueExists = unchecked((int)0xC00E0005), QueueNotFound = unchecked((int)0xC00E0003);

    [GeneratedRegex("^(off|[a-z0-9][a-z0-9-]{0,39})$")]
    private static partial Regex PrefixRule();

    public static string? CheckPrefix(string v) =>
        PrefixRule().IsMatch(v) ? null : "\"off\" or a queue-name prefix: lower-case letters, digits and '-', at most 40";

    Msmq(string prefix, string state, string? problem, IReadOnlyList<QueueSpec> queues)
    {
        Prefix = prefix;
        State = state;
        Problem = problem;
        Queues = queues;
    }

    public string Prefix { get; }
    /// <summary>on, off, or unavailable (MSMQ is not installed or not running, or a queue could not be made).</summary>
    public string State { get; }
    public string? Problem { get; }
    public bool On => State == "on";
    public IReadOnlyList<QueueSpec> Queues { get; }

    /// <summary>Connects and makes sure every queue the service uses exists. Never throws: a machine without MSMQ
    /// gets a service that runs without it and says so (State, /api/queues, /health).</summary>
    public static Msmq Connect(string prefix, IEnumerable<QueueSpec> queues)
    {
        var list = queues.ToList();
        if (prefix == Off) return new Msmq(prefix, Off, null, list);
        if (Type.GetTypeFromProgID("MSMQ.MSMQQueueInfo", throwOnError: false) is null)
            return new Msmq(prefix, "unavailable", "Message Queuing (MSMQ) is not installed", list);
        var mq = new Msmq(prefix, "on", null, list);
        try
        {
            foreach (var q in list) mq.Ensure(q.Name);
            return mq;
        }
        catch (MsmqException e)
        {
            return new Msmq(prefix, "unavailable", e.Message, list);
        }
    }

    /// <summary>.\private$\&lt;prefix&gt;.&lt;name&gt;; a name with a backslash is a full path already.</summary>
    public string PathOf(string name) => name.Contains('\\') ? name : $@".\private$\{Prefix}.{name}";

    /// <summary>Creates the queue (transactional) unless it exists. A new queue gets an explicit DACL: SYSTEM,
    /// Administrators and its creator have full control; authenticated users may send, peek and receive, so a
    /// service running as LocalSystem and a client running as a user can share it.</summary>
    public bool Ensure(string name)
    {
        var path = PathOf(name);
        dynamic info = Create("MSMQ.MSMQQueueInfo");
        try
        {
            info.PathName = path;
            info.Label = "Harbor Mutual " + name;
            try
            {
                info.Create(true, false);
            }
            catch (COMException e) when (e.HResult == QueueExists)
            {
                return false;
            }
            catch (COMException e)
            {
                throw new MsmqException($"cannot create {path}: {Describe(e)}", e);
            }
            string formatName = info.FormatName;
            Secure(formatName);
            return true;
        }
        finally
        {
            Release(info);
        }
    }

    static void Secure(string formatName)
    {
        var self = WindowsIdentity.GetCurrent().User?.Value ?? "SY";
        // MSMQ rights: 0xF003F full control; 0x20027 = receive (delete + peek), send, get properties and permissions.
        var sd = new RawSecurityDescriptor($"D:P(A;;0xf003f;;;SY)(A;;0xf003f;;;BA)(A;;0xf003f;;;{self})(A;;0x20027;;;AU)");
        var bytes = new byte[sd.BinaryLength];
        sd.GetBinaryForm(bytes, 0);
        var hr = MQSetQueueSecurity(formatName, DaclSecurityInformation, bytes);
        if (hr < 0) throw new MsmqException($"cannot set the permissions of {formatName}: 0x{hr:X8}");
    }

    const uint DaclSecurityInformation = 4;

    [DllImport("mqrt.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    static extern int MQSetQueueSecurity(string formatName, uint securityInformation, byte[] securityDescriptor);

    public MsmqQueue OpenToReceive(string name) => Open(name, ReceiveAccess);

    MsmqQueue Open(string name, int access)
    {
        var path = PathOf(name);
        dynamic info = Create("MSMQ.MSMQQueueInfo");
        try
        {
            info.PathName = path;
            return Call(() => new MsmqQueue(info.Open(access, DenyNone), path), "open " + path);
        }
        finally
        {
            Release(info);
        }
    }

    public MsmqTransaction Begin()
    {
        dynamic dispenser = Create("MSMQ.MSMQTransactionDispenser");
        try
        {
            return Call(() => new MsmqTransaction(dispenser.BeginTransaction()), "begin a transaction");
        }
        finally
        {
            Release(dispenser);
        }
    }

    /// <summary>Sends one message, inside tx or as a transaction of its own; returns its message id.</summary>
    public string Send(string name, string label, string body, MsmqTransaction? tx = null, byte[]? correlationId = null)
    {
        using var queue = Open(name, SendAccess);
        dynamic msg = Create("MSMQ.MSMQMessage");
        try
        {
            return Call(() =>
            {
                msg.Label = label.Length > 249 ? label[..249] : label;
                msg.Body = body;
                if (correlationId is not null) msg.CorrelationId = correlationId;
                if (tx is null) msg.Send(queue.Com, SingleMessage);
                else msg.Send(queue.Com, tx.Com);
                return FormatId((byte[])msg.Id);
            }, "send to " + queue.Path);
        }
        finally
        {
            Release(msg);
        }
    }

    /// <summary>Messages waiting; null when the queue doesn't exist (or MSMQ is off).</summary>
    public int? Depth(string name)
    {
        if (!On) return null;
        try
        {
            using var queue = Open(name, PeekAccess);
            return Call(() =>
            {
                var n = 0;
                dynamic? m = queue.Com.PeekCurrent(false, false, 0);
                while (m is not null)
                {
                    n++;
                    Release(m);
                    m = queue.Com.PeekNext(false, false, 0);
                }
                return n;
            }, "count " + queue.Path);
        }
        catch (MsmqException e) when (e.InnerException is COMException { HResult: QueueNotFound })
        {
            return null;
        }
    }

    /// <summary>Empties the queues this service owns (a reset).</summary>
    public void PurgeOwned()
    {
        if (!On) return;
        foreach (var q in Queues.Where(q => q.Owned))
        {
            using var queue = Open(q.Name, ReceiveAccess);
            Call(() => queue.Com.Purge(), "purge " + queue.Path);
        }
    }

    /// <summary>What GET /api/queues answers.</summary>
    public object Describe() => new
    {
        msmq = State,
        prefix = Prefix,
        problem = Problem,
        queues = Queues.Select(q => new
        {
            name = q.Name,
            path = On || State == "unavailable" ? PathOf(q.Name) : null,
            role = q.Role,
            owned = q.Owned,
            transactional = true,
            messages = SafeDepth(q.Name),
            help = q.Help,
        }).ToList(),
    };

    int? SafeDepth(string name)
    {
        try
        {
            return Depth(name);
        }
        catch (MsmqException)
        {
            return null;
        }
    }

    internal static QueueMessage Read(object com)
    {
        dynamic m = com;
        try
        {
            byte[] raw = (byte[])m.Id;
            object? body = m.Body;
            var text = body switch
            {
                null => "",
                string s => s,
                byte[] b => Encoding.UTF8.GetString(b).TrimStart('﻿'),
                _ => Convert.ToString(body, CultureInfo.InvariantCulture) ?? "",
            };
            byte[] corr = (byte[])m.CorrelationId;
            return new QueueMessage(FormatId(raw), raw, (string?)m.Label ?? "", text,
                                    corr.Any(b => b != 0) ? FormatId(corr) : null);
        }
        finally
        {
            Release(m);
        }
    }

    /// <summary>MSMQ's message id: a GUID and a sequence number, written guid\number as System.Messaging did.</summary>
    public static string FormatId(byte[] id) =>
        id.Length == 20
            ? new Guid(id.AsSpan(0, 16)).ToString() + "\\" + BitConverter.ToUInt32(id, 16).ToString(CultureInfo.InvariantCulture)
            : Convert.ToHexString(id);

    static dynamic Create(string progId)
    {
        var type = Type.GetTypeFromProgID(progId, throwOnError: false)
                   ?? throw new MsmqException("Message Queuing (MSMQ) is not installed");
        try
        {
            return Activator.CreateInstance(type)!;
        }
        catch (COMException e)
        {
            throw new MsmqException($"cannot create {progId}: {Describe(e)}", e);
        }
    }

    internal static T Call<T>(Func<T> action, string what)
    {
        try
        {
            return action();
        }
        catch (COMException e)
        {
            throw new MsmqException($"cannot {what}: {Describe(e)}", e);
        }
    }

    internal static void Call(Action action, string what) => Call(() =>
    {
        action();
        return true;
    }, what);

    internal static void Release(object? com)
    {
        if (com is not null && Marshal.IsComObject(com)) Marshal.FinalReleaseComObject(com);
    }

    static string Describe(COMException e) => $"0x{e.HResult:X8} {e.Message.Trim()}";
}
