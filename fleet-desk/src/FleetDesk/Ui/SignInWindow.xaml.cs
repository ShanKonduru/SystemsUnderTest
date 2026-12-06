using System.Windows;
using HarborMutual.FleetDesk.Core;

namespace HarborMutual.FleetDesk.Ui;

public partial class SignInWindow : Window
{
    readonly Session session;
    public ReleaseUi Ui { get; }

    public SignInWindow(Session session)
    {
        this.session = session;
        InitializeComponent();
        Ui = new ReleaseUi(this, "signin", "Sign in - Harbor Mutual Fleet Desk").Apply();
        Loaded += (_, _) => txtUser.Focus();
    }

    void SignIn_Click(object sender, RoutedEventArgs e)
    {
        if (session.Locked) return;
        string user = txtUser.Text.Trim();
        if (user.Length == 0)
        {
            txtSignInError.Text = "Enter your user name.";
            txtUser.Focus();
            return;
        }
        if (pwdPassword.Password != session.Options.Password)
        {
            session.Failures++;
            session.Store.Log(user, "sign_in_failed", $"attempt {session.Failures} of {Session.MaxAttempts}");
            if (session.Locked)
            {
                txtSignInError.Text = "Too many attempts. Restart Fleet Desk.";
                btnSignIn.IsEnabled = false;
                pwdPassword.IsEnabled = false;
                return;
            }
            txtSignInError.Text = "Invalid user name or password.";
            pwdPassword.SelectAll();
            pwdPassword.Focus();
            return;
        }
        session.Failures = 0;
        session.User = user;
        session.Store.Log(user, "sign_in", "");
        DialogResult = true;
    }
}
