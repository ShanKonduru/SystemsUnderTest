using System.Windows;
using System.Windows.Controls;
using HarborMutual.FleetDesk.Core;

namespace HarborMutual.FleetDesk.Ui;

public partial class VehicleWindow : Window
{
    static readonly string[] Makes = { "Ford", "Freightliner", "Great Dane", "Isuzu", "Kenworth", "Peterbilt", "Ram", "Toyota", "Volvo" };

    readonly Session session;
    readonly Fleet fleet;
    readonly string? editing;
    public ReleaseUi Ui { get; }
    public Vehicle? Saved { get; private set; }

    public VehicleWindow(Session session, Fleet fleet, Vehicle? existing)
    {
        this.session = session;
        this.fleet = fleet;
        editing = existing?.Unit;
        InitializeComponent();
        foreach (var c in Enum.GetValues<VehicleClass>()) cboClass.Items.Add(c);
        foreach (var m in Makes) cboMake.Items.Add(m);
        cboDriver.Items.Add(new Driver { Id = "", Name = "(none)" });
        foreach (var d in fleet.Drivers) cboDriver.Items.Add(d);
        cboDriver.SelectedIndex = 0;
        Ui = new ReleaseUi(this, "vehicle", "{action} - {fleet}").Apply(new Dictionary<string, string>
        {
            ["action"] = existing is null ? ReleaseUi.Current.Text("Add vehicle") : ReleaseUi.Current.Text("Edit vehicle") + " " + existing.Unit,
            ["fleet"] = fleet.Id,
        });
        if (existing is not null) Fill(VehicleInput.From(existing));
        UpdateHazmat();
        Loaded += (_, _) => txtUnit.Focus();
    }

    void Fill(VehicleInput v)
    {
        txtUnit.Text = v.Unit;
        txtVin.Text = v.Vin;
        txtYear.Text = v.Year;
        cboMake.Text = v.Make;
        txtModel.Text = v.Model;
        cboClass.SelectedItem = v.Class;
        txtValue.Text = v.Value;
        txtZip.Text = v.Zip;
        cboDriver.SelectedItem = fleet.Drivers.FirstOrDefault(d => d.Id == v.DriverId) ?? cboDriver.Items[0];
        chkHazmat.IsChecked = v.Hazmat;
    }

    VehicleInput Read() => new()
    {
        Unit = txtUnit.Text, Vin = txtVin.Text, Year = txtYear.Text, Make = cboMake.Text, Model = txtModel.Text,
        Class = cboClass.SelectedItem as VehicleClass?, Value = txtValue.Text, Zip = txtZip.Text,
        DriverId = (cboDriver.SelectedItem as Driver)?.Id, Hazmat = chkHazmat.IsChecked == true,
    };

    void Class_Changed(object sender, SelectionChangedEventArgs e) => UpdateHazmat();

    void UpdateHazmat()
    {
        bool heavy = cboClass.SelectedItem is VehicleClass.Heavy;
        chkHazmat.IsEnabled = heavy;
        if (!heavy) chkHazmat.IsChecked = false;
    }

    void Save_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            Saved = session.Store.SaveVehicle(session.User, fleet.Id, Read(), editing);
            DialogResult = true;
        }
        catch (StoreException ex)
        {
            txtVehicleError.Text = ex.Message;
        }
    }
}
