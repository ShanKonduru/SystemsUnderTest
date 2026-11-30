// PharmacyAssist touch client: entry point and launch options (test hooks).
//
// The client is a thin front end: sign-in, search and dispensing are decided by the PharmacyAssist server
// (--server), which drives the station's hardware, the digital twin. Two builds of the same sources (build.bat):
//   bin\PharmacyAssist.exe      the touch client (Windows GUI subsystem)
//   bin\pharmacyassist-cli.exe  the same, as a console program, for --self-test and --locator-map
// Every option has an environment variable; the command line wins.

using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Text;
using System.Windows.Forms;

[assembly: AssemblyTitle("PharmacyAssist touch client (system under test)")]
[assembly: AssemblyVersion("0.1.0.0")]

namespace PharmacyAssist
{
    class OptionsException : Exception
    {
        public OptionsException(string message) : base(message) { }
    }

    class Options
    {
        public string Server = "http://127.0.0.1:8600";
        public string DataDir = DefaultDataDir;
        public string Release = "v1";
        public int ReleaseSeed = -1;
        public int DriftSeconds;
        public int PollMs = 250;
        public bool SelfTest;
        public string LocatorMapRelease;
        public string OutFile;
        public bool Help;

        public const string Usage =
            "PharmacyAssist.exe [options]\n" +
            "  --server URL            the PharmacyAssist server                PHARMACYASSIST_SERVER (http://127.0.0.1:8600)\n" +
            "  --data DIR              folder for the live locator map         PHARMACYASSIST_DATA (pharmacy-assist\\data\\client)\n" +
            "  --release v1|v2|v3|v4   UI release                              PHARMACYASSIST_RELEASE (v1)\n" +
            "  --release-seed N        make v3/v4 random names repeatable      PHARMACYASSIST_RELEASE_SEED\n" +
            "  --drift N               rename every control every N s          PHARMACYASSIST_DRIFT_SECONDS (0 = off, else 2-300)\n" +
            "  --poll-ms N             how often the station's readers are read PHARMACYASSIST_POLL_MS (250, 50-5000)\n" +
            "  --locator-map RELEASE   write the locator map and exit (with --out FILE, or to the console)\n" +
            "  --self-test             run the built-in checks and exit (0 = all passed)\n" +
            "  --help                  show this text";

        static string DefaultDataDir
        {
            get { return Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "..", "..", "data", "client")); }
        }

        public static Options Parse(string[] args, Func<string, string> env)
        {
            var o = new Options();
            ApplyEnv(o, env);
            for (int i = 0; i < args.Length; i++)
            {
                string arg = args[i];
                switch (arg.ToLowerInvariant())
                {
                    case "--self-test": o.SelfTest = true; break;
                    case "--help": case "-h": case "/?": o.Help = true; break;
                    case "--server": o.Server = ParseUrl(Value(args, ref i)); break;
                    case "--data": o.DataDir = Path.GetFullPath(Value(args, ref i)); break;
                    case "--release": o.Release = ParseRelease(Value(args, ref i)); break;
                    case "--release-seed": o.ReleaseSeed = ParseInt(arg, Value(args, ref i), 0, int.MaxValue); break;
                    case "--drift": o.DriftSeconds = ParseDrift("--drift", Value(args, ref i)); break;
                    case "--poll-ms": o.PollMs = ParseInt(arg, Value(args, ref i), 50, 5000); break;
                    case "--locator-map": o.LocatorMapRelease = ParseRelease(Value(args, ref i)); break;
                    case "--out": o.OutFile = Path.GetFullPath(Value(args, ref i)); break;
                    default: throw new OptionsException("Unknown option: " + arg);
                }
            }
            return o;
        }

        static void ApplyEnv(Options o, Func<string, string> env)
        {
            string v;
            if (Has(env, "PHARMACYASSIST_SERVER", out v)) o.Server = ParseUrl(v);
            if (Has(env, "PHARMACYASSIST_DATA", out v)) o.DataDir = Path.GetFullPath(v);
            if (Has(env, "PHARMACYASSIST_RELEASE", out v)) o.Release = ParseRelease(v);
            if (Has(env, "PHARMACYASSIST_RELEASE_SEED", out v)) o.ReleaseSeed = ParseInt("PHARMACYASSIST_RELEASE_SEED", v, 0, int.MaxValue);
            if (Has(env, "PHARMACYASSIST_DRIFT_SECONDS", out v)) o.DriftSeconds = ParseDrift("PHARMACYASSIST_DRIFT_SECONDS", v);
            if (Has(env, "PHARMACYASSIST_POLL_MS", out v)) o.PollMs = ParseInt("PHARMACYASSIST_POLL_MS", v, 50, 5000);
        }

        static bool Has(Func<string, string> env, string name, out string value)
        {
            value = env(name);
            return !string.IsNullOrEmpty(value);
        }

        static string Value(string[] args, ref int i)
        {
            if (i + 1 >= args.Length) throw new OptionsException(args[i] + " needs a value.");
            return args[++i];
        }

        static string ParseUrl(string text)
        {
            Uri uri;
            if (!Uri.TryCreate(text.Trim(), UriKind.Absolute, out uri) || (uri.Scheme != "http" && uri.Scheme != "https"))
                throw new OptionsException("The server must be an http(s) URL like http://127.0.0.1:8600, not \"" + text + "\".");
            return text.Trim().TrimEnd('/');
        }

        static string ParseRelease(string text)
        {
            string r = text.Trim().ToLowerInvariant();
            if (r != "v1" && r != "v2" && r != "v3" && r != "v4") throw new OptionsException("Release must be v1, v2, v3 or v4, not \"" + text + "\".");
            return r;
        }

        static int ParseDrift(string what, string text)
        {
            int s = ParseInt(what, text, 0, 300);
            if (s == 1) throw new OptionsException(what + " must be 0 (off) or 2-300 seconds.");
            return s;
        }

        static int ParseInt(string what, string text, int min, int max)
        {
            int n;
            if (!int.TryParse(text, NumberStyles.Integer, CultureInfo.InvariantCulture, out n) || n < min || n > max)
                throw new OptionsException(what + " must be a whole number from " + min + " to " + max + ", not \"" + text + "\".");
            return n;
        }
    }

    static class Program
    {
        [STAThread]
        static int Main(string[] args)
        {
#if CONSOLE
            bool console = true;
#else
            bool console = false;
#endif
            Options options;
            try
            {
                options = Options.Parse(args, Environment.GetEnvironmentVariable);
            }
            catch (OptionsException ex)
            {
                return Fail(console, ex.Message + "\n\n" + Options.Usage, 2);
            }
            if (options.Help) return Say(console, Options.Usage, 0, null);

            try
            {
                if (options.SelfTest)
                {
                    var report = new StringWriter();
                    int failures = SelfTest.Run(report);
                    return Say(console, report.ToString(), failures == 0 ? 0 : 1, options.OutFile);
                }
                var rules = ReleaseRules.Load(ReleaseRules.DefaultPath);
                if (options.LocatorMapRelease != null)
                {
                    var mapUi = new ReleaseUi(rules, options.LocatorMapRelease, options.ReleaseSeed);
                    return Say(console, Json.Write(LocatorMap.Build(mapUi, options)), 0, options.OutFile);
                }

                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Directory.CreateDirectory(options.DataDir);
                var ui = new ReleaseUi(rules, options.Release, options.ReleaseSeed);
                LocatorMap.WriteLive(ui, options, options.DataDir);
                Application.Run(new MainForm(ui, options, new Api(options.Server)));
                return 0;
            }
            catch (Exception ex)
            {
                return Fail(console, ex.GetType().Name + ": " + ex.Message, 1);
            }
        }

        static int Say(bool console, string text, int code, string outFile)
        {
            if (outFile != null)
            {
                File.WriteAllText(outFile, text, new UTF8Encoding(false));
                if (console) Console.WriteLine("Wrote " + outFile);
            }
            else if (console) Console.Write(text.EndsWith("\n") ? text : text + "\n");
            else MessageBox.Show(text, "PharmacyAssist", MessageBoxButtons.OK, code == 0 ? MessageBoxIcon.Information : MessageBoxIcon.Warning);
            return code;
        }

        static int Fail(bool console, string text, int code)
        {
            if (console) Console.Error.WriteLine(text);
            else MessageBox.Show(text, "PharmacyAssist", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return code;
        }
    }
}
