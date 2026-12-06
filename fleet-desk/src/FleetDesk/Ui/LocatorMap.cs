// Harbor Mutual Fleet Desk - the locator map: ground truth for scoring heals. It builds each window (not shown) for
// the release in force and reads every named element's AutomationId, control type and Name from its own automation
// peer, keyed by the authored x:Name. A framework under test must not use it to heal.
using System.IO;
using System.Text.Json;
using HarborMutual.FleetDesk.Core;

namespace HarborMutual.FleetDesk.Ui;

public static class LocatorMap
{
    public static readonly JsonSerializerOptions Json = new() { WriteIndented = true };

    public static Dictionary<string, object?> Build()
    {
        var release = ReleaseUi.Current;
        string scratch = Path.Combine(Path.GetTempPath(), "fleetdesk-locator-map");
        var session = new Session(new Options { Data = scratch }, Store.Open(scratch, "2026-11-03", reset: true));
        var fleet = session.Store.Data.Fleets[0];
        var windows = new Dictionary<string, object?>();
        foreach (var ui in new[]
                 {
                     new SignInWindow(session).Ui, new MainWindow(session).Ui,
                     new VehicleWindow(session, fleet, null).Ui,
                 })
        {
            ReleaseUi.Open.Remove(ui);
            windows[ui.WindowKey] = ui.Map();
        }
        return new Dictionary<string, object?>
        {
            ["release"] = release.Name, ["scheme"] = release.Scheme, ["seed"] = release.Seed,
            ["generation"] = release.Generation, ["description"] = release.Description, ["windows"] = windows,
            ["notes"] = new Dictionary<string, string>
            {
                ["vehicle_title"] = "The vehicle dialog's title is 'Add vehicle - <fleet>' or 'Edit vehicle <unit> - <fleet>' in the release's words.",
                ["rows"] = "Grid rows, tree items and driver items have no AutomationIds: find them by their text.",
                ["hyperlinks"] = "In v4 a hyperlink's AutomationId is on the Hyperlink inside a TextBlock; the button it replaces is hidden.",
            },
        };
    }
}
