// Harbor Mutual Fleet Desk - one launch: options, the record, the signed-in user and sign-in attempts.
using HarborMutual.FleetDesk.Core;

namespace HarborMutual.FleetDesk.Ui;

public sealed class Session
{
    public const int MaxAttempts = 3;

    public Options Options { get; }
    public Store Store { get; }
    public string User { get; set; } = "";
    public int Failures { get; set; }

    public Session(Options options, Store store)
    {
        Options = options;
        Store = store;
    }

    public bool Locked => !Defects.Has("no_lockout") && Failures >= MaxAttempts;
}
