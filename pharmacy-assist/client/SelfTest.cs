// Built-in checks: pharmacyassist-cli.exe --self-test (exit code 0 when all pass). CI runs them on Windows.
//
// The client holds no business rules (the server's tests cover those), so these cover what the client itself
// promises: launch options, JSON handling, the release rules and the locator map. The screens are driven for real
// by the UI suite in uitests\.

using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

namespace PharmacyAssist
{
    static class SelfTest
    {
        static TextWriter output;
        static int passed, failed;

        public static int Run(TextWriter writer)
        {
            output = writer;
            passed = failed = 0;
            Section("options", OptionChecks);
            Section("json", JsonChecks);
            Section("releases", ReleaseChecks);
            output.WriteLine();
            output.WriteLine(failed == 0 ? "PASSED: " + passed + " checks" : "FAILED: " + failed + " of " + (passed + failed) + " checks");
            return failed;
        }

        static void Section(string name, Action body)
        {
            output.WriteLine("[" + name + "]");
            try { body(); }
            catch (Exception ex) { Check(false, name + " crashed", ex.GetType().Name + ": " + ex.Message); }
        }

        static void Check(bool ok, string what, string detail)
        {
            if (ok) passed++;
            else failed++;
            output.WriteLine((ok ? "  ok    " : "  FAIL  ") + what + (ok || string.IsNullOrEmpty(detail) ? "" : " -- " + detail));
        }

        static void Equal<T>(T expected, T actual, string what)
        {
            Check(EqualityComparer<T>.Default.Equals(expected, actual), what, "expected " + expected + ", got " + actual);
        }

        static Options Parse(string[] args, Dictionary<string, string> env)
        {
            return Options.Parse(args, delegate(string name) { string v; return env.TryGetValue(name, out v) ? v : null; });
        }

        static string Refused(string[] args, Dictionary<string, string> env)
        {
            try { Parse(args, env); return null; }
            catch (OptionsException ex) { return ex.Message; }
        }

        static void OptionChecks()
        {
            var none = new Dictionary<string, string>();
            var o = Parse(new string[0], none);
            Equal("http://127.0.0.1:8600", o.Server, "Default server");
            Equal("v1", o.Release, "Default release");
            Equal(250, o.PollMs, "Default poll interval");
            var env = new Dictionary<string, string> { { "PHARMACYASSIST_SERVER", "http://host:9000/" }, { "PHARMACYASSIST_RELEASE", "V3" } };
            o = Parse(new string[0], env);
            Equal("http://host:9000", o.Server, "Server from the environment, trailing slash dropped");
            Equal("v3", o.Release, "Release from the environment");
            Equal("v2", Parse(new[] { "--release", "v2" }, env).Release, "The command line wins");
            Equal(12, Parse(new[] { "--drift", "12", "--release-seed", "7" }, none).DriftSeconds, "Drift seconds");
            Check(Refused(new[] { "--drift", "1" }, none) != null, "Drift of 1 s is refused", "");
            Check(Refused(new[] { "--server", "ftp://x" }, none) != null, "A non-http server is refused", "");
            Check(Refused(new[] { "--release", "v9" }, none) != null, "An unknown release is refused", "");
            Check(Refused(new[] { "--poll-ms", "10" }, none) != null, "A poll interval under 50 ms is refused", "");
            Check(Refused(new[] { "--bogus" }, none) == "Unknown option: --bogus", "Unknown options are refused", "");
            Check(Refused(new[] { "--server" }, none) == "--server needs a value.", "A missing value is refused", "");
        }

        static void JsonChecks()
        {
            var d = Json.ParseObj("{\"a\": 1, \"b\": \"x\", \"c\": true, \"d\": [1, 2], \"e\": {\"f\": \"g\"}}");
            Equal(1, Json.Int(d, "a", 0), "Int");
            Equal("x", Json.Str(d, "b", ""), "Str");
            Equal(true, Json.Bool(d, "c", false), "Bool");
            Equal(2, Json.Arr(d, "d").Count(), "Arr");
            Equal("g", Json.Str(Json.Obj(d, "e"), "f", ""), "Obj");
            Equal(7, Json.Int(d, "missing", 7), "Fallbacks");
            Equal(0, Json.ParseObj("").Count, "Empty text is an empty object");
            Equal("{\n  \"q\": \"a\\\"b\",\n  \"n\": 3\n}\n", Json.Write(new JObj { { "q", "a\"b" }, { "n", 3 } }), "Write escapes and indents");
            Equal("a%20b%26c", Api.Q("a b&c"), "Query values are escaped");
        }

        static List<Dictionary<string, object>> Elements(ReleaseUi ui)
        {
            var root = (Dictionary<string, object>)Json.Parse(Json.Write(LocatorMap.Build(ui, new Options())));
            return Json.Arr(root, "elements").Cast<Dictionary<string, object>>().ToList();
        }

        static Dictionary<string, object> El(List<Dictionary<string, object>> map, string key)
        {
            return map.First(x => (string)x["key"] == key);
        }

        static string Ids(List<Dictionary<string, object>> map)
        {
            return string.Join(",", map.Select(e => (string)e["automation_id"]).ToArray());
        }

        static void UniqueIds(List<Dictionary<string, object>> map, string release)
        {
            var dupes = map.Where(e => (string)e["automation_id"] != "").GroupBy(e => (string)e["automation_id"])
                           .Where(g => g.Count() > 1).Select(g => g.Key).ToList();
            Check(dupes.Count == 0, release + " AutomationIds are unique", string.Join(",", dupes.ToArray()));
        }

        static void ReleaseChecks()
        {
            var rules = ReleaseRules.Load(ReleaseRules.DefaultPath);
            Equal("v1,v2,v3,v4", string.Join(",", rules.Releases.ToArray()), "Four releases");
            var v1Ui = new ReleaseUi(rules, "v1", -1);
            var v1 = Elements(v1Ui);
            var keys = new HashSet<string>(v1.Select(e => (string)e["key"]));
            Check(v1.Count >= 45, "The v1 map lists every authored element", v1.Count + " elements");
            Check(v1.All(e => (string)e["automation_id"] == (string)e["key"]), "v1 AutomationIds are the authored names", "");
            Equal("User name:", (string)El(v1, "txtUser")["name"], "An edit's Name comes from its label");
            Equal("Start dispense", (string)El(v1, "btnStart")["name"], "A button's Name is its text");

            foreach (var release in rules.Releases)
            {
                var unknown = new List<string>();
                Dictionary<string, string> map;
                if (rules.Names.TryGetValue(release, out map)) unknown.AddRange(map.Keys.Where(k => !keys.Contains(k)));
                if (rules.Types.TryGetValue(release, out map)) unknown.AddRange(map.Keys.Where(k => !keys.Contains(k)));
                List<string[]> swaps;
                if (rules.Swaps.TryGetValue(release, out swaps)) unknown.AddRange(swaps.SelectMany(p => p).Where(k => !keys.Contains(k)));
                Check(unknown.Count == 0, release + " name, type and swap rules all name real elements", string.Join(",", unknown.ToArray()));
            }
            var unused = rules.Text.SelectMany(r => r.Value.Keys).Where(k => !v1Ui.State.AskedTexts.Contains(k)).Distinct().ToList();
            Check(unused.Count == 0, "Every text rule matches an authored text", string.Join(" | ", unused.ToArray()));

            var v2 = Elements(new ReleaseUi(rules, "v2", -1));
            var missing = v1.Select(e => (string)e["key"]).Where(k => ReleaseRules.Lookup(rules.Names, "v2", k) == null).ToList();
            Check(missing.Count == 0, "v2 renames every element", string.Join(",", missing.ToArray()));
            Check(v2.All(e => (string)e["automation_id"] != (string)e["key"]), "No v2 AutomationId keeps its v1 value", "");
            UniqueIds(v2, "v2");
            Equal("Log in", (string)El(v2, "btnSignIn")["name"], "v2 button text: Sign in -> Log in");
            Equal("Password:", (string)El(v2, "txtPassword")["name"], "v2 keeps the labels");
            Equal("txtPassword", (string)El(v2, "txtUser")["swapped_with"], "v2 swaps user name and password");

            var v3a = Elements(new ReleaseUi(rules, "v3", 42));
            var v3b = Elements(new ReleaseUi(rules, "v3", 42));
            var v3c = Elements(new ReleaseUi(rules, "v3", -1));
            UniqueIds(v3a, "v3");
            Check(Ids(v3a) == Ids(v3b), "v3 with --release-seed is repeatable", "");
            Check(Ids(v3a) != Ids(v3c), "v3 without a seed differs", "");

            var v4 = Elements(new ReleaseUi(rules, "v4", 1));
            UniqueIds(v4, "v4");
            var notLinks = rules.Types["v4"].Keys.Where(k => (string)El(v4, k)["control_type"] != "Text").ToList();
            Check(notLinks.Count == 0, "v4 turns its five buttons into link labels", string.Join(",", notLinks.ToArray()));
            Equal("How many:", (string)El(v4, "txtQuantity")["name"], "v4 rewords labels");
            Equal("txtWitnessPassword", (string)El(v4, "txtWitnessUser")["swapped_with"], "v4 adds the witness swap");

            var drifting = new ReleaseUi(rules, "v1", 3);
            var before = Ids(Elements(drifting));
            drifting.Drift();
            Check(Ids(Elements(drifting)) != before, "Drift renames every control", "");
        }
    }
}
