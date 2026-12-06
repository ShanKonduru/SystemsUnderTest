// Harbor Mutual Fleet Desk - applies a UI release to a window and gives the locator map of its elements.
//
// Every element a test can reach has an x:Name, its authored (v1) key. ReleaseUi finds them in the logical tree and
// sets, for the release in force: the AutomationId, the window title, button / menu / tab / check box texts, label
// texts (and so the Names of the fields they label, through AutomationProperties.LabeledBy), swapped field positions,
// and in v4 a few buttons shown as hyperlinks. App code never looks elements up by AutomationId.
using System.Windows;
using System.Windows.Automation;
using System.Windows.Automation.Peers;
using System.Windows.Controls;
using System.Windows.Documents;
using HarborMutual.FleetDesk.Core;

namespace HarborMutual.FleetDesk.Ui;

public sealed class ReleaseUi
{
    readonly Window window;
    readonly string windowKey;
    readonly string authoredTitle;
    readonly Dictionary<string, DependencyObject> elements = new();
    readonly Dictionary<string, Hyperlink> links = new();
    readonly Dictionary<string, string> titleArgs = new();

    public static readonly List<ReleaseUi> Open = new();
    public static Release Current { get; set; } = null!;

    public ReleaseUi(Window window, string windowKey, string authoredTitle)
    {
        this.window = window;
        this.windowKey = windowKey;
        this.authoredTitle = authoredTitle;
        Collect(window);
    }

    public string WindowKey => windowKey;
    public IReadOnlyDictionary<string, DependencyObject> Elements => elements;

    void Collect(DependencyObject node)
    {
        if (node is FrameworkElement fe && !string.IsNullOrEmpty(fe.Name) && !elements.ContainsKey(fe.Name)) elements[fe.Name] = fe;
        foreach (object child in LogicalTreeHelper.GetChildren(node))
            if (child is DependencyObject d) Collect(d);
    }

    /// <summary>Rewrites the window for the release in force. Call once, after InitializeComponent.</summary>
    public ReleaseUi Apply(IDictionary<string, string>? args = null)
    {
        var r = Current;
        if (args is not null) foreach (var kv in args) titleArgs[kv.Key] = kv.Value;
        Retitle();
        foreach (var (key, el) in elements)
        {
            switch (el)
            {
                case Label label:
                    if (label.Content is string words) label.Content = r.Label(words);
                    if (TargetOf(label) is UIElement target) AutomationProperties.SetLabeledBy(target, label);
                    break;
                case HeaderedItemsControl h when h.Header is string hw: h.Header = r.Text(hw); break;   // menu items
                case HeaderedContentControl h when h.Header is string hw: h.Header = r.Text(hw); break; // tabs, group boxes
                case ContentControl c when c.Content is string cw && el is not Window: c.Content = r.Text(cw); break;
            }
        }
        foreach (var (a, b) in r.Swaps) Swap(a, b);
        foreach (var key in elements.Keys.ToList())
            if (r.Hyperlink(key) && elements[key] is Button button) links[key] = ToHyperlink(button);
        ApplyIds();
        Open.Add(this);
        window.Closed += (_, _) => Open.Remove(this);
        return this;
    }

    void Retitle()
    {
        string t = Current.Text(authoredTitle);
        foreach (var kv in titleArgs) t = t.Replace("{" + kv.Key + "}", kv.Value);
        window.Title = t;
    }

    public void ApplyIds()
    {
        foreach (var (key, el) in elements) AutomationProperties.SetAutomationId(el, Current.Id(key));
        foreach (var (key, link) in links) AutomationProperties.SetAutomationId(link, Current.Id(key));
    }

    void Swap(string a, string b)
    {
        if (!elements.TryGetValue(a, out var x) || !elements.TryGetValue(b, out var y)) return;
        SwapCells((UIElement)x, (UIElement)y);
        if (LabelFor(x) is { } lx && LabelFor(y) is { } ly) SwapCells(lx, ly);
    }

    Label? LabelFor(DependencyObject target) => elements.Values.OfType<Label>().FirstOrDefault(l => ReferenceEquals(TargetOf(l), target));

    // Target="{Binding ElementName=...}" resolves only once the window loads: read the element name instead.
    DependencyObject? TargetOf(Label label) =>
        label.Target ?? (System.Windows.Data.BindingOperations.GetBinding(label, Label.TargetProperty)?.ElementName is { } n
                         && elements.TryGetValue(n, out var t) ? t : null);

    static void SwapCells(UIElement x, UIElement y)
    {
        int xr = Grid.GetRow(x), xc = Grid.GetColumn(x), yr = Grid.GetRow(y), yc = Grid.GetColumn(y);
        Grid.SetRow(x, yr); Grid.SetColumn(x, yc);
        Grid.SetRow(y, xr); Grid.SetColumn(y, xc);
    }

    // v4: the button is replaced by a TextBlock holding a Hyperlink that clicks it (the button stays, collapsed).
    static Hyperlink ToHyperlink(Button button)
    {
        var link = new Hyperlink(new Run(StripAccess(button.Content as string ?? "")));
        link.Click += (_, _) => button.RaiseEvent(new RoutedEventArgs(System.Windows.Controls.Primitives.ButtonBase.ClickEvent));
        link.SetBinding(ContentElement.IsEnabledProperty, new System.Windows.Data.Binding(nameof(UIElement.IsEnabled)) { Source = button });
        var text = new TextBlock(link) { VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(6, 0, 6, 0) };
        switch (button.Parent)
        {
            case Panel panel:
                panel.Children.Insert(panel.Children.IndexOf(button), text);
                CopyCell(button, text);
                break;
            case ToolBar bar:
                bar.Items.Insert(bar.Items.IndexOf(button), text);
                break;
        }
        button.Visibility = Visibility.Collapsed;
        return link;
    }

    static void CopyCell(UIElement from, UIElement to)
    {
        Grid.SetRow(to, Grid.GetRow(from)); Grid.SetColumn(to, Grid.GetColumn(from));
        DockPanel.SetDock(to, DockPanel.GetDock(from));
    }

    public static string StripAccess(string s) => s.Replace("__", "\u0001").Replace("_", "").Replace("\u0001", "_");

    /// <summary>Drift: every open window's elements get their AutomationIds in the new generation.</summary>
    public static void DriftAll()
    {
        Current = Current.Drifted();
        foreach (var ui in Open.ToList()) ui.ApplyIds();
    }

    /// <summary>This window's part of the locator map, read from the elements' own automation peers.</summary>
    public Dictionary<string, object?> Map()
    {
        var controls = new Dictionary<string, object?>();
        foreach (var (key, el) in elements.OrderBy(kv => kv.Key, StringComparer.Ordinal))
        {
            AutomationPeer? peer = links.TryGetValue(key, out var link)
                ? ContentElementAutomationPeer.CreatePeerForElement(link)
                : el is UIElement ui ? UIElementAutomationPeer.CreatePeerForElement(ui) : null;
            // A window that was never shown has no visuals, so a peer may not know its Name yet: fall back to what UI
            // Automation reports on screen (the labelling Label, or the text, without the access key marker).
            string? name = peer?.GetName();
            if (string.IsNullOrEmpty(name))
            {
                name = AutomationProperties.GetLabeledBy(el) is Label { Content: string l } ? StripAccess(l)
                    : links.ContainsKey(key) && el is Button { Content: string lc } ? StripAccess(lc)
                    : el switch
                    {
                        HeaderedItemsControl { Header: string h } => StripAccess(h),
                        HeaderedContentControl { Header: string h } => StripAccess(h),
                        ContentControl { Content: string c } when el is not Window => StripAccess(c),
                        TextBlock t => t.Text,
                        _ => null,
                    };
            }
            string? type = peer?.GetAutomationControlType().ToString();
            // A TabItem's own peer (the one its TabControl hands to UI Automation is another) reports Custom and the
            // header with its access key marker; on screen it is a TabItem named by the header text.
            if (el is TabItem { Header: string tab }) { type = "TabItem"; name = StripAccess(tab); }
            string? swapped = Current.SwappedWith(key);
            controls[key] = new Dictionary<string, object?>
            {
                ["automation_id"] = Current.Id(key),
                ["control_type"] = type,
                ["class_name"] = links.ContainsKey(key) ? "Hyperlink" : el.GetType().Name,
                ["name"] = string.IsNullOrEmpty(name) ? null : name,
                ["swapped_with"] = swapped,
            };
        }
        return new Dictionary<string, object?> { ["title"] = window.Title, ["controls"] = controls };
    }
}
