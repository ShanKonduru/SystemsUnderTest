// Harbor Mutual Fleet Desk - how each UI release names things (rules in releases.json). The windows apply it
// (Ui/ReleaseUi.cs) and the locator map reads it back from the same windows, so the map is what a driver sees.
//
// v1 keeps the authored x:Name as the AutomationId; v2 renames it (txtVin -> fdTxtVin); v3, v4 and every drift give
// random ones, a hash of the launch seed, the drift generation and the authored name.
using System.IO;
using System.Text.Json;

namespace HarborMutual.FleetDesk.Core;

public sealed class Release
{
    readonly JsonElement rules;
    public string Name { get; }
    public int Seed { get; }
    public int Generation { get; }

    public Release(JsonElement rules, string name, int seed, int generation = 0)
    {
        this.rules = rules;
        Name = name;
        Seed = seed;
        Generation = generation;
    }

    public static JsonElement LoadRules(string file) => JsonDocument.Parse(File.ReadAllText(file)).RootElement.Clone();

    public Release Drifted() => new(rules, Name, Seed, Generation + 1);
    public JsonElement Rules => rules;

    public string Scheme => Generation > 0 ? "random" : Section("schemes") is { } s && s.TryGetProperty(Name, out var v) ? v.GetString()! : "authored";

    public string Id(string key) => Scheme switch
    {
        "authored" => key,
        "renamed" => "fd" + char.ToUpperInvariant(key[0]) + key[1..],
        _ => "_" + Token(key),
    };

    public string Text(string authored) => Lookup("text", authored) ?? authored;
    public string Label(string authored) => Lookup("labels", authored) ?? authored;

    public IReadOnlyList<(string A, string B)> Swaps =>
        Rule("swaps") is { ValueKind: JsonValueKind.Array } a
            ? a.EnumerateArray().Select(p => (p[0].GetString()!, p[1].GetString()!)).ToList()
            : new List<(string, string)>();

    public string? SwappedWith(string key) =>
        Swaps.Where(p => p.A == key || p.B == key).Select(p => p.A == key ? p.B : p.A).FirstOrDefault();

    public bool Hyperlink(string key) => Lookup("hyperlinks", key) == "link";

    public string? Description => Section("descriptions") is { } d && d.TryGetProperty(Name, out var v) ? v.GetString() : null;

    JsonElement? Section(string kind) => rules.TryGetProperty(kind, out var s) ? s : null;

    JsonElement? Rule(string kind) => Section(kind) is { } s && s.TryGetProperty(Name, out var r) ? r : null;

    string? Lookup(string kind, string key) =>
        Rule(kind) is { ValueKind: JsonValueKind.Object } r && r.TryGetProperty(key, out var v) ? v.GetString() : null;

    string Token(string key)
    {
        static uint Fnv(string s)
        {
            uint h = 0x811c9dc5;
            foreach (char c in s) { h ^= c; h *= 0x01000193; }
            return h;
        }
        ulong n = ((ulong)Fnv($"{Seed}:{Generation}:{key}") << 32) | Fnv($"{key}#{Generation}#{Seed}");
        const string digits = "abcdefghijklmnopqrstuvwxyz0123456789";
        var chars = new char[7];
        for (int i = 0; i < 7; i++) { chars[i] = digits[(int)(n % 36)]; n /= 36; }
        return new string(chars);
    }
}
