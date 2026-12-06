// Harbor Mutual Fleet Desk - fleetdesk-cli.exe --self-test: rating, validation, the record, options, every UI
// release rule (checked against the real windows, built but not shown) and the defects in the rules.
using System.IO;
using System.Windows;
using System.Windows.Controls;
using HarborMutual.FleetDesk.Core;

namespace HarborMutual.FleetDesk.Ui;

public static class SelfTest
{
    sealed class Fail(string message) : Exception(message);

    static void Ok(bool condition, string what) { if (!condition) throw new Fail(what); }
    static void Eq<T>(T actual, T expected, string what)
    {
        if (!Equals(actual, expected)) throw new Fail($"{what}: expected {expected}, got {actual}");
    }

    static string Temp() => Directory.CreateTempSubdirectory("fleetdesk-selftest-").FullName;

    static VehicleInput Good() => new()
    {
        Unit = "100-900", Vin = "1FTBW3XM5HKA12345", Year = "2024", Make = "Ford", Model = "Transit",
        Class = VehicleClass.Light, Value = "42000", Zip = "60601",
    };

    static void WithDefects(string[] names, Action body)
    {
        Defects.Set(names);
        try { body(); } finally { Defects.Set(Array.Empty<string>()); }
    }

    public static int Run(string exeDir, TextWriter output)
    {
        var rules = Release.LoadRules(Path.Combine(exeDir, "releases.json"));
        var store = Store.Open(Temp(), "2026-11-03", reset: true);
        Fleet F(string id) => store.Fleet(id);
        var checks = new (string Name, Action Body)[]
        {
            ("vehicle premium: base, age, hazmat, physical damage", () =>
            {
                var v = new Vehicle { Class = VehicleClass.Heavy, Year = 2024, Value = 120000, Hazmat = true };
                Eq(Rules.VehiclePremium(v, 2026), 2860m + 910m + 1800m, "heavy, new, hazmat");
                v = new Vehicle { Class = VehicleClass.Light, Year = 2015, Value = 20000 };
                Eq(Rules.VehiclePremium(v, 2026), 765m + 300m, "light, 11 years");
                v = new Vehicle { Class = VehicleClass.Medium, Year = 2020, Value = 50000, Hazmat = true };
                Eq(Rules.VehiclePremium(v, 2026), 1400m + 750m, "hazmat only counts on heavy vehicles");
            }),
            ("fleet discount tiers: 10, 50, 100 vehicles", () =>
            {
                Eq(Rules.DiscountRate(9), 0m, "9"); Eq(Rules.DiscountRate(10), 0.05m, "10");
                Eq(Rules.DiscountRate(49), 0.05m, "49"); Eq(Rules.DiscountRate(50), 0.10m, "50");
                Eq(Rules.DiscountRate(100), 0.15m, "100");
                var s = Rules.Summary(F("F-300").Vehicles, 2026);
                Eq(s.Total, Rules.Round(s.Subtotal - Rules.Round(s.Subtotal * 0.15m)), "F-300 total");
            }),
            ("seed: fleet sizes and unique units and VINs", () =>
            {
                Eq(F("F-100").Vehicles.Count, 40, "F-100"); Eq(F("F-200").Vehicles.Count, 9, "F-200");
                Eq(F("F-300").Vehicles.Count, 260, "F-300");
                foreach (var f in store.Data.Fleets)
                {
                    Eq(f.Vehicles.Select(v => v.Vin).Distinct().Count(), f.Vehicles.Count, f.Id + " VINs");
                    Ok(f.Vehicles.All(v => Rules.Validate(VehicleInput.From(v), new Fleet(), null, 2026) is null), f.Id + " seed vehicles are valid");
                }
            }),
            ("validation and its boundaries", () =>
            {
                var f = F("F-100");
                Ok(Rules.Validate(Good(), f, null, 2026) is null, "good");
                VehicleInput With(Action<VehicleInput> change) { var x = Good(); change(x); return x; }
                Eq(Rules.Validate(With(x => x.Vin = "1FTBW3XM5HKA1234Q"), f, null, 2026)?.Field, "Vin", "Q in a VIN");
                Eq(Rules.Validate(With(x => x.Vin = "1FTBW3XM5HKA1234"), f, null, 2026)?.Field, "Vin", "16 characters");
                Eq(Rules.Validate(With(x => x.Year = "2028"), f, null, 2026)?.Field, "Year", "2028");
                Ok(Rules.Validate(With(x => x.Year = "2027"), f, null, 2026) is null, "2027 (next year's model)");
                Eq(Rules.Validate(With(x => x.Value = "999"), f, null, 2026)?.Field, "Value", "999");
                Ok(Rules.Validate(With(x => x.Value = "500,000"), f, null, 2026) is null, "500,000");
                Eq(Rules.Validate(With(x => x.Unit = "100-001"), f, null, 2026)?.Message, "Unit 100-001 is already on this fleet.", "duplicate unit");
                Eq(Rules.Validate(With(x => x.Hazmat = true), f, null, 2026)?.Field, "Hazmat", "hazmat on a light vehicle");
                Eq(Rules.Validate(With(x => x.Zip = "6060"), f, null, 2026)?.Field, "Zip", "4-digit ZIP");
            }),
            ("the record: add, edit, remove, rate, reload", () =>
            {
                string dir = Temp();
                var s = Store.Open(dir, "2026-11-03", reset: true);
                var v = s.SaveVehicle("t", "F-200", Good(), null);
                Eq(v.Premium, 990m + 630m, "premium");
                var edit = VehicleInput.From(v); edit.Model = "Transit 350";
                s.SaveVehicle("t", "F-200", edit, v.Unit);
                var r = s.Rate("t", "F-200");
                Eq((r.Id, r.Vehicles, r.DiscountRate), ("R-200-001", 10, 0.05m), "rating");
                s.RemoveVehicle("t", "F-200", "100-900");
                var again = Store.Open(dir, "2026-11-03", reset: false);
                Eq(again.Fleet("F-200").Vehicles.Count, 9, "reloaded");
                Eq(again.Data.Activity[^1].Kind, "vehicle_removed", "activity");
                Eq(again.Data.Ratings.Single().Total, r.Total, "rating kept");
            }),
            ("CSV quotes commas and quotes", () =>
            {
                var f = new Fleet { Drivers = { new Driver { Id = "d", Name = "Okafor, Ama" } } };
                string csv = Store.ToCsv(f, new[] { new Vehicle { Unit = "1", Make = "A \"B\"", DriverId = "d" } });
                Ok(csv.Contains("\"A \"\"B\"\"\"") && csv.Contains("\"Okafor, Ama\""), csv);
            }),
            ("options: values, variables and refusals", () =>
            {
                var o = Options.Parse(new[] { "--release", "v3", "--release-seed=7", "--reset" }, v => v == "FLEETDESK_DRIFT_SECONDS" ? "5" : null, exeDir);
                Ok(o.Release == "v3" && o.ReleaseSeed == 7 && o.Reset && o.Drift == 5, "parsed");
                foreach (var bad in new[] { new[] { "--release", "v9" }, new[] { "--drift", "1" }, new[] { "--defects", "nope" },
                                            new[] { "--bogus" }, new[] { "--data" }, new[] { "--today", "2026-02-30" } })
                {
                    try { Options.Parse(bad, _ => null, exeDir); throw new Fail("not refused: " + bad[0]); }
                    catch (OptionsException) { }
                }
            }),
            ("every release rule names something in the windows", () =>
            {
                ReleaseUi.Current = new Release(rules, "v1", 1);
                var scratch = new Session(new Options(), store);
                var uis = new[] { new SignInWindow(scratch).Ui, new MainWindow(scratch).Ui, new VehicleWindow(scratch, F("F-100"), null).Ui };
                var names = uis.SelectMany(u => u.Elements.Keys).ToHashSet();
                var words = new HashSet<string> { "Harbor Mutual Fleet Desk 1.0", "Sign in - Harbor Mutual Fleet Desk", "{action} - {fleet}", "Add vehicle", "Edit vehicle" };
                var labels = new HashSet<string>();
                foreach (var el in uis.SelectMany(u => u.Elements.Values))
                {
                    if (el is Label { Content: string l }) labels.Add(l);
                    else if (el is HeaderedItemsControl { Header: string h }) words.Add(h);
                    else if (el is HeaderedContentControl { Header: string h2 }) words.Add(h2);
                    else if (el is ContentControl { Content: string c }) words.Add(c);
                }
                foreach (var r in Options.Releases)
                {
                    foreach (var kind in new[] { "text", "labels", "hyperlinks" })
                        if (rules.TryGetProperty(kind, out var sec) && sec.TryGetProperty(r, out var map))
                            foreach (var kv in map.EnumerateObject())
                                Ok(kind == "text" ? words.Contains(kv.Name) : kind == "labels" ? labels.Contains(kv.Name) : names.Contains(kv.Name),
                                   $"{r} {kind} rule names nothing: {kv.Name}");
                    foreach (var (a, b) in new Release(rules, r, 1).Swaps) Ok(names.Contains(a) && names.Contains(b), $"{r} swap {a}/{b}");
                }
                foreach (var u in uis) ReleaseUi.Open.Remove(u);
            }),
            ("locator maps for every release", () =>
            {
                foreach (var r in Options.Releases)
                {
                    ReleaseUi.Current = new Release(rules, r, 1);
                    var map = LocatorMap.Build();
                    var main = (Dictionary<string, object?>)((Dictionary<string, object?>)map["windows"]!)["main"]!;
                    Ok(((Dictionary<string, object?>)main["controls"]!).Count > 25, r + " main window");
                }
                ReleaseUi.Current = new Release(rules, "v4", 1);
                var v4 = (Dictionary<string, object?>)((Dictionary<string, object?>)LocatorMap.Build()["windows"]!)["vehicle"]!;
                var zip = (Dictionary<string, object?>)((Dictionary<string, object?>)v4["controls"]!)["txtZip"]!;
                Eq(zip["name"] as string, "Garage postcode:", "v4 label is the Name");
                Eq(zip["swapped_with"] as string, "txtValue", "v4 swap");
                ReleaseUi.Current = new Release(rules, "v1", 1);
                var v1 = (Dictionary<string, object?>)((Dictionary<string, object?>)LocatorMap.Build()["windows"]!)["vehicle"]!;
                var vin = (Dictionary<string, object?>)((Dictionary<string, object?>)v1["controls"]!)["txtVin"]!;
                Eq((vin["automation_id"] as string, vin["name"] as string, vin["control_type"] as string), ("txtVin", "VIN:", "Edit"), "v1 VIN box");
                var tab = (Dictionary<string, object?>)((Dictionary<string, object?>)((Dictionary<string, object?>)((Dictionary<string, object?>)LocatorMap.Build()["windows"]!)["main"]!)["controls"]!)["tabVehicles"]!;
                Eq((tab["control_type"] as string, tab["name"] as string), ("TabItem", "Vehicles"), "v1 tab");
                Ok(new Release(rules, "v3", 7).Id("txtVin") == new Release(rules, "v3", 7).Id("txtVin")
                   && new Release(rules, "v3", 7).Id("txtVin") != new Release(rules, "v3", 8).Id("txtVin"), "v3 ids per seed");
                Eq(new Release(rules, "v2", 1).Id("txtVin"), "fdTxtVin", "v2 id");
            }),
            ("defects in the rules change what they say they change", () =>
            {
                WithDefects(new[] { "discount_tier_off_by_one" }, () => Eq(Rules.DiscountRate(10), 0m, "10 vehicles"));
                WithDefects(new[] { "vin_allows_q" }, () => { var x = Good(); x.Vin = "1FTBW3XM5HKA1234Q"; Ok(Rules.Validate(x, F("F-100"), null, 2026) is null, "Q"); });
                WithDefects(new[] { "hazmat_not_saved", "phantom_remove" }, () =>
                {
                    string dir = Temp();
                    var s = Store.Open(dir, "2026-11-03", reset: true);
                    var x = Good(); x.Class = VehicleClass.Heavy; x.Hazmat = true;
                    Eq(s.SaveVehicle("t", "F-200", x, null).Hazmat, false, "hazmat");
                    s.RemoveVehicle("t", "F-200", "100-900");
                    Eq(Store.Open(dir, "2026-11-03", reset: false).Fleet("F-200").Vehicles.Count, 10, "not removed");
                });
            }),
        };
        int failed = 0;
        foreach (var (name, body) in checks)
        {
            try { body(); output.WriteLine($"PASS  {name}"); }
            catch (Exception ex) { failed++; output.WriteLine($"FAIL  {name}: {ex.Message}"); }
        }
        output.WriteLine(failed > 0 ? $"{failed} of {checks.Length} checks failed" : $"all {checks.Length} checks passed");
        return failed > 0 ? 1 : 0;
    }
}
