namespace HarborMutual.Services.Kit;

/// <summary>A record has an activity log; the kit writes start, stop, reset and clock_set into it.</summary>
public interface IRecord
{
    List<Activity> Activity { get; }
}

public sealed class Activity
{
    public DateTime At { get; set; }
    public string Kind { get; set; } = "";
    public object? Detail { get; set; }
}

/// <summary>The system of record: one JSON file, rewritten atomically (temp file, then rename) after every change, so
/// a test reading it never sees half a file.</summary>
public sealed class RecordStore<T> where T : class, IRecord
{
    readonly string path;
    readonly object gate = new();
    T current;

    public RecordStore(string path, Func<T> seed, bool reset)
    {
        this.path = path;
        if (reset || !File.Exists(path))
        {
            current = seed();
            Save();
        }
        else
        {
            current = Json.Deserialize<T>(File.ReadAllText(path))
                      ?? throw new IOException($"{path} holds no record");
        }
    }

    public string Path => path;

    public TResult Read<TResult>(Func<T, TResult> read)
    {
        lock (gate) return read(current);
    }

    public TResult Update<TResult>(Func<T, TResult> change)
    {
        lock (gate)
        {
            var result = change(current);
            Save();
            return result;
        }
    }

    public void Update(Action<T> change) => Update<bool>(r =>
    {
        change(r);
        return true;
    });

    public void Replace(T record)
    {
        lock (gate)
        {
            current = record;
            Save();
        }
    }

    void Save()
    {
        var tmp = path + ".tmp";
        File.WriteAllText(tmp, Json.Serialize(current));
        File.Move(tmp, path, overwrite: true);
    }
}
