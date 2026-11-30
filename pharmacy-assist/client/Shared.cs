// PharmacyAssist touch client: formatting, a small JSON writer and reader helpers.
// The client holds no business data: the server (pharmacy_assist/server) is the system of record.

using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text;
using System.Web.Script.Serialization;

namespace PharmacyAssist
{
    static class Fmt
    {
        public static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

        public static string Date(DateTime value) { return value.ToString("yyyy-MM-dd", Inv); }
        public static string Stamp(DateTime value) { return value.ToString("yyyy-MM-dd HH:mm:ss", Inv); }

        public static string StripMnemonic(string text)
        {
            return (text ?? "").Replace("&&", "\u0001").Replace("&", "").Replace("\u0001", "&");
        }
    }

    // ── a small JSON writer (ordered keys, indented) and reader helpers ─────
    class JObj : List<KeyValuePair<string, object>>
    {
        public void Add(string key, object value) { Add(new KeyValuePair<string, object>(key, value)); }
    }

    static class Json
    {
        public static string Write(object value)
        {
            var sb = new StringBuilder();
            WriteValue(sb, value, 0);
            sb.Append('\n');
            return sb.ToString();
        }

        static void WriteValue(StringBuilder sb, object value, int indent)
        {
            if (value == null) sb.Append("null");
            else if (value is string) WriteString(sb, (string)value);
            else if (value is bool) sb.Append((bool)value ? "true" : "false");
            else if (value is decimal) sb.Append(((decimal)value).ToString("0.00", Fmt.Inv));
            else if (value is int || value is long) sb.Append(Convert.ToString(value, Fmt.Inv));
            else if (value is JObj)
            {
                var obj = (JObj)value;
                if (obj.Count == 0) { sb.Append("{}"); return; }
                sb.Append("{\n");
                for (int i = 0; i < obj.Count; i++)
                {
                    sb.Append(' ', indent + 2);
                    WriteString(sb, obj[i].Key);
                    sb.Append(": ");
                    WriteValue(sb, obj[i].Value, indent + 2);
                    sb.Append(i < obj.Count - 1 ? ",\n" : "\n");
                }
                sb.Append(' ', indent).Append('}');
            }
            else if (value is IEnumerable)
            {
                var items = ((IEnumerable)value).Cast<object>().ToList();
                if (items.Count == 0) { sb.Append("[]"); return; }
                bool simple = items.All(x => x == null || x is string || x is bool || x is int || x is decimal);
                if (simple)
                {
                    sb.Append('[');
                    for (int i = 0; i < items.Count; i++) { if (i > 0) sb.Append(", "); WriteValue(sb, items[i], indent); }
                    sb.Append(']');
                    return;
                }
                sb.Append("[\n");
                for (int i = 0; i < items.Count; i++)
                {
                    sb.Append(' ', indent + 2);
                    WriteValue(sb, items[i], indent + 2);
                    sb.Append(i < items.Count - 1 ? ",\n" : "\n");
                }
                sb.Append(' ', indent).Append(']');
            }
            else throw new ArgumentException("Cannot write " + value.GetType().Name + " as JSON.");
        }

        static void WriteString(StringBuilder sb, string s)
        {
            sb.Append('"');
            foreach (char c in s)
            {
                switch (c)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (c < ' ') sb.Append("\\u").Append(((int)c).ToString("x4"));
                        else sb.Append(c);
                        break;
                }
            }
            sb.Append('"');
        }

        public static object Parse(string text) { return new JavaScriptSerializer().DeserializeObject(text); }

        public static Dictionary<string, object> ParseObj(string text)
        {
            if (string.IsNullOrEmpty(text) || text.Trim().Length == 0) return new Dictionary<string, object>();
            var d = Parse(text) as Dictionary<string, object>;
            if (d == null) throw new FormatException("Expected a JSON object.");
            return d;
        }

        public static Dictionary<string, object> Obj(Dictionary<string, object> d, string key)
        {
            object v;
            return d != null && d.TryGetValue(key, out v) ? v as Dictionary<string, object> : null;
        }

        public static IEnumerable<object> Arr(Dictionary<string, object> d, string key)
        {
            object v;
            if (d != null && d.TryGetValue(key, out v) && v is object[]) return (object[])v;
            return new object[0];
        }

        public static string Str(Dictionary<string, object> d, string key, string fallback)
        {
            object v;
            return d != null && d.TryGetValue(key, out v) && v != null ? Convert.ToString(v, Fmt.Inv) : fallback;
        }

        public static int Int(Dictionary<string, object> d, string key, int fallback)
        {
            object v;
            if (d == null || !d.TryGetValue(key, out v) || v == null) return fallback;
            try { return Convert.ToInt32(v, Fmt.Inv); }
            catch (FormatException) { return fallback; }
        }

        public static bool Bool(Dictionary<string, object> d, string key, bool fallback)
        {
            object v;
            return d != null && d.TryGetValue(key, out v) && v is bool ? (bool)v : fallback;
        }
    }
}
