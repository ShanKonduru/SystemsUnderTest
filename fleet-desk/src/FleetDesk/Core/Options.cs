// Harbor Mutual Fleet Desk - launch options: the test hooks. Each has a FLEETDESK_* variable; the command line wins.
using System.Globalization;
using System.IO;

namespace HarborMutual.FleetDesk.Core;

public sealed class Options
{
    public bool Reset { get; set; }
    public string Today { get; set; } = "2026-11-03";
    public string Data { get; set; } = "";
    public string Release { get; set; } = "v1";
    public int? ReleaseSeed { get; set; }
    public int Drift { get; set; }
    public int LatencyMs { get; set; } = 800;
    public string Password { get; set; } = "harbor";
    public string? ExportDir { get; set; }
    public IReadOnlyList<string> Defects { get; set; } = Array.Empty<string>();
    public bool Help { get; set; }
    public bool SelfTest { get; set; }
    public string? LocatorMap { get; set; }
    public string? Out { get; set; }

    public int ThisYear => int.Parse(Today[..4], CultureInfo.InvariantCulture);

    public const string HelpText = """
        Harbor Mutual Fleet Desk

          FleetDesk.exe [options]                      the app
          fleetdesk-cli.exe --self-test                the built-in checks, exit 0 = all passed
          fleetdesk-cli.exe --locator-map R [--out FILE] [--release-seed N]

        Options (each with its environment variable; the command line wins):
          --reset                start from the seed data
          --today YYYY-MM-DD     fixed "today"                          FLEETDESK_TODAY (2026-11-03)
          --data DIR             system of record and locator map       FLEETDESK_DATA (fleet-desk\data)
          --release v1..v4       UI release                             FLEETDESK_RELEASE (v1)
          --release-seed N       repeatable v3/v4 AutomationIds         FLEETDESK_RELEASE_SEED (random)
          --drift N              new AutomationIds every N seconds      FLEETDESK_DRIFT_SECONDS (0 = off, else 2-300)
          --latency-ms N         how long rating the fleet takes        FLEETDESK_LATENCY_MS (800, 0-30000)
          --password TEXT        sign-in password                       FLEETDESK_PASSWORD (harbor)
          --export-dir DIR       folder the Save dialog opens in        FLEETDESK_EXPORT_DIR (Documents)
          --defects a,b          test runs only: planted defects        FLEETDESK_DEFECTS (none)
          --help                 this text
        """;

    static readonly (string Option, string Variable)[] Variables =
    {
        ("--today", "FLEETDESK_TODAY"), ("--data", "FLEETDESK_DATA"), ("--release", "FLEETDESK_RELEASE"),
        ("--release-seed", "FLEETDESK_RELEASE_SEED"), ("--drift", "FLEETDESK_DRIFT_SECONDS"),
        ("--latency-ms", "FLEETDESK_LATENCY_MS"), ("--password", "FLEETDESK_PASSWORD"),
        ("--export-dir", "FLEETDESK_EXPORT_DIR"), ("--defects", "FLEETDESK_DEFECTS"),
    };
    static readonly HashSet<string> Valued = new()
    {
        "--today", "--data", "--release", "--release-seed", "--drift", "--latency-ms", "--password", "--export-dir",
        "--defects", "--locator-map", "--out",
    };
    public static readonly string[] Releases = { "v1", "v2", "v3", "v4" };

    public static Options Parse(IReadOnlyList<string> args, Func<string, string?> env, string appDir)
    {
        var o = new Options { Data = Path.Combine(appDir, "data") };
        var raw = new Dictionary<string, string>();
        foreach (var (option, variable) in Variables)
        {
            string? v = env(variable);
            if (!string.IsNullOrEmpty(v)) raw[option] = v;
        }
        for (int i = 0; i < args.Count; i++)
        {
            string a = args[i];
            string? value = null;
            int eq = a.IndexOf('=');
            if (a.StartsWith("--", StringComparison.Ordinal) && eq > 0) { value = a[(eq + 1)..]; a = a[..eq]; }
            switch (a)
            {
                case "--reset": o.Reset = true; break;
                case "--help": o.Help = true; break;
                case "--self-test": o.SelfTest = true; break;
                default:
                    if (!Valued.Contains(a)) throw new OptionsException($"Unknown option {a}. See --help.");
                    if (value is null)
                    {
                        if (i + 1 >= args.Count) throw new OptionsException($"{a} needs a value.");
                        value = args[++i];
                    }
                    raw[a] = value;
                    break;
            }
        }
        foreach (var (key, v) in raw)
        {
            switch (key)
            {
                case "--today":
                    if (!DateOnly.TryParseExact(v, "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None, out _))
                        throw new OptionsException($"{key} must be a date like 2026-11-03.");
                    o.Today = v; break;
                case "--release":
                case "--locator-map":
                    if (!Releases.Contains(v)) throw new OptionsException($"{key} must be one of v1, v2, v3, v4.");
                    if (key == "--release") o.Release = v; else o.LocatorMap = v;
                    break;
                case "--release-seed": o.ReleaseSeed = Whole(v, key, 0, int.MaxValue); break;
                case "--drift":
                    o.Drift = Whole(v, key, 0, 300);
                    if (o.Drift == 1) throw new OptionsException($"{key} must be 0 (off) or from 2 to 300.");
                    break;
                case "--latency-ms": o.LatencyMs = Whole(v, key, 0, 30000); break;
                case "--password":
                    if (v.Length == 0) throw new OptionsException($"{key} must not be empty.");
                    o.Password = v; break;
                case "--defects": o.Defects = Core.Defects.Parse(v); break;
                case "--data": o.Data = Path.GetFullPath(v); break;
                case "--export-dir": o.ExportDir = Path.GetFullPath(v); break;
                case "--out": o.Out = Path.GetFullPath(v); break;
            }
        }
        return o;
    }

    static int Whole(string text, string option, int lo, int hi)
    {
        if (!long.TryParse(text, NumberStyles.None, CultureInfo.InvariantCulture, out long n) || n < lo || n > hi)
            throw new OptionsException($"{option} must be a whole number from {lo} to {hi}.");
        return (int)n;
    }
}
