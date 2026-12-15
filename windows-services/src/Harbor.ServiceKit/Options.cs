// Launch options of a Harbor Mutual service. Every option also has an environment variable, <PREFIX>_<NAME>
// (INTAKE_PORT, RELAY_DEFECTS...), so a Windows service can be configured either on its command line (binPath) or in
// its registry Environment value. The command line wins. An unknown option or a bad value is refused: exit code 2.
using System.Globalization;

namespace HarborMutual.Services.Kit;

public sealed class OptionsException(string message) : Exception(message);

/// <summary>One option. Check returns an error message for a bad value, or null.</summary>
public sealed record OptionDef(string Name, string Default, string Help, bool Flag = false, bool Env = true,
                               Func<string, string?>? Check = null)
{
    public static OptionDef Int(string name, int def, int min, int max, string help) =>
        new(name, def.ToString(CultureInfo.InvariantCulture), help, Check: v =>
            int.TryParse(v, NumberStyles.None, CultureInfo.InvariantCulture, out var n) && n >= min && n <= max
                ? null : $"an integer from {min} to {max}");

    public static OptionDef Text(string name, string def, string help) => new(name, def, help);

    public static OptionDef TimeOfDay(string name, string def, string help) =>
        new(name, def, help, Check: v => TimeOnly.TryParseExact(v, "HH:mm", CultureInfo.InvariantCulture,
                                                                  DateTimeStyles.None, out _) ? null : "a time HH:mm");
}

public sealed class ServiceOptions
{
    public const string DefaultClock = "2026-11-03T09:00:00";

    readonly Dictionary<string, string> values = new();
    readonly HashSet<string> flags = new();
    readonly string prefix;

    ServiceOptions(IReadOnlyList<OptionDef> defs, string prefix)
    {
        Defs = defs;
        this.prefix = prefix;
    }

    public IReadOnlyList<OptionDef> Defs { get; }
    public int Port { get; private set; }
    public DateTime Clock { get; private set; }
    public string DataDir { get; private set; } = "";
    public string SandboxToken => values["sandbox-token"];
    public DefectSet Defects { get; private set; } = DefectSet.None;
    public bool Reset => flags.Contains("reset");
    public bool Help => flags.Contains("help");
    public bool SelfTest => flags.Contains("self-test");
    public bool CreateQueues => flags.Contains("create-queues");

    public string this[string name] => values[name];
    public int Int(string name) => int.Parse(values[name], CultureInfo.InvariantCulture);
    public TimeOnly Time(string name) => TimeOnly.ParseExact(values[name], "HH:mm", CultureInfo.InvariantCulture);

    public string EnvName(OptionDef d) => prefix + "_" + d.Name.ToUpperInvariant().Replace('-', '_');

    static IEnumerable<OptionDef> Common(IHarborService svc) =>
    [
        new("data", DefaultDataDir(svc), "Folder of the system of record, the work folders and the log"),
        OptionDef.Int("port", svc.DefaultPort, 1, 65535, "Port of the HTTP status API (127.0.0.1 only)"),
        new("clock", svc.DefaultClock, "The service clock starts at this time (yyyy-MM-ddTHH:mm:ss), then runs in real time",
            Check: v => ParseClock(v) is null ? "a time yyyy-MM-ddTHH:mm:ss" : null),
        new("sandbox-token", "", "Token for /sandbox/* (header X-Sandbox-Token); empty = every sandbox call refused"),
        new("msmq", Msmq.DefaultPrefix, "Message Queuing: the queues are .\\private$\\<prefix>.<name>; \"off\" = no MSMQ",
            Check: Msmq.CheckPrefix),
        new("defects", "", "Test runs only: planted defects to switch on, comma-separated"),
        new("reset", "", "Start from the seed data (empties the record and the work folders)", Flag: true, Env: false),
        new("create-queues", "", "Create the service's MSMQ queues (if missing), list them and exit", Flag: true, Env: false),
        new("self-test", "", "Run the built-in checks of the business rules and exit, 0 = all passed", Flag: true, Env: false),
        new("help", "", "Show the options and exit", Flag: true, Env: false),
    ];

    /// <summary>bin\&lt;Service&gt;\ → windows-services\data\&lt;Service&gt;.</summary>
    static string DefaultDataDir(IHarborService svc) =>
        Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "..", "..", "data", svc.Name));

    static DateTime? ParseClock(string v) =>
        DateTime.TryParseExact(v, "yyyy-MM-dd'T'HH:mm:ss", CultureInfo.InvariantCulture, DateTimeStyles.None, out var t)
            ? t : null;

    public static ServiceOptions Parse(IHarborService svc, string[] args, Func<string, string?> env)
    {
        var defs = Common(svc).Concat(svc.ExtraOptions).ToList();
        var o = new ServiceOptions(defs, svc.Prefix);
        foreach (var d in defs.Where(d => !d.Flag))
        {
            var fromEnv = d.Env ? env(o.EnvName(d)) : null;
            o.values[d.Name] = string.IsNullOrEmpty(fromEnv) ? d.Default : fromEnv;
        }
        for (var i = 0; i < args.Length; i++)
        {
            var arg = args[i];
            if (!arg.StartsWith("--", StringComparison.Ordinal))
                throw new OptionsException($"Unexpected argument \"{arg}\". See --help.");
            var name = arg[2..];
            string? inline = null;
            var eq = name.IndexOf('=');
            if (eq >= 0)
            {
                inline = name[(eq + 1)..];
                name = name[..eq];
            }
            var def = defs.FirstOrDefault(d => d.Name == name)
                      ?? throw new OptionsException($"Unknown option --{name}. See --help.");
            if (def.Flag)
            {
                if (inline is not null) throw new OptionsException($"--{name} takes no value.");
                o.flags.Add(name);
                continue;
            }
            o.values[name] = inline ?? (i + 1 < args.Length ? args[++i] : throw new OptionsException($"--{name} needs a value."));
        }
        foreach (var d in defs.Where(d => d.Check is not null))
        {
            var problem = d.Check!(o.values[d.Name]);
            if (problem is not null)
                throw new OptionsException($"Bad value \"{o.values[d.Name]}\" for --{d.Name} ({o.EnvName(d)}): expected {problem}.");
        }
        o.Port = o.Int("port");
        o.Clock = ParseClock(o.values["clock"])!.Value;
        o.DataDir = Path.GetFullPath(o.values["data"]);
        o.Defects = DefectSet.Parse(o.values["defects"], svc.KnownDefects);
        return o;
    }

    public string HelpText()
    {
        var w = new StringWriter();
        w.WriteLine("Options (each also from its environment variable; the command line wins):");
        foreach (var d in Defs)
        {
            var head = d.Flag ? $"  --{d.Name}" : $"  --{d.Name} VALUE";
            var env = d.Env ? $" [{EnvName(d)}]" : "";
            var def = d.Flag || d.Default.Length == 0 ? "" : $" (default {d.Default})";
            w.WriteLine($"{head,-28}{d.Help}{env}{def}");
        }
        return w.ToString();
    }
}

/// <summary>Planted defects: a "buggy build" for test runs only. Off by default; an unknown name is refused. A service
/// never reveals which are on: not in its API, its record or its log.</summary>
public sealed class DefectSet
{
    public static readonly DefectSet None = new([]);
    readonly HashSet<string> active;

    DefectSet(IEnumerable<string> names) => active = new HashSet<string>(names, StringComparer.Ordinal);

    public static DefectSet Parse(string? text, IReadOnlyList<string> known)
    {
        var names = (text ?? "").Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        foreach (var n in names)
            if (!known.Contains(n))
                throw new OptionsException($"Unknown defect \"{n}\". Known: {string.Join(", ", known)}.");
        return new DefectSet(names);
    }

    public bool Has(string name) => active.Contains(name);
}
