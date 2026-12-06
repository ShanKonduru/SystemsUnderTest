using System.ComponentModel;
using System.IO;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Data;
using System.Windows.Threading;
using HarborMutual.FleetDesk.Core;
using Microsoft.Win32;

namespace HarborMutual.FleetDesk.Ui;

public partial class MainWindow : Window
{
    public const int SlowRatingMs = 12000;

    readonly Session session;
    public ReleaseUi Ui { get; }
    Fleet fleet;
    VehicleClass? classFilter;
    ICollectionView? view;
    bool rating;
    DispatcherTimer? driftTimer;
    readonly HashSet<Vehicle> removed = new();

    public MainWindow(Session session)
    {
        this.session = session;
        InitializeComponent();
        Ui = new ReleaseUi(this, "main", "Harbor Mutual Fleet Desk 1.0").Apply();
        var style = new Style(typeof(ListBoxItem));
        if (!Defects.Has("driver_items_unnamed"))
            style.Setters.Add(new Setter(AutomationProperties.NameProperty, new Binding(nameof(Driver.Name))));
        lbDrivers.ItemContainerStyle = style;
        fleet = session.Store.Data.Fleets[0];
        BuildTree();
        sbRelease.Text = "Release " + ReleaseUi.Current.Name;
        if (session.Options.Drift > 0)
        {
            driftTimer = new DispatcherTimer { Interval = TimeSpan.FromSeconds(session.Options.Drift) };
            driftTimer.Tick += (_, _) => Drift();
            driftTimer.Start();
        }
    }

    public void SignedIn()
    {
        sbUser.Text = session.User;
        Status($"Signed in as {session.User}.");
        txtSearch.Focus();
    }

    void Status(string text) => sbText.Text = text;

    void Drift()
    {
        ReleaseUi.DriftAll();
        App.WriteLocatorMap();
        session.Store.Log("system", "drift", $"generation {ReleaseUi.Current.Generation}");
    }

    // ---- fleets tree ----------------------------------------------------------------------------------------------

    void BuildTree()
    {
        tvFleets.Items.Clear();
        foreach (var f in session.Store.Data.Fleets)
        {
            var node = new TreeViewItem { Header = $"{f.Id} · {f.Name}", Tag = f, IsExpanded = f == fleet };
            foreach (var c in Enum.GetValues<VehicleClass>())
            {
                int n = f.Vehicles.Count(v => v.Class == c);
                if (n > 0) node.Items.Add(new TreeViewItem { Header = $"{c} ({n})", Tag = c });
            }
            tvFleets.Items.Add(node);
            if (f == fleet && classFilter is null) node.IsSelected = true;
        }
        ShowFleet();
    }

    void Tree_Changed(object sender, RoutedPropertyChangedEventArgs<object> e)
    {
        if (e.NewValue is not TreeViewItem item) return;
        if (item.Tag is Fleet f) { fleet = f; classFilter = null; }
        else if (item.Tag is VehicleClass c && item.Parent is TreeViewItem parent && parent.Tag is Fleet pf) { fleet = pf; classFilter = c; }
        ShowFleet();
    }

    void ShowFleet()
    {
        view = CollectionViewSource.GetDefaultView(fleet.Vehicles);
        view.Filter = Matches;
        dgVehicles.ItemsSource = null;
        dgVehicles.ItemsSource = view;
        lbDrivers.ItemsSource = fleet.Drivers;
        sbFleet.Text = $"{fleet.Id} {fleet.Name} ({fleet.Policy})";
        UpdateCount();
        UpdatePremium();
        UpdateButtons();
    }

    bool Matches(object o)
    {
        var v = (Vehicle)o;
        if (removed.Contains(v)) return false;
        if (classFilter is not null && v.Class != classFilter) return false;
        string q = txtSearch.Text.Trim();
        return q.Length == 0 || v.Unit.Contains(q, StringComparison.OrdinalIgnoreCase) || v.Vin.Contains(q, StringComparison.OrdinalIgnoreCase)
            || v.Make.Contains(q, StringComparison.OrdinalIgnoreCase) || v.Model.Contains(q, StringComparison.OrdinalIgnoreCase);
    }

    void Refresh()
    {
        view?.Refresh();
        UpdateCount();
        if (!Defects.Has("stale_total")) UpdatePremium();
        UpdateButtons();
    }

    void UpdateCount()
    {
        int shown = view?.Cast<object>().Count() ?? 0;
        txtCount.Text = $"{shown} of {fleet.Vehicles.Count} vehicles";
    }

    void UpdatePremium()
    {
        var s = Rules.Summary(fleet.Vehicles, session.Store.ThisYear);
        valVehicles.Text = s.Vehicles.ToString();
        valSubtotal.Text = Rules.Money(s.Subtotal);
        valDiscount.Text = $"{s.DiscountRate * 100:0}% ({Rules.Money(s.Discount)})";
        valTotal.Text = Rules.Money(s.Total);
        var last = session.Store.Data.Ratings.LastOrDefault(r => r.Fleet == fleet.Id);
        valLastRating.Text = last is null ? "Not rated yet." : $"{last.Id}: {Rules.Money(last.Total)} for {last.Vehicles} vehicles, {last.At.Replace('T', ' ')}";
    }

    void UpdateButtons()
    {
        bool selected = dgVehicles.SelectedItem is Vehicle;
        btnEdit.IsEnabled = mnuEdit.IsEnabled = selected;
        btnRemove.IsEnabled = mnuRemove.IsEnabled = selected;
        btnRate.IsEnabled = mnuRate.IsEnabled = btnRateNow.IsEnabled = !rating;
    }

    void Search_Changed(object sender, TextChangedEventArgs e) { if (view is not null) { view.Refresh(); UpdateCount(); } }
    void ClearSearch_Click(object sender, RoutedEventArgs e) => txtSearch.Clear();
    void Grid_SelectionChanged(object sender, SelectionChangedEventArgs e) => UpdateButtons();
    void Tab_Changed(object sender, SelectionChangedEventArgs e) { }

    // ---- vehicles -------------------------------------------------------------------------------------------------

    void Add_Click(object sender, RoutedEventArgs e) => EditVehicle(null);

    void Edit_Click(object sender, RoutedEventArgs e)
    {
        if (dgVehicles.SelectedItem is Vehicle v) EditVehicle(v);
    }

    void Grid_DoubleClick(object sender, System.Windows.Input.MouseButtonEventArgs e)
    {
        if (dgVehicles.SelectedItem is Vehicle v) EditVehicle(v);
    }

    void EditVehicle(Vehicle? existing)
    {
        var dialog = new VehicleWindow(session, fleet, existing) { Owner = this };
        if (dialog.ShowDialog() != true || dialog.Saved is null) return;
        var saved = dialog.Saved;
        Refresh();
        BuildTreeCounts();
        dgVehicles.SelectedItem = fleet.Vehicles.FirstOrDefault(v => v.Unit == saved.Unit);
        if (dgVehicles.SelectedItem is not null) dgVehicles.ScrollIntoView(dgVehicles.SelectedItem);
        Status(existing is null ? $"Added {saved.Unit}." : $"Updated {saved.Unit}.");
    }

    void BuildTreeCounts()
    {
        foreach (TreeViewItem node in tvFleets.Items)
        {
            if (node.Tag is not Fleet f) continue;
            foreach (TreeViewItem child in node.Items)
                if (child.Tag is VehicleClass c) child.Header = $"{c} ({f.Vehicles.Count(v => v.Class == c)})";
        }
    }

    void Remove_Click(object sender, RoutedEventArgs e)
    {
        if (dgVehicles.SelectedItem is not Vehicle v) return;
        var answer = MessageBox.Show(this, $"Remove unit {v.Unit} ({v.Year} {v.Make} {v.Model}) from {fleet.Id}?",
            "Remove vehicle", MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No);
        if (answer != MessageBoxResult.Yes) return;
        try
        {
            session.Store.RemoveVehicle(session.User, fleet.Id, v.Unit);
            removed.Add(v);                 // the grid drops it at once, whatever the record says
            Refresh();
            BuildTreeCounts();
            Status($"Removed {v.Unit}.");
        }
        catch (StoreException ex)
        {
            MessageBox.Show(this, ex.Message, "Remove vehicle", MessageBoxButton.OK, MessageBoxImage.Warning);
        }
    }

    // ---- rating ---------------------------------------------------------------------------------------------------

    async void Rate_Click(object sender, RoutedEventArgs e)
    {
        if (rating) return;
        rating = true;
        UpdateButtons();
        prgRating.Visibility = Visibility.Visible;
        Status($"Rating {fleet.Id}...");
        var target = fleet;
        await Task.Delay(Defects.Has("slow_rating") ? SlowRatingMs : session.Options.LatencyMs);
        var r = session.Store.Rate(session.User, target.Id);
        prgRating.Visibility = Visibility.Collapsed;
        rating = false;
        UpdatePremium();
        UpdateButtons();
        Status($"Rated {target.Id}: {Rules.Money(r.Total)} ({r.Id}).");
    }

    // ---- export, sign-out, about ----------------------------------------------------------------------------------

    void Export_Click(object sender, RoutedEventArgs e)
    {
        var dialog = new SaveFileDialog
        {
            Title = "Export the vehicle schedule", Filter = "CSV files (*.csv)|*.csv|All files (*.*)|*.*",
            FileName = $"schedule-{fleet.Id}-{session.Store.Today}.csv",
            InitialDirectory = session.Options.ExportDir ?? Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments),
        };
        if (dialog.ShowDialog(this) != true) { Status("Export canceled."); return; }
        var rows = Defects.Has("export_realized_only")
            ? Enumerable.Range(0, dgVehicles.Items.Count)
                .Where(i => dgVehicles.ItemContainerGenerator.ContainerFromIndex(i) is not null)
                .Select(i => (Vehicle)dgVehicles.Items[i]).ToList()
            : (view?.Cast<Vehicle>() ?? fleet.Vehicles).ToList();
        File.WriteAllText(dialog.FileName, Store.ToCsv(fleet, rows));
        session.Store.Log(session.User, "schedule_exported", $"{rows.Count} vehicles to {dialog.FileName}", fleet.Id);
        Status($"Exported {rows.Count} vehicles to {dialog.FileName}.");
    }

    void SignOut_Click(object sender, RoutedEventArgs e)
    {
        session.Store.Log(session.User, "sign_out", "");
        session.User = "";
        Hide();
        var signIn = new SignInWindow(session);
        if (signIn.ShowDialog() != true) { Close(); return; }
        Show();
        SignedIn();
    }

    void Exit_Click(object sender, RoutedEventArgs e) => Close();

    void About_Click(object sender, RoutedEventArgs e) =>
        MessageBox.Show(this, $"Harbor Mutual Fleet Desk\nVersion 1.0, UI release {ReleaseUi.Current.Name}\nToday is {session.Store.Today}",
            ReleaseUi.StripAccess(ReleaseUi.Current.Text("_About Fleet Desk")), MessageBoxButton.OK, MessageBoxImage.Information);

    protected override void OnClosed(EventArgs e)
    {
        driftTimer?.Stop();
        base.OnClosed(e);
        Application.Current.Shutdown();
    }
}
