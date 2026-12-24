using Microsoft.AspNetCore.Builder;
using Microsoft.Extensions.DependencyInjection;

namespace HarborMutual.Services.Kit;

/// <summary>What the kit's host needs from a service.</summary>
public interface IHarborService
{
    /// <summary>Short name: the bin and data folder (DocumentIntake).</summary>
    string Name { get; }
    /// <summary>Windows service name (HarborDocumentIntake).</summary>
    string ServiceName { get; }
    string DisplayName { get; }
    string Description { get; }
    /// <summary>Environment variable prefix (INTAKE).</summary>
    string Prefix { get; }
    int DefaultPort { get; }
    /// <summary>Where the service clock starts by default (yyyy-MM-ddTHH:mm:ss).</summary>
    string DefaultClock { get; }
    IReadOnlyList<string> KnownDefects { get; }
    IEnumerable<OptionDef> ExtraOptions { get; }
    /// <summary>The MSMQ queues the service reads and writes (names under the --msmq prefix).</summary>
    IReadOnlyList<QueueSpec> Queues { get; }
    IEnumerable<SelfCheck> SelfTests();

    void Open(ServiceContext ctx);
    void Reset();
    void Log(string kind, object? detail = null);
    void Configure(IServiceCollection services);
    void Map(WebApplication app);
    object Status();
}

/// <summary>Everything a running service shares with its workers and endpoints.</summary>
public sealed class ServiceContext(IHarborService service, ServiceOptions options, string mode)
{
    public IHarborService Service { get; } = service;
    public ServiceOptions Options { get; } = options;
    public string Mode { get; } = mode;
    public ServiceClock Clock { get; } = new(options.Clock);
    public DefectSet Defects => Options.Defects;
    public string DataDir => Options.DataDir;
    public DateTime StartedAt { get; } = DateTime.Now;

    /// <summary>Message Queuing: the service's queues under the --msmq prefix (State off when --msmq off).</summary>
    public Msmq Msmq { get; } = Msmq.Connect(options["msmq"], service.Queues);

    /// <summary>One unit of work at a time: a worker holds it while it handles an item, and a sandbox reset waits for
    /// it, so a reset never lands in the middle of an item.</summary>
    public SemaphoreSlim Work { get; } = new(1, 1);

    public string PathIn(params string[] parts) => System.IO.Path.Combine([DataDir, .. parts]);

    public string Folder(params string[] parts)
    {
        var path = PathIn(parts);
        Directory.CreateDirectory(path);
        return path;
    }
}

/// <summary>Base of every service: owns the record.</summary>
public abstract class HarborService<TRecord> : IHarborService where TRecord : class, IRecord
{
    protected ServiceContext Ctx { get; private set; } = null!;
    protected RecordStore<TRecord> Store { get; private set; } = null!;

    public abstract string Name { get; }
    public abstract string ServiceName { get; }
    public abstract string DisplayName { get; }
    public abstract string Description { get; }
    public abstract string Prefix { get; }
    public abstract int DefaultPort { get; }
    public virtual string DefaultClock => ServiceOptions.DefaultClock;
    public abstract IReadOnlyList<string> KnownDefects { get; }
    public virtual IEnumerable<OptionDef> ExtraOptions => [];
    public virtual IReadOnlyList<QueueSpec> Queues => [];
    public abstract IEnumerable<SelfCheck> SelfTests();

    /// <summary>File name of the record in the data folder (intake.json).</summary>
    protected abstract string RecordFile { get; }
    protected abstract TRecord Seed();
    /// <summary>The work folders this service owns: created on open, emptied (in place) on reset.</summary>
    protected abstract IEnumerable<string> WorkFolders { get; }

    protected bool Has(string defect) => Ctx.Defects.Has(defect);

    public void Open(ServiceContext ctx)
    {
        Ctx = ctx;
        Directory.CreateDirectory(ctx.DataDir);
        if (ctx.Options.Reset) ClearFolders();
        foreach (var f in WorkFolders) ctx.Folder(f);
        Store = new RecordStore<TRecord>(ctx.PathIn(RecordFile), Seed, ctx.Options.Reset);
        if (ctx.Options.Reset)
        {
            ctx.Msmq.PurgeOwned();
            Log("reset");
        }
    }

    public virtual void Reset()
    {
        ClearFolders();
        foreach (var f in WorkFolders) Ctx.Folder(f);
        Ctx.Msmq.PurgeOwned();
        Store.Replace(Seed());
        Log("reset");
    }

    void ClearFolders()
    {
        foreach (var f in WorkFolders)
        {
            var dir = new DirectoryInfo(Ctx.PathIn(f));
            if (!dir.Exists) continue;
            foreach (var file in dir.EnumerateFiles()) file.Delete();
            foreach (var sub in dir.EnumerateDirectories()) sub.Delete(recursive: true);
        }
    }

    public void Log(string kind, object? detail = null) =>
        Store.Update(r => r.Activity.Add(new Activity { At = Ctx.Clock.Now, Kind = kind, Detail = detail }));

    public abstract void Configure(IServiceCollection services);
    public abstract void Map(WebApplication app);
    public abstract object Status();
}
