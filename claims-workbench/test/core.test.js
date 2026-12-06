"use strict";
/* Unit tests of the workbench's core (no Electron): rules, record, service, options, release naming, locator map,
 * the CLI and the self-test. npm test runs them with a 95% coverage gate on src/core. */

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const vm = require("node:vm");

const domain = require("../src/core/domain");
const defects = require("../src/core/defects");
const options = require("../src/core/options");
const locators = require("../src/core/locators");
const cli = require("../src/core/cli");
const selftest = require("../src/core/selftest");
const { Store } = require("../src/core/store");
const { Service, WorkbenchError } = require("../src/core/service");
const { naming, token } = require("../src/core/release-core");

const ROOT = path.resolve(__dirname, "..");
const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), "workbench-test-"));
const L = (category, description, qty, unit) => ({ category, description, qty, unit });
const sink = () => { const out = { text: "", write(s) { out.text += s; } }; return out; };

function service(user) {
  const s = new Service(Store.open(tmp(), "2026-11-03"));
  if (user) assert.ok(s.signIn(user, "harbor").ok);
  return s;
}

test.afterEach(() => defects.set([]));

test("the self-test passes", () => {
  const out = sink();
  assert.equal(selftest.run(out), 0, out.text);
  assert.match(out.text, /all \d+ checks passed/);
});

test("the self-test reports a failing check", (t) => {
  t.mock.method(domain, "round2", () => 0);
  const out = sink();
  assert.equal(selftest.run(out), 1);
  assert.match(out.text, /FAIL {2}rounding/);
});

test("line validation refuses every bad field", () => {
  const claim = { product: "Auto" };
  assert.equal(domain.validateLine(L("Nope", "x", 1, 1), claim).field, "category");
  assert.equal(domain.validateLine(L("Parts", " ", 1, 1), claim).field, "description");
  assert.equal(domain.validateLine({ category: "Parts", description: "x" }, claim).field, "qty");
  assert.equal(domain.validateLine(L("Parts", "x", 1, null), claim).field, "unit");
  assert.equal(domain.validateLine(L("Parts", "x", 1000, 1), claim).field, "qty");
  assert.equal(domain.validateLine(L("Parts", "x", 1, 100000.01), claim).field, "unit");
  assert.equal(domain.validateLine({}, claim).field, "category");
});

test("dates", () => {
  assert.equal(domain.isIsoDate("2026-02-29"), false);
  assert.equal(domain.isIsoDate("2026-13-01"), false);
  assert.equal(domain.isIsoDate("2028-02-29"), true);
  assert.equal(domain.days("2026-11-01", "2026-11-03"), 2);
});

test("CSV leaves an empty payable empty", () => {
  const csv = domain.toCsv([{ id: "CLM-1", payable: null }]);
  assert.match(csv.split("\r\n")[1], /^CLM-1,+$/);
});

test("defects: names are checked", () => {
  assert.deepEqual(defects.parse(" no_lockout , slow_screen "), ["no_lockout", "slow_screen"]);
  assert.deepEqual(defects.parse(""), []);
  assert.deepEqual(defects.parse(undefined), []);
  assert.throws(() => defects.parse("nope"), /Unknown defect "nope". Known: deductible_twice/);
});

test("options: defaults, variables, command line and refusals", () => {
  const o = options.parse([], {}, ROOT);
  assert.equal(o.release, "v1");
  assert.equal(o.data, path.join(ROOT, "data"));
  const env = { WORKBENCH_RELEASE: "v2", WORKBENCH_DRIFT_SECONDS: "5", WORKBENCH_PASSWORD: "" };
  const p = options.parse(["electron.exe", ".", "--remote-debugging-port=0", "--release", "v3", "--today=2026-01-31",
    "--release-seed", "7", "--latency-ms", "0", "--password", "pw", "--export-dir", "x", "--defects", "no_lockout",
    "--reset", "--self-test", "--locator-map", "v4", "--out", "map.json"], env, ROOT);
  assert.deepEqual([p.release, p.drift, p.today, p.releaseSeed, p.latencyMs, p.password, p.defects, p.reset, p.selfTest,
    p.locatorMap, p.exportDir], ["v3", 5, "2026-01-31", 7, 0, "pw", ["no_lockout"], true, true, "v4", path.resolve("x")]);
  for (const [args, message] of [
    [["--release", "v9"]], [["--today", "2026-02-30"]], [["--drift", "1"]], [["--drift", "301"]],
    [["--latency-ms", "-1"]], [["--password="]], [["--release-seed", "x"]], [["--data"], /needs a value/],
  ]) assert.throws(() => options.parse(args, {}, ROOT), message || options.OptionsError);
});

test("release naming: authored, renamed, random, drift, texts and labels", () => {
  const rules = locators.rules();
  assert.equal(naming(rules, "v1", 1, 0).id("line-qty"), "line-qty");
  assert.equal(naming(rules, "v2", 1, 0).id("line-qty"), "hmLineQty");
  assert.equal(naming(rules, "v3", 1, 0).id("line-qty"), token(1, 0, "line-qty"));
  assert.equal(naming(rules, "v2", 1, 0).testid("x"), "x");
  assert.equal(naming(rules, "v2", 1, 2).testid("x"), null);
  assert.equal(naming(rules, "v4", 1, 0).label("Quantity"), "Qty or days");
  assert.equal(naming(rules, "v4", 1, 0).label("Nothing"), "Nothing");
  assert.equal(naming(rules, "v2", 1, 0).text("Sign in"), "Log in");
  assert.equal(naming({}, "v1").scheme, "authored");
  assert.deepEqual(naming({}, "v1").swaps, []);
});

test("release-core also loads as a browser script", () => {
  const source = fs.readFileSync(path.join(ROOT, "src", "core", "release-core.js"), "utf8");
  const window = {};
  vm.runInNewContext(source, { self: window });
  assert.equal(window.HMReleaseCore.naming({}, "v1", 1, 0).id("a"), "a");
});

test("locator map: titles, menu and attributes", () => {
  const v2 = locators.build("v2", 3, 0);
  assert.equal(v2.windows.workbench.title, "Claims Workbench 1.1 - Harbor Mutual");
  assert.equal(v2.windows.claim.title, "Claim {claim} - Harbor Mutual");
  assert.equal(v2.menu.File.items["Export inbox…"], "Export queue…");
  const e = v2.windows.workbench.elements;
  assert.deepEqual([e["signin-user"].id, e["signin-user"].name, e["signin-user"].testid],
    ["hmSigninUser", "User name", "signin-user"]);
  assert.equal(e["btn-sign-in"].name, "Log in");
  assert.equal(e["tab-inbox"].uia_control_type, "TabItem");
  assert.equal(e["status-count"].uia_control_type, "StatusBar");
  assert.equal(e["filter-mine"].uia_control_type, "CheckBox");
  assert.equal(e["filter-status"].uia_control_type, "ComboBox");
  assert.equal(e["options-dialog"].uia_control_type, "Pane");
  const c = locators.build("v4", 3, 0).windows.claim.elements;
  assert.deepEqual([c["btn-save-estimate"].tag, c["btn-save-estimate"].role, c["btn-save-estimate"].uia_control_type],
    ["div", "button", "Button"]);
  assert.equal(c["screen-progress"].uia_control_type, "ProgressBar");
  assert.equal(c["notes-list"].uia_control_type, "List");
  assert.equal(c["estimate-table"].uia_control_type, "Table");
  assert.equal(c["sum-description"].uia_control_type, "Edit");
  assert.equal(c["line-form"].uia_control_type, "Group");
  assert.equal(c["claim-tabs"].uia_control_type, "Tab");
  assert.equal(c["panel-summary"].uia_control_type, "Pane");
  assert.equal(locators.catalogue('<b id="x" hidden>a &amp; b</b>').elements[0].text, "a & b");
});

test("CLI: help, self-test, locator map to stdout and to a file, nothing to do", () => {
  let out = sink();
  assert.equal(cli.run({ help: true }, out), 0);
  assert.match(out.text, /--latency-ms/);
  assert.equal(cli.run({ selfTest: true }, sink()), 0);
  out = sink();
  assert.equal(cli.run({ locatorMap: "v3", releaseSeed: null }, out), 0);
  assert.equal(JSON.parse(out.text).release, "v3");
  const file = path.join(tmp(), "map.json");
  assert.equal(cli.run({ locatorMap: "v2", releaseSeed: 4, out: file }, sink()), 0);
  assert.equal(JSON.parse(fs.readFileSync(file, "utf8")).seed, 4);
  assert.equal(cli.run({}, sink()), 2);
});

test("store: an unreadable record is reseeded, the clock defaults to now", () => {
  const dir = tmp();
  fs.writeFileSync(path.join(dir, "workbench.json"), "{ not json");
  const store = Store.open(dir, "2026-11-03");
  assert.equal(store.data.claims.length, 8);
  assert.match(store.now(), /^2026-11-03T\d\d:\d\d:\d\d$/);
  assert.equal(store.claim("CLM-9999"), null);
});

test("service: sign-in refusals and sign-out", () => {
  const s = service();
  assert.equal(s.signIn(" ", "harbor").error, "Enter your user name.");
  assert.equal(s.signIn("nobody", "harbor").error, "Invalid user name or password.");
  assert.ok(s.signIn(" JLEE ", "harbor").ok);
  s.signOut();
  s.signOut();
  assert.equal(s.user, null);
  assert.throws(() => s.inbox(), WorkbenchError);
});

test("service: inbox filters", () => {
  const s = service("jlee");
  assert.equal(s.inbox().length, 8);
  assert.deepEqual(s.inbox({ text: "hmp-1004" }).map((r) => r.id), ["CLM-2004"]);
  assert.equal(s.inbox({ status: "Open", mine: true }).length, 3);
});

test("service: view, preview, opened, settings and activity", () => {
  const s = service("mchen");
  assert.throws(() => s.view("CLM-9"), /There is no claim CLM-9/);
  assert.equal(s.view("CLM-2008").editable, false);
  assert.equal(s.view("CLM-2008").decision.message, "Referred to a claims supervisor.");
  assert.equal(s.view("CLM-2006").decision.message, "This claim is Approved.");
  assert.equal(s.view("CLM-2002").decision.message, "Save an estimate first.");
  assert.equal(s.view("CLM-2005").decision.message, "Run the fraud screen for this estimate.");
  assert.equal(s.preview("CLM-2001", [L("Labour", "Polish", 2, "50")]).gross, 100);
  assert.equal(s.preview("CLM-2001").gross, 0);
  assert.throws(() => s.preview("CLM-2001", [L("Labour", "", 1, 1)]), /Line 1: Enter a description./);
  assert.equal(s.checkLine("CLM-2001", L("Labour", "x", 1, 1)).ok, true);
  s.opened("CLM-2001");
  assert.equal(s.activity()[0].kind, "claim_opened");
  assert.equal(s.saveSettings({ default_status: "Open", mine_only: 1, confirm_close: 0 }).mine_only, true);
  assert.throws(() => s.saveSettings({ default_status: "Closed" }), /Choose a status/);
  assert.deepEqual(s.settings(), { default_status: "Open", mine_only: true, confirm_close: false });
});

test("service: estimate, screen and decision refusals", () => {
  const s = service("jlee");
  assert.throws(() => s.saveEstimate("CLM-2001", []), /Add at least one line/);
  assert.throws(() => s.screen("CLM-2001"), /Save an estimate first/);
  assert.throws(() => s.approve("CLM-2001"), /Save an estimate first/);
  assert.throws(() => s.refer("CLM-2001"), /Save an estimate before referring/);
  assert.throws(() => s.saveEstimate("CLM-2006", [L("Parts", "x", 1, 1)]), /CLM-2006 is Approved; it can't be changed/);
  assert.throws(() => s.deny("CLM-2002", "Not covered", "x".repeat(501)), /longer than 500/);
  s.saveEstimate("CLM-2005", [L("Parts", "Shingles", 1, "100")]);
  assert.equal(s.store.claim("CLM-2005").status, "In review");
  assert.equal(s.activity()[0].detail, "1 line, payable 0.00");
  s.saveEstimate("CLM-2003", [L("Parts", "Stereo", 1, "800")]);
  const flagged = s.screen("CLM-2003");
  assert.equal(flagged.decision.message, "Flagged by the fraud screen: refer or deny.");
  assert.match(s.activity()[0].detail, /^Flagged: Loss within/);
  s.signOut();
  s.signIn("spatel", "harbor");
  assert.equal(s.view("CLM-2003").decision.canApprove, true);
  assert.equal(s.view("CLM-2003").decision.canRefer, false);
  assert.equal(s.view("CLM-2003").user.authority, null);
});

test("service: notes, documents and export", () => {
  const s = service("jlee");
  assert.throws(() => s.addNote("CLM-2001", " "), /Write the note first/);
  assert.throws(() => s.addNote("CLM-2001", "x".repeat(501)), /longer than 500/);
  assert.equal(s.addNote("CLM-2001", " Called. ").claim.notes[0].text, "Called.");
  assert.equal(s.attach("CLM-2001", { name: "a.pdf", size: 3 }).claim.documents[0].name, "a.pdf");
  const { csv, count } = s.exportCsv({ status: "Approved" }, "x.csv");
  assert.equal(count, 1);
  assert.match(csv, /CLM-2006,.*,340\.00\r\n$/);
  assert.equal(s.activity()[0].detail, "1 claim to x.csv");
});
