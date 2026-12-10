// Repo tracker UI: a read-only view of the tracker's HTTP API (search, code graph, history). No build step.
// Every value from the API is put on the page as text (textContent / SVG text), never parsed as HTML.
"use strict";

const view = document.getElementById("view");
const KINDS = ["symbol", "commit", "pull", "issue", "release"];
let REPOS = [];   // [{key, default_branch, ...}]

// ---------------------------------------------------------------------------------------------- helpers
function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

function svg(tag, attrs, ...children) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v); else el.setAttribute(k, v);
  }
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

function route(name, params) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params || {})) if (v !== null && v !== undefined && v !== "") q.set(k, v);
  const s = q.toString();
  return `#/${name}${s ? "?" + s : ""}`;
}
const link = (text, name, params, cls) => h("a", { href: route(name, params), class: cls }, text);

async function api(path, params) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params || {})) if (v !== null && v !== undefined && v !== "") q.set(k, v);
  const res = await fetch(`/${path}${q.toString() ? "?" + q : ""}`);
  let body = null;
  try { body = await res.json(); } catch (_) { /* not JSON */ }
  if (!res.ok) throw new Error((body && body.detail) || `${res.status} ${res.statusText}`);
  return body;
}

const short = (sha) => (sha || "").slice(0, 8);
const when = (t) => (t ? t.replace("T", " ").replace("Z", " UTC") : "");
const repoName = (key) => (key || "").replace(/^[a-z]+:/, "");
const panel = (title, ...body) => h("section", { class: "panel" }, title ? h("h2", {}, title) : null, ...body);
const empty = (text) => h("div", { class: "empty" }, text);
function kv(pairs) {
  return h("dl", { class: "kv" }, pairs.filter(([, v]) => v !== null && v !== undefined && v !== "")
    .map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
}
function list(items, render, none = "None") {
  if (!items || !items.length) return h("div", { class: "muted small" }, none);
  return h("ul", { class: "list" }, items.map((x) => h("li", {}, render(x))));
}
function page(crumbs, title, sub, ...body) {
  view.replaceChildren(h("div", { class: "crumbs" }, crumbs), h("h1", {}, title), sub ? h("div", { class: "sub" }, sub) : null,
    ...body);
  view.focus({ preventScroll: true });
}
const repoCrumb = (repo) => [link("Repositories", ""), " / ", link(repoName(repo), "repo", { repo })];

function hitLink(hit) {
  const repo = hit.repo;
  if (hit.kind === "symbol") return link(hit.title, "symbol", { repo, id: hit.key });
  if (hit.kind === "commit") return link(hit.title, "commit", { repo, sha: hit.key });
  if (hit.kind === "pull") return link(hit.title, "pull", { repo, number: hit.key });
  if (hit.kind === "issue") return link(hit.title, "issue", { repo, number: hit.key });
  return link(hit.title, "release", { repo, tag: hit.title });
}
const symLink = (repo, id, text, at) => link(text || id, "symbol", { repo, id, at });
const fileLink = (repo, path, at) => link(path, "file", { repo, path, at });
const commitLink = (repo, sha, text) => link(text || short(sha), "commit", { repo, sha });

function status(text) { document.getElementById("status").textContent = text || ""; }

// ---------------------------------------------------------------------------------------------- views
async function home() {
  const health = await api("healthz");
  status(`${health.repos} repositories · ${health.database.dialect} · ${health.vectors || "no vectors"}${
    health.syncing ? " · syncing…" : ""}`);
  const cards = REPOS.map((r) => {
    const card = h("section", { class: "panel card" }, h("h2", {}, link(repoName(r.key), "repo", { repo: r.key })),
      h("div", { class: "muted small" }, `${r.key} · ${r.default_branch || "?"} · ${r.events} events`));
    api("graph/stats", { repo: r.key }).then((s) => {
      const syms = Object.entries(s.symbols).map(([k, n]) => `${n} ${k}s`).join(", ");
      const langs = Object.entries(s.files).filter(([k]) => k !== "other").sort((a, b) => b[1] - a[1])
        .slice(0, 4).map(([k, n]) => `${k} ${n}`).join(" · ");
      card.append(h("div", { class: "small" }, syms), h("div", { class: "muted small" }, langs || "no parsed files"));
    }).catch(() => card.append(h("div", { class: "muted small" }, "no code graph yet")));
    if (r.last_error) card.append(h("div", { class: "small error", style: "padding:6px 0;text-align:left" }, r.last_error));
    return card;
  });
  page("", "Repositories", "Pick a repository, or search across all of them from the box above.",
    h("div", { class: "grid" }, cards));
}

async function search(p) {
  const kinds = (p.kind || "").split(",").filter(Boolean);
  const form = h("form", { class: "filters", onsubmit: (e) => {
    e.preventDefault();
    const picked = KINDS.filter((k) => form.querySelector(`[name=k-${k}]`).checked);
    location.hash = route("search", { q: p.q, repo: p.repo, kind: picked.length === KINDS.length ? "" : picked.join(",") });
  } }, KINDS.map((k) => h("label", {}, h("input", { type: "checkbox", name: `k-${k}`, checked: !kinds.length || kinds.includes(k),
    onchange: () => form.requestSubmit() }), k)));
  if (!p.q) { page(link("Repositories", ""), "Search", "Type what you are looking for above.", form); return; }
  const res = await api("search", { q: p.q, repo: p.repo, kind: p.kind, limit: 50 });
  const top = res.hits.length ? res.hits[0].score : 1;
  page(link("Repositories", ""), `“${p.q}”`, `${res.hits.length} results${p.repo ? " in " + repoName(p.repo) : ""} · model ${res.model}`,
    form, panel(null, list(res.hits, (x) => h("div", {},
      h("div", { class: "row" }, h("span", { class: "score" }, x.score.toFixed(2)),
        h("span", { class: `chip kind-${x.kind}` }, x.kind), h("span", { class: "grow" }, hitLink(x))),
      h("div", { class: "row small muted" }, h("span", { class: "score" }), h("span", { class: "grow mono" },
        `${repoName(x.repo)} · ${x.kind === "commit" ? short(x.ref) : x.ref}`)),
      h("div", { class: "bar", style: `width:${Math.max(2, (x.score / (top || 1)) * 100)}%` })),
    "Nothing found. Search matches words in names, code, messages and titles.")));
}

async function repo(p) {
  const stats = await api("graph/stats", { repo: p.repo });
  const nameForm = h("form", { class: "filters", onsubmit: (e) => {
    e.preventDefault(); location.hash = route("find", { repo: p.repo, q: nameForm.q.value, kind: nameForm.kind.value });
  } }, h("input", { name: "q", placeholder: "Symbol name, * as a wildcard", required: true }),
  h("select", { name: "kind" }, h("option", { value: "" }, "any kind"), ["function", "method", "class", "test"]
    .map((k) => h("option", { value: k }, k))), h("button", { type: "submit" }, "Find"));
  const searchForm = h("form", { class: "filters", onsubmit: (e) => {
    e.preventDefault(); location.hash = route("search", { repo: p.repo, q: searchForm.q.value });
  } }, h("input", { name: "q", placeholder: "Describe it: behaviour, error, concept", required: true }),
  h("button", { type: "submit" }, "Search"));
  const changeForm = h("form", { class: "filters", onsubmit: (e) => {
    e.preventDefault(); location.hash = route("changes", { repo: p.repo, from: changeForm.from.value, to: changeForm.to.value });
  } }, h("input", { name: "from", placeholder: "from: tag, branch or sha", required: true }),
  h("input", { name: "to", placeholder: "to (default: tip)" }), h("button", { type: "submit" }, "Compare"));
  const issueForm = h("form", { class: "filters", onsubmit: (e) => {
    e.preventDefault(); location.hash = route("issue", { repo: p.repo, number: issueForm.n.value });
  } }, h("input", { name: "n", type: "number", min: 1, placeholder: "issue #", required: true }),
  h("button", { type: "submit" }, "Open issue"));
  const bars = (obj) => list(Object.entries(obj).sort((a, b) => b[1] - a[1]), ([k, n]) =>
    h("div", { class: "row" }, h("span", { class: "grow" }, k), h("span", { class: "muted" }, n)));
  page(link("Repositories", ""), repoName(p.repo), `${p.repo} · revision ${stats.rev} of ${stats.revisions} · tip ${
    short(stats.sha)} · ${when(stats.committed_at)}`,
    h("div", { class: "cols" }, h("div", {},
      panel("Search this repository", searchForm), panel("Find a symbol by name", nameForm),
      panel("What changed between two points", changeForm), panel("An issue and its suspects", issueForm)),
    h("div", {}, panel("Symbols", bars(stats.symbols)), panel("Files by language", bars(stats.files)),
      panel("References", bars(stats.refs)))));
}

async function find(p) {
  const res = await api("graph/symbols", { repo: p.repo, q: p.q, kind: p.kind, at: p.at, limit: 200 });
  page(repoCrumb(p.repo), `Symbols matching “${p.q}”`, `${res.symbols.length} found`,
    panel(null, list(res.symbols, (s) => h("div", { class: "row" }, h("span", { class: "chip" }, s.kind),
      h("span", { class: "grow" }, symLink(p.repo, s.id, s.qualname, p.at)),
      h("span", { class: "muted small mono" }, `${s.path}:${s.line_start}`)), "No symbol has that name.")));
}

function callGraph(p, s) {
  // three columns: callers -> symbol -> callees, tests underneath
  const MAX = 14, W = 250, H = 34, GAP = 10, COLX = [10, 330, 650], TOTAL_W = COLX[2] + W + 10;
  const callers = s.callers.slice(0, MAX);
  const callees = s.callees.slice(0, MAX);
  const tests = s.tests.slice(0, 8);
  const rows = Math.max(callers.length, callees.length, 1);
  const colH = rows * (H + GAP);
  const top = 28, centerY = top + colH / 2 - H / 2;
  const testsTop = top + colH + 40;
  const height = testsTop + (tests.length ? Math.ceil(tests.length / 3) * (H + GAP) + 24 : 0);
  const g = svg("svg", { width: TOTAL_W, height, viewBox: `0 0 ${TOTAL_W} ${height}`, role: "img",
    "aria-label": `Call graph of ${s.qualname}` });
  const yOf = (i, n) => top + (colH - n * (H + GAP)) / 2 + i * (H + GAP);
  const fit = (t, n = 34) => (t.length > n ? "…" + t.slice(t.length - n + 1) : t);

  function node(x, y, label, meta, cls, target, title) {
    const grp = svg("g", { class: `node ${cls}${target ? " link" : ""}`, transform: `translate(${x},${y})`,
      tabindex: target ? 0 : null, role: target ? "link" : null },
    svg("title", {}, title || label), svg("rect", { width: W, height: H, rx: 6 }),
    svg("text", { x: 10, y: meta ? 14 : 21 }, fit(label)), meta ? svg("text", { x: 10, y: 27, class: "meta" }, fit(meta, 40)) : null);
    if (target) {
      grp.addEventListener("click", () => { location.hash = target; });
      grp.addEventListener("keydown", (e) => { if (e.key === "Enter") location.hash = target; });
    }
    return grp;
  }
  const edge = (x1, y1, x2, y2) => svg("path", { class: "edge",
    d: `M${x1},${y1} C${(x1 + x2) / 2},${y1} ${(x1 + x2) / 2},${y2} ${x2},${y2}` });

  g.append(svg("text", { x: COLX[0], y: 14, class: "colhead" }, `callers (${s.callers.length})`),
    svg("text", { x: COLX[2], y: 14, class: "colhead" }, `callees (${s.callees.length})`));
  const cy = centerY + H / 2;
  callers.forEach((c, i) => {
    const y = yOf(i, callers.length);
    g.append(edge(COLX[0] + W, y + H / 2, COLX[1], cy));
    const known = c.kind !== "file" && c.kind !== "unknown";
    g.append(node(COLX[0], y, c.qualname || c.id, `${c.confidence} · ${c.path}`, known ? "" : "ext",
      known ? route("symbol", { repo: p.repo, id: c.id, at: p.at }) : route("file", { repo: p.repo, path: c.path, at: p.at }), c.id));
  });
  callees.forEach((c, i) => {
    const y = yOf(i, callees.length);
    g.append(edge(COLX[1] + W, cy, COLX[2], y + H / 2));
    const target = c.symbols.length === 1 ? route("symbol", { repo: p.repo, id: c.symbols[0], at: p.at }) : null;
    const meta = c.symbols.length === 1 ? `${c.confidence} · ${c.symbols[0].split("::")[0]}` :
      c.symbols.length ? `${c.confidence} · ${c.symbols.length} candidates` : c.confidence;
    g.append(node(COLX[2], y, c.name, meta, target ? "" : "ext", target, c.symbols.join("\n") || c.name));
  });
  g.append(node(COLX[1], centerY, s.qualname, `${s.kind} · ${s.path}:${s.line_start}`, "center", null, s.id));
  if (tests.length) {
    g.append(svg("text", { x: COLX[0], y: testsTop - 10, class: "colhead" }, `tests reaching it (${s.tests.length})`));
    tests.forEach((t, i) => {
      const x = COLX[i % 3], y = testsTop + Math.floor(i / 3) * (H + GAP);
      g.append(node(x, y, t.qualname || t.id, `depth ${t.depth} · ${t.path}`, "test",
        route("symbol", { repo: p.repo, id: t.id, at: p.at }), t.id));
    });
  }
  const more = [];
  if (s.callers.length > MAX) more.push(`${s.callers.length - MAX} more callers`);
  if (s.callees.length > MAX) more.push(`${s.callees.length - MAX} more callees`);
  if (s.tests.length > 8) more.push(`${s.tests.length - 8} more tests`);
  return h("div", {}, h("div", { class: "graph" }, g),
    h("div", { class: "legend" }, "Click a box to follow it. Dashed: a file-level call, or a callee outside the graph or with several candidates.",
      more.length ? ` Not drawn: ${more.join(", ")} (listed below).` : ""));
}

function sourceBlock(text, first) {
  return h("pre", { class: "src" }, text.split("\n").map((line, i) =>
    h("span", { class: "l", "data-n": String(first + i) }, line || " ")));
}

async function symbol(p) {
  const [s, src] = await Promise.all([api("graph/symbol", { repo: p.repo, id: p.id, at: p.at }),
    api("graph/source", { repo: p.repo, id: p.id, at: p.at }).catch(() => null)]);
  page([...repoCrumb(p.repo), " / ", fileLink(p.repo, s.path, p.at)], s.qualname,
    `${s.kind} · ${s.path}:${s.line_start}-${s.line_end} · revision ${s.rev}${p.at ? " (at " + p.at + ")" : ""}`,
    panel("Call graph", callGraph(p, s)),
    h("div", { class: "cols" }, h("div", {},
      panel("Source", src ? sourceBlock(src.text, src.line_start) : empty("Source not available")),
      panel("Callers", list(s.callers, (c) => h("div", { class: "row" },
        h("span", { class: "grow" }, c.kind === "file" ? fileLink(p.repo, c.path, p.at) : symLink(p.repo, c.id, c.id, p.at)),
        h("span", { class: "chip" }, c.confidence))))),
    h("div", {},
      panel("About", kv([["Owners", (s.owners || []).join(", ") || "none listed"],
        ["Introduced", s.introduced ? h("span", {}, commitLink(p.repo, s.introduced.sha), " ", s.introduced.subject) : null],
        ["Id", h("span", { class: "mono" }, s.id)]])),
      panel("Callees", list(s.callees, (c) => h("div", { class: "row" }, h("span", { class: "grow" },
        c.symbols.length ? c.symbols.map((id, i) => [i ? ", " : "", symLink(p.repo, id, id.split("::")[1] || id, p.at)]) : c.name),
      h("span", { class: "chip" }, c.confidence)))),
      panel("Tests", list(s.tests, (t) => h("div", { class: "row" }, h("span", { class: "grow" }, symLink(p.repo, t.id, t.id, p.at)),
        h("span", { class: "muted small" }, `depth ${t.depth}`)), "No test reaches it.")),
      panel("History", history(p.repo, s.history)))));
}

function history(repo, rows) {
  return list(rows, (c) => h("div", {}, h("div", { class: "row" }, commitLink(repo, c.sha),
    h("span", { class: `small tag-${c.change}` }, c.change), h("span", { class: "grow" }, c.subject || "")),
  h("div", { class: "muted small" }, when(c.committed_at), c.branch ? ` · ${c.branch}` : "",
    (c.pulls || []).length ? [" · PR ", c.pulls.map((n, i) => [i ? ", " : "", link(`#${n}`, "pull", { repo, number: n })])] : "")),
  "No recorded change.");
}

async function file(p) {
  const f = await api("graph/file", { repo: p.repo, path: p.path, at: p.at });
  page(repoCrumb(p.repo), f.path, `${f.lang || "not parsed"}${f.namespace ? " · " + f.namespace : ""} · revision ${f.rev}`,
    h("div", { class: "cols" }, h("div", {},
      panel(`Symbols (${f.symbols.length})`, list(f.symbols, (s) => h("div", { class: "row" }, h("span", { class: "chip" }, s.kind),
        h("span", { class: "grow" }, symLink(p.repo, s.id, s.qualname, p.at)), h("span", { class: "muted small" }, `line ${s.line_start}`)))),
      panel("History", history(p.repo, f.history))),
    h("div", {},
      panel("About", kv([["Owners", (f.owners || []).join(", ") || "none listed"], ["Blob", h("span", { class: "mono" }, short(f.blob))]])),
      panel("Imports", list(f.imports, (i) => h("div", {}, h("span", { class: "mono" }, i.target),
        i.files.length ? h("div", { class: "small" }, i.files.map((x, n) => [n ? ", " : "", fileLink(p.repo, x, p.at)])) :
          h("div", { class: "muted small" }, "outside the repository")))),
      panel("Imported by", list(f.importers, (x) => fileLink(p.repo, x, p.at), "Nothing imports it.")))));
}

async function commit(p) {
  const c = await api("graph/commit", { repo: p.repo, sha: p.sha });
  page(repoCrumb(p.repo), c.subject || c.sha, `${c.sha} · ${c.author || ""} · ${when(c.committed_at)}${c.branch ? " · " + c.branch : ""}`,
    h("div", { class: "cols" }, h("div", {},
      panel("Message", h("pre", { class: "src" }, c.message || c.subject || "")),
      panel(`Files (${c.files.length})`, list(c.files, (f) => h("div", { class: "row" }, h("span", { class: "chip" }, f.status),
        h("span", { class: "grow" }, f.status === "D" ? f.path : fileLink(p.repo, f.path)), f.old_path ? h("span", { class: "muted small" }, `from ${f.old_path}`) : null)))),
    h("div", {},
      panel("Links", kv([["Parents", c.parents.map((x, i) => [i ? ", " : "", commitLink(p.repo, x)])],
        ["Merge", c.merge ? "yes" : "no"],
        ["Pull requests", c.pulls.length ? c.pulls.map((n, i) => [i ? ", " : "", link(`#${n}`, "pull", { repo: p.repo, number: n })]) : "none"],
        ["Fixes", c.fixes.length ? c.fixes.map((n, i) => [i ? ", " : "", link(`#${n}`, "issue", { repo: p.repo, number: n })]) : "none"],
        ["Released in", c.released_in ? link(c.released_in.tag, "release", { repo: p.repo, tag: c.released_in.tag }) : "not yet"]])),
      panel(`Symbols changed (${c.symbols.length})`, list(c.symbols, (s) => h("div", { class: "row" },
        h("span", { class: `small tag-${s.change}` }, s.change), h("span", { class: "grow" }, s.change === "removed" ? s.symbol :
          symLink(p.repo, s.symbol, s.symbol))), "Not on the default branch, or no parsed code changed.")))));
}

const briefList = (repo, commits) => list(commits, (c) => h("div", { class: "row" }, commitLink(repo, c.sha),
  h("span", { class: "grow" }, c.subject || ""), h("span", { class: "muted small" }, when(c.committed_at))));

async function pull(p) {
  const pr = await api("graph/pull", { repo: p.repo, number: p.number });
  page(repoCrumb(p.repo), `#${pr.number} ${pr.title}`, `${pr.state} · ${pr.author || ""} · ${pr.head_ref || ""} → ${pr.base_ref || ""}`,
    h("div", { class: "cols" }, h("div", {}, panel(`Commits (${pr.commits.length})`, briefList(p.repo, pr.commits)),
      panel(`Files (${pr.files.length})`, list(pr.files, (x) => fileLink(p.repo, x)))),
    h("div", {}, panel("About", kv([["Labels", (pr.labels || []).join(", ") || "none"], ["Created", when(pr.created_at)],
      ["Merged", when(pr.merged_at) || "no"], ["Fixes", pr.fixes.length ? pr.fixes.map((n, i) => [i ? ", " : "",
        link(`#${n}`, "issue", { repo: p.repo, number: n })]) : "none"],
      ["On the host", pr.url ? h("a", { href: pr.url, target: "_blank", rel: "noopener noreferrer" }, "open") : null]])))));
}

async function issue(p) {
  const [it, sus] = await Promise.all([api("graph/issue", { repo: p.repo, number: p.number }),
    api("graph/suspects", { repo: p.repo, number: p.number, limit: 15 }).catch(() => null)]);
  page(repoCrumb(p.repo), `#${it.number} ${it.title}`, `${it.state}${it.defect ? " · defect" : ""} · ${it.author || ""} · ${when(it.created_at)}`,
    h("div", { class: "cols" }, h("div", {},
      panel("Suspects: the code it is most likely about", sus ? [h("div", { class: "muted small", style: "margin-bottom:8px" },
        `Ranked at revision ${sus.rev} (${sus.why_this_revision}).`),
      list(sus.suspects, (s) => h("div", {}, h("div", { class: "row" }, h("span", { class: "score" }, s.score.toFixed(1)),
        h("span", { class: "chip" }, s.kind), h("span", { class: "grow" }, symLink(p.repo, s.id, s.qualname))),
      h("div", { class: "muted small", style: "margin-left:54px" }, s.reasons.join(" · "))), "No suspect.")] :
        empty("No suspects available."))),
    h("div", {}, panel("About", kv([["Labels", (it.labels || []).join(", ") || "none"],
      ["Fixed by", [...it.fixed_by.commits.map((x) => commitLink(p.repo, x)), ...it.fixed_by.pulls.map((n) =>
        link(`PR #${n}`, "pull", { repo: p.repo, number: n }))].flatMap((x, i) => (i ? [", ", x] : [x])).concat(
        it.fixed_by.commits.length + it.fixed_by.pulls.length ? [] : ["nothing yet"])],
      ["On the host", it.url ? h("a", { href: it.url, target: "_blank", rel: "noopener noreferrer" }, "open") : null]])),
    panel("Symbols its fixes changed", list(it.symbols_changed, (x) => symLink(p.repo, x, x), "None recorded.")))));
}

async function release(p) {
  const r = await api("graph/release", { repo: p.repo, tag: p.tag });
  page(repoCrumb(p.repo), r.name || r.tag, `${r.tag} · ${when(r.published_at)}${r.previous ? " · since " + r.previous : ""}`,
    h("div", { class: "cols" }, panel(`Commits (${r.commits.length})`, briefList(p.repo, r.commits)),
      h("div", {}, panel("Links", kv([["Pull requests", r.pulls.length ? r.pulls.map((n, i) => [i ? ", " : "",
        link(`#${n}`, "pull", { repo: p.repo, number: n })]) : "none"], ["Fixes", r.fixes.length ? r.fixes.map((n, i) =>
        [i ? ", " : "", link(`#${n}`, "issue", { repo: p.repo, number: n })]) : "none"],
      ["Compare", r.previous ? link(`${r.previous} → ${r.tag}`, "changes", { repo: p.repo, from: r.previous, to: r.tag }) : null]])))));
}

async function changes(p) {
  const c = await api("graph/changes", { repo: p.repo, from: p.from, to: p.to });
  const group = (title, obj, render) => panel(title, ["added", "modified", "removed"].map((k) => obj[k].length ?
    h("div", { style: "margin-bottom:10px" }, h("div", { class: `small tag-${k}` }, `${k} (${obj[k].length})`),
      list(obj[k].slice(0, 300), (x) => render(x, k))) : null));
  page(repoCrumb(p.repo), `${p.from} → ${p.to || "tip"}`, `revision ${c.from.rev} → ${c.to.rev} · ${c.commits.length} commits${
    c.pulls.length ? " · " + c.pulls.length + " pull requests" : ""}`,
    h("div", { class: "cols" }, h("div", {},
      group("Symbols", c.symbols, (x, k) => (k === "removed" ? h("span", { class: "mono" }, x) : symLink(p.repo, x, x, p.to))),
      group("Files", c.files, (x, k) => (k === "removed" ? h("span", { class: "mono" }, x) : fileLink(p.repo, x, p.to)))),
    h("div", {}, panel("Commits", list(c.commits, (x) => h("div", { class: "row" }, commitLink(p.repo, x.sha),
      h("span", { class: "grow" }, x.subject || "")))),
    panel("Pull requests", list(c.pulls, (n) => link(`#${n}`, "pull", { repo: p.repo, number: n }))))));
}

// ---------------------------------------------------------------------------------------------- router
const VIEWS = { "": home, search, repo, find, symbol, file, commit, pull, issue, release, changes };

async function render() {
  const raw = location.hash.replace(/^#\/?/, "");
  const [name, query] = raw.split("?");
  const params = Object.fromEntries(new URLSearchParams(query || ""));
  const fn = VIEWS[name];
  document.getElementById("topq").value = name === "search" ? params.q || "" : "";
  document.getElementById("toprepo").value = params.repo && REPOS.some((r) => r.key === params.repo) ? params.repo : "";
  if (!fn) { page(link("Repositories", ""), "Not found", "", empty("There is no such page.")); return; }
  view.replaceChildren(empty("Loading…"));
  try {
    await fn(params);
    document.title = `${document.querySelector("h1")?.textContent || "Repo tracker"} · Repo tracker`;
  } catch (err) {
    page(link("Repositories", ""), "Could not load this", "", h("div", { class: "error" }, err.message));
  }
}

document.getElementById("topsearch").addEventListener("submit", (e) => {
  e.preventDefault();
  const q = document.getElementById("topq").value.trim();
  if (q) location.hash = route("search", { q, repo: document.getElementById("toprepo").value });
});
window.addEventListener("hashchange", render);

(async () => {
  try {
    REPOS = (await api("repos")).repos;
    const sel = document.getElementById("toprepo");
    REPOS.forEach((r) => sel.append(h("option", { value: r.key }, repoName(r.key))));
  } catch (err) { status(`tracker not reachable: ${err.message}`); }
  render();
})();
