"use strict";
/* The locator map: ground truth for scoring heals. For a release, seed and drift generation it gives every authored
 * element of every window, keyed by its authored (v1) id: what it is called now, its type, its expected accessible
 * name (what UI Automation reports as Name) and whether it was swapped. A framework under test must not use it to heal.
 *
 * It is computed from the authored pages and releases.json with the same naming the windows use (release-core.js). */

const fs = require("fs");
const path = require("path");
const { naming } = require("./release-core");

const ROOT = path.resolve(__dirname, "..", "..");
const RENDERER = path.join(ROOT, "src", "renderer");
const RULES_FILE = path.join(ROOT, "releases.json");
const WINDOWS = { workbench: "workbench.html", claim: "claim.html" };
const TITLES = { workbench: "Harbor Mutual Claims Workbench 1.0", claim: "{claim} - Claim details" };
const MENU = [
  ["File", ["Export inbox…", "Sign out", "Exit"]],
  ["Claims", ["Open selected claim", "Find", "Refresh"]],
  ["Tools", ["Options…"]],
  ["Help", ["About Claims Workbench"]],
];

function rules() {
  return JSON.parse(fs.readFileSync(RULES_FILE, "utf8"));
}

function attributes(text) {
  const attrs = {};
  const re = /([\w:-]+)(?:="([^"]*)")?/g;
  let m;
  while ((m = re.exec(text))) attrs[m[1]] = m[2] == null ? "" : m[2];
  return attrs;
}

function decode(s) {
  return s.replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').trim();
}

/* Every element with an id in an authored page: tag, attributes, its own leading text, and the label for it. */
function catalogue(html) {
  const elements = [];
  const labels = {};
  const re = /<(\w+)\b([^>]*)>([^<]*)/g;
  let m;
  while ((m = re.exec(html))) {
    const tag = m[1].toLowerCase();
    const attrs = attributes(m[2]);
    const text = decode(m[3]);
    if (tag === "label" && attrs.for) labels[attrs.for] = text;
    if (attrs.id) elements.push({ id: attrs.id, tag, attrs, text });
  }
  return { elements, labels };
}

function uiaType(tag, attrs, kind) {
  if (kind === "link") return "Hyperlink";
  if (kind === "button-div") return "Button";
  if (attrs.role === "tab") return "TabItem";
  if (attrs.role === "tablist") return "Tab";
  if (attrs.role === "dialog" || attrs.role === "tabpanel") return "Pane";
  if (attrs.role === "status" || tag === "output") return "StatusBar";      // its text is a child Text element
  if (attrs.role === "toolbar") return "ToolBar";
  if (attrs.role === "alert" || ["h1", "h2", "p"].includes(tag)) return "Text";
  if (tag === "fieldset") return "Group";
  if (tag === "button") return "Button";
  if (tag === "select") return "ComboBox";
  if (tag === "textarea") return "Edit";
  if (tag === "input") return attrs.type === "checkbox" ? "CheckBox" : "Edit";
  if (tag === "table") return "Table";
  if (tag === "progress") return "ProgressBar";
  if (tag === "ul") return "List";
  return null;
}

function build(release, seed, generation) {
  const r = rules();
  const n = naming(r, release, seed, generation || 0);
  const swapped = {};
  n.swaps.forEach(([a, b]) => { swapped[a] = b; swapped[b] = a; });
  const windows = {};
  for (const [win, file] of Object.entries(WINDOWS)) {
    const { elements, labels } = catalogue(fs.readFileSync(path.join(RENDERER, file), "utf8"));
    const map = {};
    for (const el of elements) {
      const kind = n.elements[el.id] || null;
      const tag = kind === "link" ? "a" : kind === "button-div" ? "div" : el.tag;
      const label = labels[el.id] != null ? n.label(labels[el.id]) : null;
      const text = "data-t" in el.attrs ? n.text(el.text) : el.text || null;
      const clickable = ["button", "a"].includes(el.tag) || el.attrs.role === "tab";
      map[el.id] = {
        id: n.id(el.id),
        testid: el.attrs["data-testid"] ? n.testid(el.attrs["data-testid"]) : null,
        tag,
        role: kind === "button-div" ? "button" : el.attrs.role || null,
        uia_control_type: uiaType(el.tag, el.attrs, kind),
        name: label || (clickable ? text : null) || el.attrs["aria-label"] || null,
        text: clickable || ["h1", "h2", "legend", "label"].includes(el.tag) ? text : null,
        swapped_with: swapped[el.id] || null,
      };
    }
    windows[win] = { title: n.text(TITLES[win]), elements: map };
  }
  const menu = {};
  for (const [top, items] of MENU) {
    menu[top] = { name: top, items: Object.fromEntries(items.map((item) => [item, n.text(item)])) };
  }
  return {
    release, scheme: n.scheme, seed, generation: n.generation, description: (r.descriptions || {})[release] || "",
    windows, menu,
    notes: {
      claim_title: "The claim window's title is the template with {claim} replaced by the claim number.",
      rows: "Inbox, estimate, activity and document rows have no ids: find them by their cells' text.",
    },
  };
}

module.exports = { build, catalogue, rules, RENDERER, RULES_FILE, WINDOWS, TITLES, MENU };
