using System.Diagnostics;

namespace HarborMutual.Services.Kit;

/// <summary>The service clock: starts at --clock and runs in real time, so outputs are reproducible. A test moves it
/// with POST /sandbox/clock (to just before a scheduled run, into quiet hours...).</summary>
public sealed class ServiceClock(DateTime start)
{
    readonly object gate = new();
    DateTime origin = start;
    long ticks = Stopwatch.GetTimestamp();

    public DateTime Now
    {
        get
        {
            lock (gate)
            {
                var t = origin + Stopwatch.GetElapsedTime(ticks);
                return new DateTime(t.Ticks - t.Ticks % TimeSpan.TicksPerMillisecond, DateTimeKind.Unspecified);
            }
        }
    }

    public DateOnly Today => DateOnly.FromDateTime(Now);

    public void Set(DateTime now)
    {
        lock (gate)
        {
            origin = now;
            ticks = Stopwatch.GetTimestamp();
        }
    }
}
