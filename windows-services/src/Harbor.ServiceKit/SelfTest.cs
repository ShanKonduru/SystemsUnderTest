namespace HarborMutual.Services.Kit;

public sealed record SelfCheck(string Name, Action Run);

public sealed class CheckFailed(string message) : Exception(message);

public static class Check
{
    public static void Equal<T>(T expected, T actual, string what)
    {
        if (!EqualityComparer<T>.Default.Equals(expected, actual))
            throw new CheckFailed($"{what}: expected {expected}, got {actual}");
    }

    public static void True(bool condition, string what)
    {
        if (!condition) throw new CheckFailed(what);
    }
}

/// <summary>--self-test: the service's business rules against worked examples. Exit 0 = all passed.</summary>
public static class SelfTest
{
    public static int Run(IHarborService svc)
    {
        var failed = 0;
        var checks = svc.SelfTests().ToList();
        foreach (var check in checks)
        {
            try
            {
                check.Run();
                Console.WriteLine($"PASS  {check.Name}");
            }
            catch (Exception e)
            {
                failed++;
                Console.WriteLine($"FAIL  {check.Name}: {e.Message}");
            }
        }
        Console.WriteLine($"{svc.Name} self-test: {checks.Count - failed} of {checks.Count} passed");
        return failed == 0 ? 0 : 1;
    }
}
