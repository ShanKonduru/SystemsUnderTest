// The station twin's simulator page: press a finger, tap a badge or scan a package, and watch the cabinets.
// Everything here goes through the twin's own HTTP API, the same one tests use.
"use strict";

const $ = (id) => document.getElementById(id);

async function api(path, body) {
  const init = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const response = await fetch(path, init);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || response.statusText);
  return data;
}

function fill(select, items) {
  select.replaceChildren(...items.map((item) => new Option(item.label, item.value)));
}

function say(text) { $("said").textContent = text; }

async function read(device, payload, what) {
  try {
    const event = await api(`/api/devices/${device}`, payload);
    say(`${what} (event ${event.seq})`);
  } catch (error) {
    say(error.message);
  }
}

function el(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children);
  return node;
}

function renderCabinet(cabinet) {
  const box = el("article", `cabinet ${cabinet.door}${cabinet.located ? " located" : ""}`);
  box.dataset.testid = `cabinet-${cabinet.id}`;
  box.append(el("header", "", el("h2", "", cabinet.title), el("span", "door", cabinet.door === "unlocked" ? "Unlocked" : cabinet.located ? "Locked · item here" : "Locked")));
  for (const section of cabinet.sections) {
    const part = el("div", `section${section.lit ? " lit" : ""}${section.located ? " located" : ""}`, el("span", "", `Section ${section.number}`));
    for (const drawer of section.drawers) {
      const row = el("div", `drawer${drawer.open ? " open" : ""}${drawer.located ? " located" : ""}`, el("span", "", `Drawer ${drawer.number}`));
      for (const bin of drawer.bins) {
        const cell = el("div", `bin${bin.label ? "" : " empty"}${bin.open ? " open" : ""}${bin.located ? " located" : ""}`);
        cell.dataset.testid = `bin-${bin.id}`;
        cell.title = `${bin.id}${bin.label ? `: ${bin.label}` : ""}`;
        cell.append(el("small", "", `Bin ${String(bin.number).padStart(2, "0")}`));
        if (bin.label) cell.append(el("b", "", String(bin.count)), el("small", "", bin.label));
        row.append(cell);
      }
      part.append(row);
    }
    box.append(part);
  }
  return box;
}

async function refresh() {
  try {
    const state = await api("/api/state");
    $("cabinets").replaceChildren(...state.cabinets.map(renderCabinet));
    $("log").replaceChildren(...state.log.map((entry) =>
      el("li", "", el("b", "", entry.kind), " ", entry.detail)));
    $("link").textContent = "twin running";
    $("link").className = "pill ok";
  } catch {
    $("link").textContent = "twin not reachable";
    $("link").className = "pill";
  }
}

async function start() {
  const catalog = await api("/api/catalog");
  fill($("finger"), catalog.fingerprints);
  fill($("badge"), catalog.badges);
  fill($("package"), catalog.packages);
  $("place-finger").addEventListener("click", () =>
    read("fingerprint", { template: $("finger").value }, `Finger placed: ${$("finger").value}`));
  $("tap-badge").addEventListener("click", () =>
    read("rfid", { uid: $("badge").value }, `Badge tapped: ${$("badge").value}`));
  $("scan").addEventListener("click", () => {
    const code = $("code").value.trim() || $("package").value;
    $("code").value = "";
    read("barcode", { code }, `Scanned: ${code}`);
  });
  await refresh();
  setInterval(refresh, 500);
}

start();
