// Harbor Mutual Fleet Desk - start-up: options, release, record, sign-in, then the main window.
using System.IO;
using System.Text.Json;
using System.Windows;
using HarborMutual.FleetDesk.Core;
using HarborMutual.FleetDesk.Ui;

namespace HarborMutual.FleetDesk;

public partial class App : Application
{
    public static string ExeDir => AppContext.BaseDirectory;

    /// <summary>The app folder: fleet-desk\ (the exe is in fleet-desk\bin\).</summary>
    public static string AppDir => Path.GetFullPath(Path.Combine(ExeDir, ".."));

    static Options? options;

    protected override void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        try
        {
            options = Options.Parse(e.Args, Environment.GetEnvironmentVariable, AppDir);
        }
        catch (OptionsException ex)
        {
            MessageBox.Show(ex.Message, "Harbor Mutual Fleet Desk", MessageBoxButton.OK, MessageBoxImage.Error);
            Shutdown(2);
            return;
        }
        if (options.Help)
        {
            MessageBox.Show(Options.HelpText, "Harbor Mutual Fleet Desk", MessageBoxButton.OK, MessageBoxImage.Information);
            Shutdown(0);
            return;
        }
        Defects.Set(options.Defects);
        int seed = options.ReleaseSeed ?? Random.Shared.Next(0, int.MaxValue);
        ReleaseUi.Current = new Release(Release.LoadRules(Path.Combine(ExeDir, "releases.json")), options.Release, seed);
        var store = Store.Open(options.Data, options.Today, options.Reset);
        store.Log("system", "launch", $"release {options.Release}, seed {seed}, drift {options.Drift} s");
        var session = new Session(options, store);
        WriteLocatorMap();

        var main = new MainWindow(session);
        var signIn = new SignInWindow(session);
        if (signIn.ShowDialog() != true) { Shutdown(0); return; }
        MainWindow = main;
        main.Show();
        main.SignedIn();
    }

    /// <summary>This launch's locator map, rewritten after every drift: data\locator-map.json.</summary>
    public static void WriteLocatorMap()
    {
        if (options is null) return;
        string file = Path.Combine(options.Data, "locator-map.json");
        File.WriteAllText(file + ".tmp", JsonSerializer.Serialize(LocatorMap.Build(), LocatorMap.Json) + "\n");
        File.Move(file + ".tmp", file, overwrite: true);
    }
}
