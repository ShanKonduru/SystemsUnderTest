using System.Net;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Routing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Hosting.WindowsServices;
using Microsoft.Extensions.Logging;

namespace HarborMutual.Services.Kit;

/// <summary>Runs a service: as a Windows service when the Service Control Manager started it, else as a console
/// process (Ctrl+C or POST /sandbox/shutdown stops it the same way the SCM does).</summary>
public static class ServiceRunner
{
    public static string Version =>
        (Assembly.GetEntryAssembly() ?? typeof(ServiceRunner).Assembly).GetName().Version?.ToString(3) ?? "0.0.0";

    public static int Run(IHarborService svc, string[] args)
    {
        ServiceOptions options;
        try
        {
            options = ServiceOptions.Parse(svc, args, Environment.GetEnvironmentVariable);
        }
        catch (OptionsException e)
        {
            Console.Error.WriteLine(e.Message);
            return 2;
        }
        if (options.Help)
        {
            Console.WriteLine($"{svc.DisplayName} {Version} ({RuntimeInformation.FrameworkDescription}): {svc.Description}");
            Console.Write(options.HelpText());
            Console.WriteLine($"Planted defects: {string.Join(", ", svc.KnownDefects)}.");
            return 0;
        }
        if (options.SelfTest) return SelfTest.Run(svc);
        if (options.CreateQueues) return CreateQueues(svc, options);

        var mode = WindowsServiceHelpers.IsWindowsService() ? "service" : "console";
        var ctx = new ServiceContext(svc, options, mode);
        try
        {
            svc.Open(ctx);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.Text.Json.JsonException)
        {
            Console.Error.WriteLine($"Cannot open the record in {options.DataDir}: {e.Message}");
            return 3;
        }

        var builder = WebApplication.CreateBuilder(new WebApplicationOptions
        {
            Args = [],
            ContentRootPath = AppContext.BaseDirectory,
        });
        builder.Host.UseWindowsService(w => w.ServiceName = svc.ServiceName);
        builder.WebHost.ConfigureKestrel(k => k.Listen(IPAddress.Loopback, options.Port));
        builder.Logging.ClearProviders();
        builder.Logging.AddFilter("Microsoft", LogLevel.Warning);
        builder.Logging.AddProvider(new FileLoggerProvider(ctx));
        if (mode == "console") builder.Logging.AddSimpleConsole(c => c.SingleLine = true);
        else builder.Logging.AddEventLog(e => e.SourceName = svc.ServiceName);
        builder.Services.Configure<HostOptions>(h => h.ShutdownTimeout = TimeSpan.FromSeconds(20));
        builder.Services.ConfigureHttpJsonOptions(j => Json.Apply(j.SerializerOptions));
        builder.Services.AddSingleton(ctx);
        svc.Configure(builder.Services);

        var app = builder.Build();
        MapKit(app, ctx);
        svc.Map(app);
        svc.Log("start", new
        {
            mode,
            version = Version,
            framework = RuntimeInformation.FrameworkDescription,
            port = options.Port,
            pid = Environment.ProcessId,
            msmq = ctx.Msmq.State,
        });
        if (ctx.Msmq.Problem is { } problem) svc.Log("msmq_unavailable", new { problem });
        // Recorded when the host has stopped its workers, before it tells the Service Control Manager it has
        // stopped: a client that sees STOPPED also finds "stop" in the record.
        app.Lifetime.ApplicationStopped.Register(() => svc.Log("stop", new { mode }));
        try
        {
            app.Run();
        }
        catch (Exception e) when (e is IOException or InvalidOperationException)
        {
            Console.Error.WriteLine($"{svc.ServiceName} could not start: {e.Message}");
            svc.Log("start_failed", new { error = e.Message });
            return 3;
        }
        return Environment.ExitCode;
    }

    /// <summary>--create-queues: provisioning before an install. Exit 0 = every queue exists, 4 = MSMQ unavailable.</summary>
    static int CreateQueues(IHarborService svc, ServiceOptions options)
    {
        var mq = Msmq.Connect(options["msmq"], svc.Queues);
        if (!mq.On)
        {
            Console.Error.WriteLine($"MSMQ is {mq.State}{(mq.Problem is null ? "" : ": " + mq.Problem)}");
            return mq.State == Msmq.Off ? 2 : 4;
        }
        foreach (var q in svc.Queues)
            Console.WriteLine($"{mq.PathOf(q.Name),-48} {q.Role.ToString().ToLowerInvariant(),-4} {q.Help}");
        return 0;
    }

    static void MapKit(WebApplication app, ServiceContext ctx)
    {
        var svc = ctx.Service;
        app.MapGet("/health", () => new
        {
            service = svc.Name,
            service_name = svc.ServiceName,
            version = Version,
            framework = RuntimeInformation.FrameworkDescription,
            mode = ctx.Mode,
            status = "running",
            started_at = ctx.StartedAt,
            now = ctx.Clock.Now,
            msmq = ctx.Msmq.State,
        });
        app.MapGet("/api/queues", () => ctx.Msmq.Describe());

        var sandbox = SandboxGroup(app, ctx);
        sandbox.MapGet("/status", () => new
        {
            now = ctx.Clock.Now,
            data_dir = ctx.DataDir,
            mode = ctx.Mode,
            status = svc.Status(),
        });
        sandbox.MapPost("/reset", async () =>
        {
            await ctx.Work.WaitAsync();
            try
            {
                svc.Reset();
            }
            finally
            {
                ctx.Work.Release();
            }
            return Results.Json(new { reset = true });
        });
        sandbox.MapPost("/clock", (ClockRequest request) =>
        {
            if (request.Now is null) return Results.Json(new { error = "now is required" }, statusCode: 400);
            ctx.Clock.Set(request.Now.Value);
            svc.Log("clock_set", new { now = request.Now.Value });
            return Results.Json(new { now = ctx.Clock.Now });
        });
        sandbox.MapPost("/shutdown", (IHostApplicationLifetime lifetime) =>
        {
            lifetime.StopApplication();
            return Results.Json(new { stopping = true });
        });
    }

    /// <summary>Routes under /sandbox: refused (403) when no sandbox token is set, 401 on a wrong X-Sandbox-Token.
    /// A service adds its own test controls here.</summary>
    public static RouteGroupBuilder SandboxGroup(WebApplication app, ServiceContext ctx)
    {
        var group = app.MapGroup("/sandbox");
        group.AddEndpointFilter(async (call, next) =>
        {
            var token = ctx.Options.SandboxToken;
            if (token.Length == 0)
                return Results.Json(new { error = "sandbox disabled: no sandbox token is set" }, statusCode: 403);
            var given = call.HttpContext.Request.Headers["X-Sandbox-Token"].ToString();
            if (!CryptographicOperations.FixedTimeEquals(Encoding.UTF8.GetBytes(token), Encoding.UTF8.GetBytes(given)))
                return Results.Json(new { error = "bad sandbox token" }, statusCode: 401);
            return await next(call);
        });
        return group;
    }

    sealed record ClockRequest(DateTime? Now);
}
