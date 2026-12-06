// Harbor Mutual Fleet Desk - planted defects: a "buggy build" for test runs only (--defects a,b or
// FLEETDESK_DEFECTS). Off by default; an unknown name is refused. The app never reveals which are on: not on screen,
// not in the record, not in the locator map. Where each one lives:
//   discount_tier_off_by_one   Rules.DiscountRate           a fleet of exactly 10 vehicles gets no 5% discount
//   vin_allows_q               Rules.Validate               a VIN with I, O or Q is accepted
//   hazmat_not_saved           Store.SaveVehicle            the Hazmat box is shown checked, but the record keeps false
//   phantom_remove             Store.RemoveVehicle          the vehicle leaves the grid, but not the record
//   stale_total                MainWindow (premium tab)     the premium summary isn't refreshed after a change
//   export_realized_only       MainWindow (export)          export writes only the grid rows WPF has created
//   slow_rating                MainWindow (rate fleet)      rating takes 12 seconds, whatever --latency-ms says
//   driver_items_unnamed       MainWindow (drivers tab)     driver list items lose their names (UIA shows the class)
//   no_lockout                 SignInWindow                 sign-in never locks after 3 wrong passwords
namespace HarborMutual.FleetDesk.Core;

public static class Defects
{
    public static readonly string[] Known =
    {
        "discount_tier_off_by_one", "vin_allows_q", "hazmat_not_saved", "phantom_remove", "stale_total",
        "export_realized_only", "slow_rating", "driver_items_unnamed", "no_lockout",
    };

    static HashSet<string> active = new();

    public static IReadOnlyList<string> Parse(string? text)
    {
        var names = (text ?? "").Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        foreach (var n in names)
            if (!Known.Contains(n)) throw new OptionsException($"Unknown defect \"{n}\". Known: {string.Join(", ", Known)}.");
        return names;
    }

    public static void Set(IEnumerable<string> names) => active = new HashSet<string>(names);
    public static bool Has(string name) => active.Contains(name);
}

public sealed class OptionsException(string message) : Exception(message);
