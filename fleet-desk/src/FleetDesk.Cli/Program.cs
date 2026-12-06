// Harbor Mutual Fleet Desk - the console build: fleetdesk-cli.exe --self-test | --locator-map R [--out F] | --help.
// It builds the app's windows (without showing them) to check release rules and read the locator map.
using System.IO;
using System.Text.Json;
using HarborMutual.FleetDesk.Core;
using HarborMutual.FleetDesk.Ui;

namespace HarborMutual.FleetDesk.Cli;

static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        Options o;
        try
        {
            o = Options.Parse(args, Environment.GetEnvironmentVariable, Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "..")));
        }
        catch (OptionsException e)
        {
            Console.Error.WriteLine(e.Message);
            return 2;
        }
        if (o.Help) { Console.WriteLine(Options.HelpText); return 0; }
        if (o.SelfTest) return SelfTest.Run(AppContext.BaseDirectory, Console.Out);
        if (o.LocatorMap is not null)
        {
            Defects.Set(Array.Empty<string>());
            var rules = Release.LoadRules(Path.Combine(AppContext.BaseDirectory, "releases.json"));
            ReleaseUi.Current = new Release(rules, o.LocatorMap, o.ReleaseSeed ?? Random.Shared.Next(0, int.MaxValue));
            string text = JsonSerializer.Serialize(LocatorMap.Build(), LocatorMap.Json) + "\n";
            if (o.Out is null) Console.Write(text); else File.WriteAllText(o.Out, text);
            return 0;
        }
        Console.WriteLine("Nothing to do here: launch FleetDesk.exe (see --help).");
        return 2;
    }
}
