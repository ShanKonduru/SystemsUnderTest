// Harbor Mutual Fleet Desk - the seed data, generated deterministically: fleets F-100 (40 vehicles), F-200
// (9 vehicles, one short of the 5% discount) and F-300 (260 vehicles, so the grid virtualizes). A contract: suites
// and documents use these units, VINs and drivers.
namespace HarborMutual.FleetDesk.Core;

public static class Seed
{
    const string VinChars = "ABCDEFGHJKLMNPRSTUVWXYZ0123456789";
    static readonly (VehicleClass Class, string Make, string Model)[] Models =
    {
        (VehicleClass.Light, "Ford", "Transit Connect"), (VehicleClass.Light, "Toyota", "Tacoma"),
        (VehicleClass.Medium, "Isuzu", "NPR-HD"), (VehicleClass.Medium, "Ford", "F-650"),
        (VehicleClass.Heavy, "Freightliner", "Cascadia"), (VehicleClass.Heavy, "Volvo", "VNL 860"),
        (VehicleClass.Trailer, "Great Dane", "Champion"), (VehicleClass.Light, "Ram", "ProMaster"),
    };
    static readonly string[] First = { "Ama", "Ben", "Chloe", "Dev", "Elena", "Femi", "Grace", "Hugo", "Iris", "Jon",
        "Kemi", "Liam", "Maya", "Nate", "Olu", "Priya", "Quinn", "Rosa", "Sam", "Tara" };
    static readonly string[] Last = { "Okafor", "Bello", "Novak", "Raman", "Ortega", "Kim", "Becker", "Whitfield",
        "Patel", "Chen" };

    public static List<Fleet> Fleets() => new()
    {
        Make("F-100", "Okafor Logistics", "HMF-7100", 40, 8, 101),
        Make("F-200", "Bello Courier", "HMF-7200", 9, 4, 202),
        Make("F-300", "Novak Construction", "HMF-7300", 260, 20, 303),
    };

    static Fleet Make(string id, string name, string policy, int vehicles, int drivers, int seed)
    {
        var rnd = new Random(seed);
        var fleet = new Fleet { Id = id, Name = name, Policy = policy };
        for (int d = 0; d < drivers; d++)
        {
            fleet.Drivers.Add(new Driver
            {
                Id = $"{id}-D{d + 1:00}",
                Name = $"{First[(d + seed) % First.Length]} {Last[(d * 3 + seed) % Last.Length]}",
                License = $"{(char)('A' + d % 26)}{rnd.Next(1000000, 9999999)}",
                YearsLicensed = 2 + rnd.Next(0, 25),
                Violations = rnd.Next(0, 10) < 7 ? 0 : rnd.Next(1, 3),
            });
        }
        for (int v = 0; v < vehicles; v++)
        {
            var m = Models[(v + seed) % Models.Length];
            var vin = new char[17];
            for (int k = 0; k < 17; k++) vin[k] = VinChars[rnd.Next(VinChars.Length)];
            fleet.Vehicles.Add(new Vehicle
            {
                Unit = $"{id[2..]}-{v + 1:000}",
                Vin = new string(vin),
                Year = 2012 + rnd.Next(0, 15),
                Make = m.Make, Model = m.Model, Class = m.Class,
                Value = (m.Class switch { VehicleClass.Heavy => 90, VehicleClass.Medium => 45, VehicleClass.Trailer => 25, _ => 28 }
                         + rnd.Next(0, 40)) * 1000,
                GaragingZip = (10000 + rnd.Next(0, 89999)).ToString("00000"),
                DriverId = m.Class == VehicleClass.Trailer ? null : fleet.Drivers[v % drivers].Id,
                Hazmat = m.Class == VehicleClass.Heavy && v % 5 == 0,
            });
        }
        return fleet;
    }
}
