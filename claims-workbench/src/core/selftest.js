"use strict";
/* node cli.js --self-test: the rules, the record, the service, every UI release rule and the defects that live in
 * the rules. Exit code 0 = every check passed. CI runs it; it needs no display. */

const fs = require("fs");
const os = require("os");
const path = require("path");
const domain = require("./domain");
const defects = require("./defects");
const locators = require("./locators");
const { Store } = require("./store");
const { Service } = require("./service");
const { naming } = require("./release-core");

const L = (category, description, qty, unit) => ({ category, description, qty: String(qty), unit: String(unit) });

function tempStore() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "workbench-selftest-"));
  return { dir, store: Store.open(dir, "2026-11-03", { clock: () => new Date(2026, 10, 3, 9, 30, 0) }) };
}

function eq(actual, expected, what) {
  const a = JSON.stringify(actual), e = JSON.stringify(expected);
  if (a !== e) throw new Error(`${what}: expected ${e}, got ${a}`);
}

function ok(condition, what) {
  if (!condition) throw new Error(what);
}

function refusal(fn) {
  try { fn(); } catch (e) { return e.message; }
  return null;
}

function withDefects(names, fn) {
  defects.set(names);
  try { return fn(); } finally { defects.set([]); }
}

function clean(claim, raws) {
  return raws.map((r) => { const v = domain.validateLine(r, claim); ok(v.ok, "line refused: " + v.error); return v.line; });
}

function checks() {
  const seedStore = tempStore().store;
  const c = (id) => seedStore.claim(id);
  return [
    ["rounding is half away from zero", () => {
      eq(domain.round2(2.675), 2.68, "2.675");
      eq(domain.round2(-1.005), -1.01, "-1.005");
      eq(domain.money(1234.5), "1,234.50", "money");
    }],
    ["CLM-2001 example: gross 1,910.00, depreciation 240.00, payable 1,170.00", () => {
      const lines = clean(c("CLM-2001"), [L("Parts", "Bumper and tailgate", 1, 1200), L("Labour", "Body shop", 6, 85), L("Rental", "Hire car", 5, 40)]);
      eq(domain.totals(c("CLM-2001"), lines), { gross: 1910, depreciation: 240, net: 1670, deductible: 500, payable: 1170 }, "totals");
    }],
    ["seeded estimates are priced by the rules", () => {
      for (const id of ["CLM-2005", "CLM-2006", "CLM-2008"]) eq(domain.totals(c(id), c(id).lines).payable, c(id).payable, id);
    }],
    ["payable is never below zero and never above the limit", () => {
      eq(domain.totals(c("CLM-2001"), clean(c("CLM-2001"), [L("Labour", "Polish", 1, 100)])).payable, 0, "below deductible");
      eq(domain.totals(c("CLM-2003"), clean(c("CLM-2003"), [L("Other", "Total loss", 1, 99000)])).payable, 18000, "limit");
    }],
    ["line validation and its boundaries", () => {
      const auto = c("CLM-2001"), home = c("CLM-2002");
      ok(domain.validateLine(L("Rental", "Hire", 30, 40), auto).ok, "30 days at 40.00 accepted");
      eq(domain.validateLine(L("Rental", "Hire", 31, 40), auto).field, "qty", "31 days");
      eq(domain.validateLine(L("Rental", "Hire", 3, 40.01), auto).field, "unit", "40.01 a day");
      eq(domain.validateLine(L("Rental", "Hire", 3, 30), home).field, "category", "rental on Home");
      eq(domain.validateLine(L("Parts", "x".repeat(60), 1, 1), auto).ok, true, "60 characters");
      eq(domain.validateLine(L("Parts", "x".repeat(61), 1, 1), auto).field, "description", "61 characters");
      eq(domain.validateLine(L("Parts", "Bolt", 0, 1), auto).field, "qty", "quantity 0");
      eq(domain.validateLine(L("Parts", "Bolt", 1, "1.234"), auto).field, "unit", "three decimals");
      eq(domain.validateLine(L("Parts", "Bolt", 1, "1,000.00"), auto).line.unit, 1000, "thousands separator");
    }],
    ["fraud screen", () => {
      eq(domain.fraudScreen(c("CLM-2001"), []).result, "Clear", "CLM-2001");
      eq(domain.fraudScreen(c("CLM-2003"), []).reasons, ["Loss within 30 days of the policy start"], "CLM-2003");
      eq(domain.fraudScreen(c("CLM-2004"), []).reasons, ["Reported more than 60 days after the loss"], "CLM-2004");
      const big = clean(c("CLM-2001"), [L("Other", "Write-off", 1, 20001)]);
      eq(domain.fraudScreen(c("CLM-2001"), big).reasons, ["Estimate over 80% of the coverage limit"], "limit share");
    }],
    ["authority limits", () => {
      ok(domain.withinAuthority({ authority: 5000 }, 5000), "5,000.00 within 5,000.00");
      ok(!domain.withinAuthority({ authority: 5000 }, 5000.01), "5,000.01 over 5,000.00");
      ok(domain.withinAuthority({ authority: null }, 1e9), "supervisor");
    }],
    ["CSV quotes commas and quotes", () => {
      const csv = domain.toCsv([{ id: "CLM-2002", policyholder: 'Okafor & Sons, LLC "HQ"', payable: 12.5 }]);
      ok(csv.includes('"Okafor & Sons, LLC ""HQ"""'), csv);
      ok(csv.includes(",12.50"), csv);
    }],
    ["the record survives a reload and a reset reseeds it", () => {
      const { dir, store } = tempStore();
      store.claim("CLM-2001").status = "Denied";
      store.log("tester", "claim_denied", "", "CLM-2001");
      eq(Store.open(dir, "2026-11-03").claim("CLM-2001").status, "Denied", "reload");
      eq(Store.open(dir, "2026-11-03", { reset: true }).claim("CLM-2001").status, "Open", "reset");
    }],
    ["sign-in locks after 3 wrong passwords", () => {
      const s = new Service(tempStore().store);
      eq(s.signIn("jlee", "x").error, "Invalid user name or password.", "first");
      s.signIn("jlee", "x");
      ok(s.signIn("jlee", "x").locked, "third locks");
      ok(s.signIn("jlee", "harbor").locked, "right password after the lock");
    }],
    ["estimate, screen, approve within authority", () => {
      const s = new Service(tempStore().store);
      s.signIn("jlee", "harbor");
      const v = s.saveEstimate("CLM-2001", [L("Parts", "Bumper", 1, 1200), L("Labour", "Body shop", 6, 85)]);
      eq([v.claim.status, v.claim.payable], ["In review", 970], "saved");
      eq(v.decision.canApprove, false, "approve needs a screen");
      eq(s.screen("CLM-2001").decision.canApprove, true, "clear screen");
      const done = s.approve("CLM-2001");
      eq([done.claim.status, done.claim.decision.payment_ref], ["Approved", "PAY-2001"], "approved");
    }],
    ["over authority or flagged: refer, and a supervisor approves", () => {
      const s = new Service(tempStore().store);
      s.signIn("jlee", "harbor");
      s.saveEstimate("CLM-2001", [L("Other", "Frame repair", 1, 6000)]);
      const v = s.screen("CLM-2001");
      eq([v.decision.canApprove, v.decision.canRefer], [false, true], "over 5,000.00");
      eq(s.refer("CLM-2001").claim.status, "Referred", "referred");
      s.signOut();
      s.signIn("spatel", "harbor");
      eq(s.approve("CLM-2001").claim.status, "Approved", "supervisor");
    }],
    ["deny needs a reason, and Other needs a note", () => {
      const s = new Service(tempStore().store);
      s.signIn("mchen", "harbor");
      eq(refusal(() => s.deny("CLM-2002", "Other", " ")), "Explain the reason in the note.", "Other without a note");
      eq(refusal(() => s.deny("CLM-2002", "", "")), "Choose a reason.", "no reason");
      eq(s.deny("CLM-2002", "Policy lapsed", "").claim.status, "Denied", "denied");
    }],
    ["every release rule names something that exists", () => {
      const rules = locators.rules();
      const pages = Object.values(locators.WINDOWS).map((f) => fs.readFileSync(path.join(locators.RENDERER, f), "utf8")).join("\n");
      const words = new Set([...Object.values(locators.TITLES), ...locators.MENU.flatMap(([, items]) => items)]);
      for (const m of pages.matchAll(/data-t>([^<]+)</g)) words.add(m[1].trim());
      const labels = new Set([...pages.matchAll(/<label[^>]*>([^<]+)</g)].map((m) => m[1].trim()));
      const ids = new Set([...pages.matchAll(/\bid="([^"]+)"/g)].map((m) => m[1]));
      for (const r of rules.releases) {
        for (const k of Object.keys((rules.text || {})[r] || {})) ok(words.has(k), `${r} text rule "${k}" names no text`);
        for (const k of Object.keys((rules.labels || {})[r] || {})) ok(labels.has(k), `${r} label rule "${k}" names no label`);
        for (const pair of (rules.swaps || {})[r] || []) for (const k of pair) ok(ids.has(k), `${r} swap names no id ${k}`);
        for (const k of Object.keys((rules.elements || {})[r] || {})) ok(ids.has(k), `${r} element rule names no id ${k}`);
      }
      eq(new Set([...ids].map(naming(rules, "v2", 1, 0).id)).size, ids.size, "v2 names are unique");
      for (const id of ids) ok(naming(rules, "v2", 1, 0).id(id) !== id, `v2 renames ${id}`);
    }],
    ["v3 names are random per seed and repeatable with one", () => {
      const rules = locators.rules();
      const a = locators.build("v3", 7, 0), b = locators.build("v3", 7, 0), d = locators.build("v3", 8, 0);
      eq(a, b, "same seed");
      ok(a.windows.claim.elements["line-qty"].id !== d.windows.claim.elements["line-qty"].id, "another seed");
      eq(a.windows.claim.elements["line-qty"].testid, null, "no data-testid in v3");
      ok(naming(rules, "v1", 7, 1).id("line-qty") !== "line-qty", "a drift renames v1");
    }],
    ["locator maps for every release", () => {
      for (const r of ["v1", "v2", "v3", "v4"]) {
        const map = locators.build(r, 1, 0);
        ok(Object.keys(map.windows.claim.elements).length > 60, `${r} claim window`);
      }
      const v4 = locators.build("v4", 1, 0).windows;
      eq(v4.claim.elements["btn-add-line"].uia_control_type, "Hyperlink", "v4 link");
      eq(v4.claim.elements["line-qty"].name, "Qty or days", "v4 label");
      eq(v4.claim.elements["line-qty"].swapped_with, null, "inputs are not swapped, their fields are");
      eq(v4.claim.elements["field-line-qty"].swapped_with, "field-line-unit", "v4 swap");
      eq(locators.build("v1", 1, 0).windows.workbench.title, "Harbor Mutual Claims Workbench 1.0", "v1 title");
    }],
    ["defects in the rules change what they say they change", () => {
      const auto = c("CLM-2001");
      withDefects(["rental_cap_off_by_one"], () => eq(domain.validateLine(L("Rental", "Hire", 30, 40), auto).ok, false, "30 days"));
      withDefects(["export_unquoted"], () => ok(domain.toCsv([{ policyholder: "A, B" }]).includes(",A, B,"), "unquoted"));
      withDefects(["deductible_twice"], () => {
        const s = new Service(tempStore().store);
        s.signIn("jlee", "harbor");
        eq(s.saveEstimate("CLM-2001", [L("Parts", "Bumper", 1, 1200), L("Labour", "Body", 6, 85)]).claim.payable, 470, "payable");
      });
      withDefects(["no_lockout"], () => {
        const s = new Service(tempStore().store);
        for (let i = 0; i < 3; i++) s.signIn("jlee", "x");
        ok(s.signIn("jlee", "harbor").ok, "no lock");
      });
      withDefects(["authority_ignored", "phantom_approve"], () => {
        const { dir, store } = tempStore();
        const s = new Service(store);
        s.signIn("jlee", "harbor");
        s.saveEstimate("CLM-2001", [L("Other", "Frame repair", 1, 6000)]);
        s.screen("CLM-2001");
        eq(s.approve("CLM-2001").claim.status, "Approved", "reported");
        eq(Store.open(dir, "2026-11-03").claim("CLM-2001").status, "In review", "not written");
      });
    }],
  ];
}

function run(out = process.stdout) {
  let failed = 0;
  const list = checks();
  for (const [name, fn] of list) {
    try {
      fn();
      out.write(`PASS  ${name}\n`);
    } catch (e) {
      failed++;
      out.write(`FAIL  ${name}: ${e.message}\n`);
    }
  }
  out.write(failed ? `${failed} of ${list.length} checks failed\n` : `all ${list.length} checks passed\n`);
  return failed ? 1 : 0;
}

module.exports = { run };
