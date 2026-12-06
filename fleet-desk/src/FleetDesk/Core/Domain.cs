// Harbor Mutual Fleet Desk - business rules: fleets, vehicles, drivers, validation and rating. No WPF here: the
// console build (fleetdesk-cli.exe) and the self-test use it as it is.
using System.Globalization;
using System.Text.RegularExpressions;

namespace HarborMutual.FleetDesk.Core;

public enum VehicleClass { Light, Medium, Heavy, Trailer }

public sealed class Driver
{
    public string Id { get; set; } = "";
    public string Name { get; set; } = "";
    public string License { get; set; } = "";
    public int YearsLicensed { get; set; }
    public int Violations { get; set; }
    public override string ToString() => GetType().FullName!;     // as WPF shows an item without a name
}

public sealed class Vehicle
{
    public string Unit { get; set; } = "";
    public string Vin { get; set; } = "";
    public int Year { get; set; }
    public string Make { get; set; } = "";
    public string Model { get; set; } = "";
    public VehicleClass Class { get; set; }
    public int Value { get; set; }
    public string GaragingZip { get; set; } = "";
    public string? DriverId { get; set; }
    public bool Hazmat { get; set; }
    public decimal Premium { get; set; }
    public Vehicle Copy() => (Vehicle)MemberwiseClone();
}

public sealed class Fleet
{
    public string Id { get; set; } = "";
    public string Name { get; set; } = "";
    public string Policy { get; set; } = "";
    public List<Vehicle> Vehicles { get; set; } = new();
    public List<Driver> Drivers { get; set; } = new();
}

public sealed record PremiumSummary(int Vehicles, decimal Subtotal, decimal DiscountRate, decimal Discount, decimal Total);

public static class Rules
{
    public static readonly IReadOnlyDictionary<VehicleClass, decimal> Base = new Dictionary<VehicleClass, decimal>
    {
        [VehicleClass.Light] = 900m, [VehicleClass.Medium] = 1400m, [VehicleClass.Heavy] = 2600m, [VehicleClass.Trailer] = 450m,
    };
    public const decimal HazmatSurcharge = 0.35m;
    public const decimal PhysicalDamageRate = 0.015m;
    public const int MinYear = 1990;
    public const int MinValue = 1_000, MaxValue = 500_000;
    static readonly Regex VinPattern = new("^[A-HJ-NPR-Z0-9]{17}$", RegexOptions.CultureInvariant);
    static readonly Regex VinAnyLetter = new("^[A-Z0-9]{17}$", RegexOptions.CultureInvariant);

    public static decimal Round(decimal x) => Math.Round(x, 2, MidpointRounding.AwayFromZero);
    public static string Money(decimal x) => x.ToString("#,##0.00", CultureInfo.InvariantCulture);

    public static decimal AgeFactor(int year, int thisYear)
    {
        int age = thisYear - year;
        return age <= 3 ? 1.10m : age <= 10 ? 1.00m : 0.85m;
    }

    public static decimal VehiclePremium(Vehicle v, int thisYear)
    {
        decimal b = Base[v.Class];
        decimal rated = Round(b * AgeFactor(v.Year, thisYear));
        if (v.Hazmat && v.Class == VehicleClass.Heavy) rated = Round(rated + Round(b * HazmatSurcharge));
        return Round(rated + Round(v.Value * PhysicalDamageRate));
    }

    public static decimal DiscountRate(int vehicles)
    {
        int tier = Defects.Has("discount_tier_off_by_one") ? 11 : 10;
        return vehicles >= 100 ? 0.15m : vehicles >= 50 ? 0.10m : vehicles >= tier ? 0.05m : 0m;
    }

    public static PremiumSummary Summary(IEnumerable<Vehicle> vehicles, int thisYear)
    {
        var list = vehicles.ToList();
        decimal subtotal = Round(list.Sum(v => VehiclePremium(v, thisYear)));
        decimal rate = DiscountRate(list.Count);
        decimal discount = Round(subtotal * rate);
        return new PremiumSummary(list.Count, subtotal, rate, discount, Round(subtotal - discount));
    }

    /// <summary>The first problem with a vehicle as typed, as the dialog shows it, or null.</summary>
    public static (string Field, string Message)? Validate(VehicleInput v, Fleet fleet, string? editingUnit, int thisYear)
    {
        string unit = v.Unit.Trim();
        if (unit.Length == 0) return ("Unit", "Enter the unit number.");
        if (unit.Length > 10) return ("Unit", "The unit number is longer than 10 characters.");
        if (fleet.Vehicles.Any(x => x.Unit.Equals(unit, StringComparison.OrdinalIgnoreCase) && x.Unit != editingUnit))
            return ("Unit", $"Unit {unit} is already on this fleet.");
        string vin = v.Vin.Trim().ToUpperInvariant();
        bool vinOk = Defects.Has("vin_allows_q") ? VinAnyLetter.IsMatch(vin) : VinPattern.IsMatch(vin);
        if (!vinOk) return ("Vin", "The VIN must be 17 letters and digits, without I, O or Q.");
        if (fleet.Vehicles.Any(x => x.Vin == vin && x.Unit != editingUnit)) return ("Vin", "That VIN is already on this fleet.");
        if (!int.TryParse(v.Year.Trim(), NumberStyles.None, CultureInfo.InvariantCulture, out int year) || year < MinYear || year > thisYear + 1)
            return ("Year", $"The year must be from {MinYear} to {thisYear + 1}.");
        if (v.Make.Trim().Length == 0) return ("Make", "Enter the make.");
        if (v.Model.Trim().Length == 0) return ("Model", "Enter the model.");
        if (v.Class is null) return ("Class", "Choose a vehicle class.");
        string value = v.Value.Trim().Replace(",", "");
        if (!int.TryParse(value, NumberStyles.None, CultureInfo.InvariantCulture, out int amount) || amount < MinValue || amount > MaxValue)
            return ("Value", "The value must be a whole amount from 1,000 to 500,000.");
        if (!Regex.IsMatch(v.Zip.Trim(), "^[0-9]{5}$")) return ("Zip", "The garaging ZIP code must be 5 digits.");
        if (v.Hazmat && v.Class != VehicleClass.Heavy) return ("Hazmat", "Hazardous materials are for heavy vehicles only.");
        return null;
    }

    public static Vehicle ToVehicle(VehicleInput v) => new()
    {
        Unit = v.Unit.Trim(), Vin = v.Vin.Trim().ToUpperInvariant(), Year = int.Parse(v.Year.Trim(), CultureInfo.InvariantCulture),
        Make = v.Make.Trim(), Model = v.Model.Trim(), Class = v.Class!.Value,
        Value = int.Parse(v.Value.Trim().Replace(",", ""), CultureInfo.InvariantCulture), GaragingZip = v.Zip.Trim(),
        DriverId = string.IsNullOrEmpty(v.DriverId) ? null : v.DriverId, Hazmat = v.Hazmat,
    };
}

/// <summary>A vehicle as typed in the dialog.</summary>
public sealed class VehicleInput
{
    public string Unit { get; set; } = "";
    public string Vin { get; set; } = "";
    public string Year { get; set; } = "";
    public string Make { get; set; } = "";
    public string Model { get; set; } = "";
    public string Value { get; set; } = "";
    public string Zip { get; set; } = "";
    public VehicleClass? Class { get; set; }
    public string? DriverId { get; set; }
    public bool Hazmat { get; set; }

    public static VehicleInput From(Vehicle v) => new()
    {
        Unit = v.Unit, Vin = v.Vin, Year = v.Year.ToString(CultureInfo.InvariantCulture), Make = v.Make, Model = v.Model,
        Class = v.Class, Value = v.Value.ToString(CultureInfo.InvariantCulture), Zip = v.GaragingZip, DriverId = v.DriverId,
        Hazmat = v.Hazmat,
    };
}
