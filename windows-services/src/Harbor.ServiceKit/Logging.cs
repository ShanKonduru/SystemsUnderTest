using Microsoft.Extensions.Logging;

namespace HarborMutual.Services.Kit;

/// <summary>The service log: data\logs\&lt;ServiceName&gt;.log, stamped with the service clock.</summary>
public sealed class FileLoggerProvider(ServiceContext ctx) : ILoggerProvider
{
    readonly object gate = new();
    readonly string path = ctx.PathIn("logs", ctx.Service.ServiceName + ".log");

    public ILogger CreateLogger(string categoryName) => new FileLogger(this, categoryName);

    internal void Write(LogLevel level, string category, string message, Exception? error)
    {
        var line = $"{ctx.Clock.Now:yyyy-MM-dd'T'HH:mm:ss.fff} {level.ToString().ToUpperInvariant(),-11} {category}: {message}";
        if (error is not null) line += Environment.NewLine + error;
        lock (gate)
        {
            Directory.CreateDirectory(System.IO.Path.GetDirectoryName(path)!);
            File.AppendAllText(path, line + Environment.NewLine);
        }
    }

    public void Dispose()
    {
    }

    sealed class FileLogger(FileLoggerProvider provider, string category) : ILogger
    {
        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;
        public bool IsEnabled(LogLevel logLevel) => logLevel >= LogLevel.Information;

        public void Log<TState>(LogLevel logLevel, EventId eventId, TState state, Exception? exception,
                                Func<TState, Exception?, string> formatter)
        {
            if (IsEnabled(logLevel)) provider.Write(logLevel, category, formatter(state, exception), exception);
        }
    }
}
