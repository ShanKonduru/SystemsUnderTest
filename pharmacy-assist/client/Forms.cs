// PharmacyAssist touch client: the screens.
//
// One window, two panels: sign-in (fingerprint, badge, or user name and password) and the workspace (Dispense and
// History tabs). The fingerprint and badge are read by the station's readers (the digital twin), not typed: their
// events reach the client through the server (see StationPoller in Api.cs). A scanned barcode searches at once.
//
// Dispensing is guided: after Start, the Cabinet, Section, Drawer and Bin tiles light up one at a time (amber =
// tap next, green = open), each tap opening that part of the real cabinet. Controlled substances first need a
// witness (WitnessForm) and, at the end, a blind count of what is left in the bin.
//
// Every control is made through ReleaseUi (Releases.cs) with its authored v1 name, so UI releases and live drift
// can rename it. The client decides nothing itself: every rule is the server's, and its messages are shown as sent.

using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using System.Windows.Forms;

namespace PharmacyAssist
{
    static class Look
    {
        public static readonly Color Teal = Color.FromArgb(0x0f, 0x76, 0x6e);
        public static readonly Color Done = Color.FromArgb(0x16, 0xa3, 0x4a);
        public static readonly Color Next = Color.FromArgb(0xf5, 0x9e, 0x0b);
        public static readonly Color Idle = Color.FromArgb(0xe2, 0xe8, 0xf0);
        public static readonly Color Error = Color.Firebrick;
        public static readonly Font Body = new Font("Segoe UI", 10f);
        public static readonly Font Strong = new Font("Segoe UI", 14f, FontStyle.Bold);
        public static readonly Font Tile = new Font("Segoe UI", 13f, FontStyle.Bold);

        public static Label Text(Control parent, string text, int x, int y, int width, int height)
        {
            var label = new Label { Text = text, AutoSize = false };
            label.SetBounds(x, y, width, height);
            parent.Controls.Add(label);
            return label;
        }
    }

    // ── the main window ─────────────────────────────────────────────────────
    class MainForm : Form
    {
        const string W = "MainForm";
        static readonly string[] Steps = { "cabinet", "section", "drawer", "bin" };
        readonly ReleaseUi ui;
        readonly Options options;
        readonly Api api;              // null: built for a locator map, never shown
        StationPoller poller;
        readonly Timer driftTimer = new Timer();

        readonly Panel band = new Panel();
        readonly Label lblUser = new Label();
        readonly Label lblStation = new Label();
        Control btnSignOut;

        readonly Panel pnlLogin = new Panel();
        readonly TextBox txtUser = new TextBox();
        readonly TextBox txtPassword = new TextBox();
        readonly Label lblLoginMessage = new Label();
        Control btnSignIn;

        readonly Panel pnlWork = new Panel();
        readonly TabControl tabMain = new TabControl();
        readonly TextBox txtSearch = new TextBox();
        readonly ListView lvResults = new ListView();
        readonly Label lblSearchMessage = new Label();
        readonly Label lblMedicine = new Label();
        readonly Label lblMedicineInfo = new Label();
        readonly ComboBox cboLocation = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList };
        readonly Dictionary<string, Control> tiles = new Dictionary<string, Control>();
        readonly Label lblStep = new Label();
        readonly RadioButton rbPatient = new RadioButton();
        readonly RadioButton rbNurse = new RadioButton();
        readonly ComboBox cboRecipient = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList };
        readonly TextBox txtQuantity = new TextBox { Text = "1" };
        readonly TextBox txtCount = new TextBox();
        readonly Label lblDispenseMessage = new Label();
        readonly ListView lvHistory = new ListView();
        Control btnSearch, btnClearSearch, btnStart, btnConfirm, btnCancelDispense, btnRefreshHistory;

        bool signedIn;
        List<Dictionary<string, object>> results = new List<Dictionary<string, object>>();
        List<Dictionary<string, object>> recipients = new List<Dictionary<string, object>>();
        List<Dictionary<string, object>> shownRecipients = new List<Dictionary<string, object>>();
        Dictionary<string, object> medicine;     // the medicine on screen
        Dictionary<string, object> dispense;     // the open dispense, or null
        WitnessForm witness;                     // open while a witness is verifying

        public MainForm(ReleaseUi ui, Options options, Api api)
        {
            this.ui = ui;
            this.options = options;
            this.api = api;
            Font = Look.Body;
            ClientSize = new Size(1100, 760);
            MinimumSize = new Size(1116, 799);
            StartPosition = FormStartPosition.CenterScreen;
            ui.Reg(this, W, "MainForm", "Window", Text = ui.T("PharmacyAssist - Harbor Health Pharmacy"));

            BuildBand();
            BuildLogin();
            BuildWork();
            Controls.Add(pnlWork);
            Controls.Add(pnlLogin);
            Controls.Add(band);
            ui.ApplySwaps();
            ShowLogin();

            if (api != null)
            {
                Shown += delegate { StartPolling(); StartDrift(); txtUser.Focus(); };
                FormClosing += delegate
                {
                    if (poller != null) poller.Stop();
                    if (signedIn) { try { api.Delete("/api/sessions"); } catch (ApiException) { } }
                };
            }
        }

        // ── layout ──────────────────────────────────────────────────────────
        void BuildBand()
        {
            band.Dock = DockStyle.Top;
            band.Height = 56;
            band.BackColor = Look.Teal;
            var title = Look.Text(band, "PharmacyAssist", 16, 12, 260, 32);
            title.Font = Look.Strong;
            title.ForeColor = Color.White;
            lblUser.SetBounds(290, 18, 380, 22);
            lblUser.ForeColor = Color.White;
            ui.Reg(lblUser, W, "lblUser", "Text", "");
            lblStation.SetBounds(680, 18, 260, 22);
            lblStation.ForeColor = Color.White;
            lblStation.Text = "Station: connecting...";
            ui.Reg(lblStation, W, "lblStation", "Text", "");
            band.Controls.Add(lblUser);
            band.Controls.Add(lblStation);
            btnSignOut = ui.Button(W, "btnSignOut", "Sign out", delegate { SignOut(); });
            btnSignOut.SetBounds(980, 12, 104, 32);
            band.Controls.Add(btnSignOut);
        }

        Panel Card(Control parent, string key, string title, string hint, int x)
        {
            var card = new Panel { BorderStyle = BorderStyle.FixedSingle, BackColor = Color.White };
            card.SetBounds(x, 90, 320, 300);
            ui.Reg(card, W, key, "Pane", "");
            var heading = Look.Text(card, ui.T(title), 16, 16, 280, 30);
            heading.Font = Look.Strong;
            if (hint != null) Look.Text(card, ui.T(hint), 16, 60, 280, 80).Font = new Font("Segoe UI", 12f);
            parent.Controls.Add(card);
            return card;
        }

        void BuildLogin()
        {
            pnlLogin.Dock = DockStyle.Fill;
            ui.Reg(pnlLogin, W, "pnlLogin", "Pane", "");
            Look.Text(pnlLogin, ui.T("Sign in to dispense"), 40, 30, 600, 34).Font = Look.Strong;
            Card(pnlLogin, "pnlFingerprint", "Fingerprint", "Place your finger on the reader.", 40);
            Card(pnlLogin, "pnlBadge", "Badge", "Tap your badge on the reader.", 390);
            var password = Card(pnlLogin, "pnlPassword", "User name and password", null, 740);
            ui.Field(password, W, "User name:", txtUser, "txtUser", "Edit", 16, 70, 96, 190, 0);
            txtPassword.UseSystemPasswordChar = true;
            ui.Field(password, W, "Password:", txtPassword, "txtPassword", "Edit", 16, 110, 96, 190, 2);
            btnSignIn = ui.Button(W, "btnSignIn", "Sign in", delegate { SignInWithPassword(); });
            btnSignIn.SetBounds(112, 160, 190, 40);
            btnSignIn.TabIndex = 4;
            password.Controls.Add(btnSignIn);
            lblLoginMessage.SetBounds(40, 410, 1000, 26);
            lblLoginMessage.ForeColor = Look.Error;
            ui.Reg(lblLoginMessage, W, "lblLoginMessage", "Text", "");
            pnlLogin.Controls.Add(lblLoginMessage);
        }

        void BuildWork()
        {
            pnlWork.Dock = DockStyle.Fill;
            ui.Reg(pnlWork, W, "pnlWork", "Pane", "");
            tabMain.Dock = DockStyle.Fill;
            ui.Reg(tabMain, W, "tabMain", "Tab", "");
            var tabDispense = new TabPage(ui.T("Dispense"));
            ui.Reg(tabDispense, W, "tabDispense", "TabItem", null);
            var tabHistory = new TabPage(ui.T("History"));
            ui.Reg(tabHistory, W, "tabHistory", "TabItem", null);
            tabMain.TabPages.Add(tabDispense);
            tabMain.TabPages.Add(tabHistory);
            tabMain.SelectedIndexChanged += delegate { if (tabMain.SelectedIndex == 1) RefreshHistory(); };
            pnlWork.Controls.Add(tabMain);
            BuildSearch(tabDispense);
            BuildLocation(tabDispense);
            BuildDispense(tabDispense);
            BuildHistory(tabHistory);
        }

        void BuildSearch(Control page)
        {
            ui.Field(page, W, "Medicine:", txtSearch, "txtSearch", "Edit", 16, 16, 80, 380, 0);
            btnSearch = ui.Button(W, "btnSearch", "Search", delegate { Search(); });
            btnSearch.SetBounds(484, 14, 90, 30);
            btnClearSearch = ui.Button(W, "btnClearSearch", "Clear", delegate { ClearSearch(); });
            btnClearSearch.SetBounds(580, 14, 90, 30);
            page.Controls.Add(btnSearch);
            page.Controls.Add(btnClearSearch);
            Look.Text(page, ui.T("Or scan the package's barcode."), 16, 48, 654, 20).ForeColor = Color.DimGray;

            lvResults.View = View.Details;
            lvResults.FullRowSelect = true;
            lvResults.HideSelection = false;
            lvResults.MultiSelect = false;
            lvResults.SetBounds(16, 72, 654, 160);
            lvResults.Columns.Add(ui.T("Medicine"), 340);
            lvResults.Columns.Add(ui.T("Schedule"), 90);
            lvResults.Columns.Add(ui.T("On hand"), 90);
            lvResults.Columns.Add(ui.T("Bins"), 110);
            lvResults.SelectedIndexChanged += delegate
            {
                if (lvResults.SelectedIndices.Count == 1) ShowMedicine(results[lvResults.SelectedIndices[0]]);
            };
            ui.Reg(lvResults, W, "lvResults", "List", "");
            page.Controls.Add(lvResults);
            lblSearchMessage.SetBounds(16, 236, 654, 22);
            ui.Reg(lblSearchMessage, W, "lblSearchMessage", "Text", "");
            page.Controls.Add(lblSearchMessage);
        }

        void BuildLocation(Control page)
        {
            var grp = new GroupBox { Text = ui.T("Location") };
            grp.SetBounds(16, 262, 654, 420);
            ui.Reg(grp, W, "grpLocation", "Group", null);
            page.Controls.Add(grp);
            lblMedicine.SetBounds(14, 26, 620, 30);
            lblMedicine.Font = Look.Strong;
            ui.Reg(lblMedicine, W, "lblMedicine", "Text", "");
            lblMedicineInfo.SetBounds(14, 58, 620, 22);
            ui.Reg(lblMedicineInfo, W, "lblMedicineInfo", "Text", "");
            grp.Controls.Add(lblMedicine);
            grp.Controls.Add(lblMedicineInfo);
            ui.Field(grp, W, "Bin:", cboLocation, "cboLocation", "ComboBox", 14, 88, 50, 460, 10);
            cboLocation.SelectedIndexChanged += delegate { UpdateScreen(); };

            string[] keys = { "btnCabinet", "btnSection", "btnDrawer", "btnBin" };
            string[] texts = { "Cabinet", "Section", "Drawer", "Bin" };
            for (int i = 0; i < 4; i++)
            {
                string step = Steps[i];
                var tile = ui.Button(W, keys[i], texts[i], delegate { OpenStep(step); });
                tile.SetBounds(14 + i * 156, 136, 146, 96);
                tile.Font = Look.Tile;
                tile.TabIndex = 20 + i;
                var button = tile as Button;
                if (button != null) { button.UseVisualStyleBackColor = false; button.FlatStyle = FlatStyle.Flat; }
                tiles[step] = tile;
                grp.Controls.Add(tile);
            }
            lblStep.SetBounds(14, 248, 620, 60);
            lblStep.Font = new Font("Segoe UI", 12f);
            ui.Reg(lblStep, W, "lblStep", "Text", "");
            grp.Controls.Add(lblStep);
        }

        void BuildDispense(Control page)
        {
            var grp = new GroupBox { Text = ui.T("Dispense") };
            grp.SetBounds(690, 10, 380, 672);
            ui.Reg(grp, W, "grpDispense", "Group", null);
            page.Controls.Add(grp);
            rbPatient.Text = ui.T("Patient");
            rbPatient.Checked = true;
            rbPatient.SetBounds(16, 28, 100, 26);
            rbPatient.TabIndex = 30;
            ui.Reg(rbPatient, W, "rbPatient", "RadioButton", null);
            rbNurse.Text = ui.T("Nurse");
            rbNurse.SetBounds(130, 28, 100, 26);
            rbNurse.TabIndex = 31;
            ui.Reg(rbNurse, W, "rbNurse", "RadioButton", null);
            rbPatient.CheckedChanged += delegate { FillRecipients(); };
            grp.Controls.Add(rbPatient);
            grp.Controls.Add(rbNurse);
            ui.Field(grp, W, "Recipient:", cboRecipient, "cboRecipient", "ComboBox", 16, 66, 96, 256, 32);
            ui.Field(grp, W, "Quantity:", txtQuantity, "txtQuantity", "Edit", 16, 104, 96, 80, 34);
            btnStart = ui.Button(W, "btnStart", "Start dispense", delegate { StartDispense(); });
            btnStart.SetBounds(16, 146, 348, 46);
            btnStart.Font = Look.Tile;
            btnStart.TabIndex = 36;
            grp.Controls.Add(btnStart);
            ui.Field(grp, W, "Left in bin:", txtCount, "txtCount", "Edit", 16, 214, 96, 80, 37);
            btnConfirm = ui.Button(W, "btnConfirm", "Confirm removal", delegate { ConfirmDispense(); });
            btnConfirm.SetBounds(16, 254, 348, 46);
            btnConfirm.Font = Look.Tile;
            btnConfirm.TabIndex = 39;
            btnCancelDispense = ui.Button(W, "btnCancelDispense", "Cancel dispense", delegate { CancelDispense(""); });
            btnCancelDispense.SetBounds(16, 308, 348, 36);
            btnCancelDispense.TabIndex = 40;
            grp.Controls.Add(btnConfirm);
            grp.Controls.Add(btnCancelDispense);
            lblDispenseMessage.SetBounds(16, 356, 348, 140);
            ui.Reg(lblDispenseMessage, W, "lblDispenseMessage", "Text", "");
            grp.Controls.Add(lblDispenseMessage);
        }

        void BuildHistory(Control page)
        {
            lvHistory.View = View.Details;
            lvHistory.FullRowSelect = true;
            lvHistory.SetBounds(16, 16, 1050, 600);
            foreach (var c in new[] { "No.", "Time", "Medicine", "Qty", "Recipient", "Bin", "By", "Witness", "Status" })
                lvHistory.Columns.Add(ui.T(c), c == "Medicine" ? 260 : c == "Recipient" ? 150 : c == "Time" ? 140 : 80);
            ui.Reg(lvHistory, W, "lvHistory", "List", "");
            page.Controls.Add(lvHistory);
            btnRefreshHistory = ui.Button(W, "btnRefreshHistory", "Refresh", delegate { RefreshHistory(); });
            btnRefreshHistory.SetBounds(16, 628, 120, 32);
            page.Controls.Add(btnRefreshHistory);
        }

        // ── the station ─────────────────────────────────────────────────────
        void StartPolling()
        {
            poller = new StationPoller(api.BaseUrl, options.PollMs, delegate(Action a)
            {
                if (IsHandleCreated && !IsDisposed) BeginInvoke(a);
            });
            poller.OnStatus = StationStatus;
            poller.OnEvent = StationEvent;
            poller.Start();
        }

        void StationStatus(string status)
        {
            lblStation.Text = status == "connected" ? "Station: connected"
                            : status == "offline" ? "Station: cabinet offline" : "Station: server offline";
        }

        void StationEvent(Dictionary<string, object> ev)
        {
            if (witness != null && witness.Visible) { witness.StationEvent(ev); return; }
            string type = Json.Str(ev, "type", "");
            if (type == "identified")
            {
                if (signedIn)
                {
                    lblSearchMessage.Text = "Already signed in. Sign out before another person signs in.";
                    return;
                }
                try { SignedIn(api.Post("/api/sessions", new JObj { { "ticket", Json.Str(ev, "ticket", "") } })); }
                catch (ApiException ex) { lblLoginMessage.Text = ex.Message; }
            }
            else if (type == "identify_failed")
            {
                if (!signedIn) lblLoginMessage.Text = Json.Str(ev, "message", "");
            }
            else if (type == "barcode")
            {
                if (!signedIn) lblLoginMessage.Text = "Sign in before scanning a package.";
                else if (dispense != null) lblSearchMessage.Text = "Finish or cancel the dispense before scanning another package.";
                else FindBarcode(Json.Str(ev, "code", ""), "Scanned");
            }
        }

        // ── sign-in ─────────────────────────────────────────────────────────
        void ShowLogin()
        {
            pnlWork.Visible = false;
            pnlLogin.Visible = true;
            btnSignOut.Visible = false;
            lblUser.Text = "";
            AcceptButton = btnSignIn as IButtonControl;
        }

        void SignInWithPassword()
        {
            try
            {
                SignedIn(api.Post("/api/sessions", new JObj { { "username", txtUser.Text }, { "password", txtPassword.Text } }));
            }
            catch (ApiException ex)
            {
                lblLoginMessage.Text = ex.Message;
                txtPassword.SelectAll();
                txtPassword.Focus();
            }
        }

        void SignedIn(Dictionary<string, object> session)
        {
            api.Token = Json.Str(session, "token", "");
            var user = Json.Obj(session, "user");
            signedIn = true;
            lblUser.Text = "Signed in: " + Json.Str(user, "full_name", "") + " (" + Json.Str(user, "role", "") + ")";
            lblLoginMessage.Text = "";
            txtPassword.Text = "";
            txtUser.Text = "";
            try { recipients = Json.Arr(api.Get("/api/recipients"), "recipients").Cast<Dictionary<string, object>>().ToList(); }
            catch (ApiException ex) { lblDispenseMessage.Text = ex.Message; }
            rbPatient.Checked = true;
            FillRecipients();
            ClearSearch();
            lblDispenseMessage.Text = "";
            tabMain.SelectedIndex = 0;
            pnlLogin.Visible = false;
            pnlWork.Visible = true;
            btnSignOut.Visible = true;
            AcceptButton = btnSearch as IButtonControl;
            txtSearch.Focus();
        }

        void SignOut()
        {
            try { api.Delete("/api/sessions"); }
            catch (ApiException) { }
            api.Token = "";
            signedIn = false;
            dispense = null;
            ClearSearch();
            lblLoginMessage.Text = "";
            ShowLogin();
            txtUser.Focus();
        }

        // ── search ──────────────────────────────────────────────────────────
        void ClearSearch()
        {
            txtSearch.Text = "";
            results = new List<Dictionary<string, object>>();
            lvResults.Items.Clear();
            lblSearchMessage.Text = "";
            medicine = null;
            UpdateScreen();
        }

        void Search()
        {
            string q = txtSearch.Text.Trim();
            if (q.Length >= 8 && q.All(char.IsDigit)) { FindBarcode(q, "Barcode"); return; }
            try
            {
                Show(Json.Arr(api.Get("/api/medicines?q=" + Api.Q(q)), "medicines"));
                lblSearchMessage.Text = results.Count == 0 ? "No medicine matches \"" + q + "\"."
                                      : results.Count == 1 ? "1 medicine found." : results.Count + " medicines found.";
            }
            catch (ApiException ex)
            {
                Show(new object[0]);
                lblSearchMessage.Text = ex.Message;
            }
        }

        void FindBarcode(string code, string how)
        {
            txtSearch.Text = code;
            try
            {
                Show(Json.Arr(api.Get("/api/medicines?barcode=" + Api.Q(code)), "medicines"));
                lblSearchMessage.Text = how + " " + code + ": " + Json.Str(results[0], "display", "");
            }
            catch (ApiException ex)
            {
                Show(new object[0]);
                lblSearchMessage.Text = ex.Message;
            }
        }

        void Show(IEnumerable<object> found)
        {
            results = found.Cast<Dictionary<string, object>>().ToList();
            medicine = null;
            lvResults.Items.Clear();
            foreach (var m in results)
            {
                var item = new ListViewItem(Json.Str(m, "display", ""));
                string schedule = Json.Str(m, "schedule", "");
                item.SubItems.Add(schedule.Length > 0 ? schedule : "-");
                item.SubItems.Add(Json.Str(m, "on_hand", "0"));
                item.SubItems.Add(Json.Arr(m, "locations").Count().ToString(Fmt.Inv));
                lvResults.Items.Add(item);
            }
            if (results.Count == 1) lvResults.Items[0].Selected = true;
            UpdateScreen();
        }

        void ShowMedicine(Dictionary<string, object> m)
        {
            medicine = m;
            string schedule = Json.Str(m, "schedule", "");
            lblMedicine.Text = Json.Str(m, "display", "");
            lblMedicineInfo.Text = "Barcode " + Json.Str(m, "barcode", "") + "  |  "
                                 + (schedule.Length > 0 ? "Schedule " + schedule + ": witness and count needed" : "Not controlled")
                                 + "  |  " + Json.Str(m, "on_hand", "0") + " on hand";
            cboLocation.Items.Clear();
            int pick = -1;
            foreach (var item in Locations(m))
            {
                cboLocation.Items.Add(Json.Str(item, "label", "") + "  (" + Json.Str(item, "on_hand", "0") + " on hand)");
                if (pick < 0 && Json.Int(item, "on_hand", 0) > 0) pick = cboLocation.Items.Count - 1;
            }
            if (cboLocation.Items.Count > 0) cboLocation.SelectedIndex = Math.Max(pick, 0);
            UpdateScreen();
        }

        static List<Dictionary<string, object>> Locations(Dictionary<string, object> m)
        {
            return Json.Arr(m, "locations").Cast<Dictionary<string, object>>().ToList();
        }

        // ── dispensing ──────────────────────────────────────────────────────
        void FillRecipients()
        {
            string kind = rbNurse.Checked ? "Nurse" : "Patient";
            shownRecipients = recipients.Where(r => Json.Str(r, "kind", "") == kind).ToList();
            cboRecipient.Items.Clear();
            foreach (var r in shownRecipients) cboRecipient.Items.Add(Json.Str(r, "display", ""));
            if (cboRecipient.Items.Count > 0) cboRecipient.SelectedIndex = 0;
        }

        void StartDispense()
        {
            if (medicine == null || cboLocation.SelectedIndex < 0) return;
            int quantity;
            if (!int.TryParse(txtQuantity.Text.Trim(), out quantity)) { lblDispenseMessage.Text = "Enter the quantity as a whole number."; return; }
            if (cboRecipient.SelectedIndex < 0) { lblDispenseMessage.Text = "Choose a patient or a nurse."; return; }
            var body = new JObj
            {
                { "medicine_id", Json.Str(medicine, "id", "") },
                { "bin", Json.Str(Locations(medicine)[cboLocation.SelectedIndex], "bin", "") },
                { "recipient_id", Json.Str(shownRecipients[cboRecipient.SelectedIndex], "id", "") },
                { "quantity", quantity },
            };
            try
            {
                dispense = api.Post("/api/dispenses", body);
                lblDispenseMessage.Text = "Dispense " + Json.Str(dispense, "id", "") + " started: " + Json.Str(dispense, "summary", "") + ".";
            }
            catch (ApiException ex)
            {
                lblDispenseMessage.Text = ex.Message;
                return;
            }
            UpdateScreen();
            if (Json.Str(dispense, "status", "") == "awaiting_witness") RunWitness();
        }

        void RunWitness()
        {
            witness = new WitnessForm(ui, api, Json.Str(dispense, "id", ""));
            var result = witness.ShowDialog(this);
            var verified = witness.Result;
            witness.Dispose();
            witness = null;
            if (result == DialogResult.OK && verified != null)
            {
                dispense = verified;
                lblDispenseMessage.Text = "Witnessed by " + Json.Str(verified, "witness", "") + ". " + Json.Str(verified, "summary", "") + ".";
                UpdateScreen();
            }
            else CancelDispense("No witness: ");
        }

        void OpenStep(string step)
        {
            if (dispense == null) return;
            try
            {
                dispense = api.Post("/api/dispenses/" + Json.Str(dispense, "id", "") + "/steps/" + step, null);
                lblDispenseMessage.Text = "";
            }
            catch (ApiException ex) { lblDispenseMessage.Text = ex.Message; }
            UpdateScreen();
        }

        void ConfirmDispense()
        {
            if (dispense == null) return;
            var body = new JObj();
            if (Json.Bool(dispense, "count_required", false))
            {
                int count;
                if (!int.TryParse(txtCount.Text.Trim(), out count)) { lblDispenseMessage.Text = "Count what is left in the bin and enter it."; return; }
                body.Add("count", count);
            }
            try
            {
                var done = api.Post("/api/dispenses/" + Json.Str(dispense, "id", "") + "/confirm", body);
                lblDispenseMessage.Text = "Dispensed " + Json.Str(done, "summary", "") + " (" + Json.Str(done, "id", "") + ")."
                    + (Json.Bool(done, "discrepancy", false) ? " The count differs from the record and was reported." : "");
                dispense = null;
                txtCount.Text = "";
                txtQuantity.Text = "1";
                Reload();
            }
            catch (ApiException ex) { lblDispenseMessage.Text = ex.Message; }
            UpdateScreen();
        }

        void CancelDispense(string why)
        {
            if (dispense == null) return;
            string id = Json.Str(dispense, "id", "");
            try
            {
                api.Post("/api/dispenses/" + id + "/cancel", null);
                lblDispenseMessage.Text = why + "Dispense " + id + " cancelled. The cabinet is locked.";
            }
            catch (ApiException ex) { lblDispenseMessage.Text = ex.Message; }
            dispense = null;
            txtCount.Text = "";
            UpdateScreen();
        }

        // The medicine on screen again, with its new on-hand counts.
        void Reload()
        {
            if (medicine == null) return;
            int index = cboLocation.SelectedIndex;
            try
            {
                var fresh = api.Get("/api/medicines/" + Json.Str(medicine, "id", ""));
                int row = results.IndexOf(medicine);
                if (row >= 0)
                {
                    results[row] = fresh;
                    lvResults.Items[row].SubItems[2].Text = Json.Str(fresh, "on_hand", "0");
                }
                ShowMedicine(fresh);
                if (index >= 0 && index < cboLocation.Items.Count) cboLocation.SelectedIndex = index;
            }
            catch (ApiException ex) { lblSearchMessage.Text = ex.Message; }
        }

        void RefreshHistory()
        {
            if (!signedIn) return;
            try
            {
                lvHistory.Items.Clear();
                foreach (Dictionary<string, object> d in Json.Arr(api.Get("/api/dispenses"), "dispenses"))
                {
                    var item = new ListViewItem(Json.Str(d, "id", ""));
                    item.SubItems.Add(Json.Str(d, "created", ""));
                    item.SubItems.Add(Json.Str(Json.Obj(d, "medicine"), "display", ""));
                    item.SubItems.Add(Json.Str(d, "quantity", ""));
                    item.SubItems.Add(Json.Str(Json.Obj(d, "recipient"), "name", ""));
                    item.SubItems.Add(Json.Str(Json.Obj(d, "location"), "bin", ""));
                    item.SubItems.Add(Json.Str(d, "username", ""));
                    item.SubItems.Add(Json.Str(d, "witness", ""));
                    item.SubItems.Add(Json.Str(d, "status", ""));
                    lvHistory.Items.Add(item);
                }
            }
            catch (ApiException ex) { lblSearchMessage.Text = ex.Message; }
        }

        // ── what is enabled, lit and said ───────────────────────────────────
        void UpdateScreen()
        {
            bool open = dispense != null;
            bool chosen = medicine != null && cboLocation.SelectedIndex >= 0;
            Dictionary<string, object> loc = open ? Json.Obj(dispense, "location")
                                           : chosen ? Locations(medicine)[cboLocation.SelectedIndex] : null;
            var done = open ? Json.Arr(dispense, "steps_done").Cast<string>().ToList() : new List<string>();
            var allowed = open ? Json.Arr(dispense, "allowed_steps").Cast<string>().ToList() : new List<string>();
            for (int i = 0; i < 4; i++)
            {
                string step = Steps[i];
                var tile = tiles[step];
                tile.Text = TileText(step, loc);
                tile.Enabled = allowed.Contains(step);
                tile.BackColor = done.Contains(step) ? Look.Done : allowed.Contains(step) ? Look.Next : Look.Idle;
                tile.ForeColor = done.Contains(step) ? Color.White : Color.Black;
            }
            bool ready = open && Json.Bool(dispense, "ready_to_confirm", false);
            txtSearch.Enabled = btnSearch.Enabled = btnClearSearch.Enabled = lvResults.Enabled = !open;
            cboLocation.Enabled = !open && medicine != null;
            rbPatient.Enabled = rbNurse.Enabled = cboRecipient.Enabled = txtQuantity.Enabled = !open && chosen;
            btnStart.Enabled = !open && chosen;
            txtCount.Enabled = ready && Json.Bool(dispense, "count_required", false);
            btnConfirm.Enabled = ready;
            btnCancelDispense.Enabled = open;
            lblStep.Text = StepText(loc, ready);
            if (medicine == null)
            {
                lblMedicine.Text = "";
                lblMedicineInfo.Text = "";
                cboLocation.Items.Clear();
            }
        }

        static string TileText(string step, Dictionary<string, object> loc)
        {
            if (loc == null) return Cap(step);
            if (step == "cabinet") return "Cabinet " + Json.Str(loc, "cabinet", "");
            if (step == "section") return "Section " + Json.Str(loc, "section", "");
            if (step == "drawer") return "Drawer " + Json.Str(loc, "drawer", "");
            return "Bin " + Json.Int(loc, "bin_number", 0).ToString("00", Fmt.Inv);
        }

        static string Cap(string s) { return char.ToUpperInvariant(s[0]) + s.Substring(1); }

        string StepText(Dictionary<string, object> loc, bool ready)
        {
            if (medicine == null && dispense == null) return "Search for a medicine or scan its barcode.";
            if (dispense == null)
            {
                if (loc != null && Json.Int(loc, "on_hand", 0) == 0) return "This bin is empty. Choose another bin.";
                return "Choose who it is for and how many, then start the dispense.";
            }
            string status = Json.Str(dispense, "status", "");
            if (status == "awaiting_witness") return "Waiting for a witness to verify.";
            string quantity = Json.Str(dispense, "quantity", "");
            if (ready)
                return Json.Bool(dispense, "count_required", false)
                    ? "Take " + quantity + " from the bin, count what is left, enter it and confirm."
                    : "Take " + quantity + " from the bin, then confirm.";
            string next = Json.Str(dispense, "next_step", "");
            string tile = TileText(next, loc);
            if (next == "cabinet") return "Tap " + tile + " to unlock it.";
            if (next == "section") return "Tap " + tile + ". It is lit on the cabinet.";
            if (next == "drawer") return "Tap " + tile + " to open it.";
            return "Tap " + tile + " to open its lid.";
        }

        // ── live drift ──────────────────────────────────────────────────────
        void StartDrift()
        {
            if (options.DriftSeconds <= 0) return;
            driftTimer.Interval = options.DriftSeconds * 1000;
            driftTimer.Tick += delegate
            {
                ui.Drift();
                try { LocatorMap.WriteLive(ui, options, options.DataDir); }
                catch (System.IO.IOException) { }
            };
            driftTimer.Start();
        }
    }

    // ── a witness for a controlled substance ────────────────────────────────
    class WitnessForm : Form
    {
        const string W = "WitnessForm";
        readonly Api api;
        readonly string dispenseId;
        readonly TextBox txtWitnessUser = new TextBox();
        readonly TextBox txtWitnessPassword = new TextBox();
        readonly Label lblWitnessMessage = new Label();
        public Dictionary<string, object> Result;

        public WitnessForm(ReleaseUi ui, Api api, string dispenseId)
        {
            this.api = api;
            this.dispenseId = dispenseId;
            Font = Look.Body;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = MinimizeBox = false;
            ShowInTaskbar = false;
            StartPosition = FormStartPosition.CenterParent;
            ClientSize = new Size(440, 270);
            ui.Reg(this, W, "WitnessForm", "Window", Text = ui.T("Witness required"));
            var prompt = Look.Text(this, ui.T("A second pharmacist must verify this controlled substance. Scan their finger or badge, or sign in below."), 20, 16, 400, 48);
            ui.Reg(prompt, W, "lblWitnessPrompt", "Text", "");
            ui.Field(this, W, "User name:", txtWitnessUser, "txtWitnessUser", "Edit", 20, 76, 100, 300, 0);
            txtWitnessPassword.UseSystemPasswordChar = true;
            ui.Field(this, W, "Password:", txtWitnessPassword, "txtWitnessPassword", "Edit", 20, 114, 100, 300, 2);
            lblWitnessMessage.SetBounds(20, 152, 400, 44);
            lblWitnessMessage.ForeColor = Look.Error;
            ui.Reg(lblWitnessMessage, W, "lblWitnessMessage", "Text", "");
            Controls.Add(lblWitnessMessage);
            var verify = ui.Button(W, "btnWitnessVerify", "Verify", delegate { Verify(new JObj { { "username", txtWitnessUser.Text }, { "password", txtWitnessPassword.Text } }); });
            verify.SetBounds(220, 214, 96, 36);
            verify.TabIndex = 4;
            var cancel = ui.Button(W, "btnWitnessCancel", "Cancel", delegate { DialogResult = DialogResult.Cancel; });
            cancel.SetBounds(324, 214, 96, 36);
            cancel.TabIndex = 5;
            Controls.Add(verify);
            Controls.Add(cancel);
            AcceptButton = verify as IButtonControl;
            CancelButton = cancel as IButtonControl;
            ui.ApplySwaps();
        }

        void Verify(JObj body)
        {
            try
            {
                Result = api.Post("/api/dispenses/" + dispenseId + "/witness", body);
                DialogResult = DialogResult.OK;
            }
            catch (ApiException ex)
            {
                lblWitnessMessage.Text = ex.Message;
                txtWitnessPassword.SelectAll();
            }
        }

        public void StationEvent(Dictionary<string, object> ev)
        {
            string type = Json.Str(ev, "type", "");
            if (type == "identified") Verify(new JObj { { "ticket", Json.Str(ev, "ticket", "") } });
            else if (type == "identify_failed") lblWitnessMessage.Text = Json.Str(ev, "message", "");
            else lblWitnessMessage.Text = "Finish the witness before scanning a package.";
        }
    }
}
