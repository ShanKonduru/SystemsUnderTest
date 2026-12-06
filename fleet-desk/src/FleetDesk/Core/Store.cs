// Harbor Mutual Fleet Desk - the system of record: <data>\fleetdesk.json, written atomically after every change.
using System.IO;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace HarborMutual.FleetDesk.Core;

public sealed class Activity
{
    public int Seq { get; set; }
    public string At { get; set; } = "";
    public string User { get; set; } = "";
    public string Kind { get; set; } = "";
    public string? Subject { get; set; }
    public string Detail { get; set; } = "";
}

public sealed class Rating
{
    public string Id { get; set; } = "";
    public string Fleet { get; set; } = "";
    public string At { get; set; } = "";
    public string By { get; set; } = "";
    public int Vehicles { get; set; }
    public decimal Subtotal { get; set; }
    public decimal DiscountRate { get; set; }
    public decimal Total { get; set; }
}

public sealed class Record
{
    public int Version { get; set; } = 1;
    public string Today { get; set; } = "";
    public List<Fleet> Fleets { get; set; } = new();
    public List<Rating> Ratings { get; set; } = new();
    public List<Activity> Activity { get; set; } = new();
}

public sealed class StoreException(string message) : Exception(message);

public sealed class Store
{
    public const string FileName = "fleetdesk.json";
    static readonly JsonSerializerOptions Json = new()
    {
        WriteIndented = true, PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        Converters = { new JsonStringEnumConverter() },
    };

    public Record Data { get; private set; } = new();
    public string Dir { get; }
    public string Today { get; }
    public int ThisYear => int.Parse(Today[..4]);
    readonly Func<DateTime> clock;

    Store(string dir, string today, Func<DateTime>? clock)
    {
        Dir = dir;
        Today = today;
        this.clock = clock ?? (() => DateTime.Now);
    }

    /// <summary>Loads the record, or seeds it when there is none, it is unreadable, or reset is asked for.</summary>
    public static Store Open(string dir, string today, bool reset, Func<DateTime>? clock = null)
    {
        var s = new Store(dir, today, clock);
        Directory.CreateDirectory(dir);
        string file = Path.Combine(dir, FileName);
        Record? data = null;
        if (!reset && File.Exists(file))
        {
            try { data = JsonSerializer.Deserialize<Record>(File.ReadAllText(file), Json); } catch (JsonException) { data = null; }
        }
        if (data is { Fleets.Count: > 0 })
        {
            s.Data = data;
        }
        else
        {
            s.Data = new Record { Today = today, Fleets = Seed.Fleets() };
            foreach (var f in s.Data.Fleets) foreach (var v in f.Vehicles) v.Premium = Rules.VehiclePremium(v, s.ThisYear);
            s.Log("system", "reset", "Seed data: fleets F-100, F-200 and F-300");
        }
        return s;
    }

    public string Now() => Today + "T" + clock().ToString("HH:mm:ss");

    public Fleet Fleet(string id) => Data.Fleets.FirstOrDefault(f => f.Id == id) ?? throw new StoreException($"There is no fleet {id}.");

    public void Log(string user, string kind, string detail, string? subject = null)
    {
        int seq = Data.Activity.Count == 0 ? 1 : Data.Activity[^1].Seq + 1;
        Data.Activity.Add(new Activity { Seq = seq, At = Now(), User = user, Kind = kind, Subject = subject, Detail = detail });
        Save();
    }

    /// <summary>Adds a vehicle, or replaces the one with unit <paramref name="editingUnit"/>. Throws with the dialog's message.</summary>
    public Vehicle SaveVehicle(string user, string fleetId, VehicleInput input, string? editingUnit)
    {
        var fleet = Fleet(fleetId);
        var problem = Rules.Validate(input, fleet, editingUnit, ThisYear);
        if (problem is not null) throw new StoreException(problem.Value.Message);
        var v = Rules.ToVehicle(input);
        if (Defects.Has("hazmat_not_saved")) v.Hazmat = false;
        v.Premium = Rules.VehiclePremium(v, ThisYear);
        if (editingUnit is null)
        {
            fleet.Vehicles.Add(v);
            Log(user, "vehicle_added", $"{v.Unit} {v.Year} {v.Make} {v.Model}, premium {Rules.Money(v.Premium)}", fleetId);
        }
        else
        {
            int i = fleet.Vehicles.FindIndex(x => x.Unit == editingUnit);
            if (i < 0) throw new StoreException($"There is no unit {editingUnit} on {fleetId}.");
            fleet.Vehicles[i] = v;
            Log(user, "vehicle_updated", $"{editingUnit}: {v.Unit} {v.Year} {v.Make} {v.Model}, premium {Rules.Money(v.Premium)}", fleetId);
        }
        return v;
    }

    public void RemoveVehicle(string user, string fleetId, string unit)
    {
        var fleet = Fleet(fleetId);
        int i = fleet.Vehicles.FindIndex(x => x.Unit == unit);
        if (i < 0) throw new StoreException($"There is no unit {unit} on {fleetId}.");
        if (Defects.Has("phantom_remove")) return;
        fleet.Vehicles.RemoveAt(i);
        Log(user, "vehicle_removed", unit, fleetId);
    }

    public Rating Rate(string user, string fleetId)
    {
        var fleet = Fleet(fleetId);
        var s = Rules.Summary(fleet.Vehicles, ThisYear);
        var r = new Rating
        {
            Id = $"R-{fleetId[2..]}-{Data.Ratings.Count(x => x.Fleet == fleetId) + 1:000}", Fleet = fleetId, At = Now(),
            By = user, Vehicles = s.Vehicles, Subtotal = s.Subtotal, DiscountRate = s.DiscountRate, Total = s.Total,
        };
        Data.Ratings.Add(r);
        Log(user, "fleet_rated", $"{r.Id}: {s.Vehicles} vehicles, {Rules.Money(s.Total)}", fleetId);
        return r;
    }

    public static string ToCsv(Fleet fleet, IEnumerable<Vehicle> vehicles)
    {
        static string F(string s) => s.IndexOfAny(new[] { ',', '"', '\r', '\n' }) < 0 ? s : "\"" + s.Replace("\"", "\"\"") + "\"";
        var lines = new List<string> { "Unit,VIN,Year,Make,Model,Class,Value,Driver,Hazmat,Premium" };
        foreach (var v in vehicles)
        {
            string driver = fleet.Drivers.FirstOrDefault(d => d.Id == v.DriverId)?.Name ?? "";
            lines.Add(string.Join(",", F(v.Unit), F(v.Vin), v.Year, F(v.Make), F(v.Model), v.Class, v.Value, F(driver),
                v.Hazmat ? "Yes" : "No", v.Premium.ToString("0.00", System.Globalization.CultureInfo.InvariantCulture)));
        }
        return string.Join("\r\n", lines) + "\r\n";
    }

    public void Save()
    {
        string file = Path.Combine(Dir, FileName), tmp = file + ".tmp";
        File.WriteAllText(tmp, JsonSerializer.Serialize(Data, Json) + "\n");
        File.Move(tmp, file, overwrite: true);
    }
}
