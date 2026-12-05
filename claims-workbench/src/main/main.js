"use strict";
/* Harbor Mutual Claims Workbench - the Electron main process: launch options, the record, the windows (the inbox
 * and one window per claim), the native menu and dialogs, live drift, and the IPC the windows call (preload.js). */

const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const { app, BrowserWindow, Menu, dialog, ipcMain } = require("electron");

const options = require("../core/options");
const defects = require("../core/defects");
const { Store } = require("../core/store");
const { Service, WorkbenchError } = require("../core/service");
const { naming } = require("../core/release-core");
const locators = require("../core/locators");
const cli = require("../core/cli");

const ROOT = path.resolve(__dirname, "..", "..");
const RENDERER = path.join(ROOT, "src", "renderer");
const VERSION = require(path.join(ROOT, "package.json")).version;
const SLOW_SCREEN_MS = 12000;

let o;
try {
  o = options.parse(process.argv.slice(1), process.env, ROOT);
} catch (e) {
  process.stderr.write(e.message + "\n");
  app.exit(2);
}

if (o && (o.help || o.selfTest || o.locatorMap)) {
  app.exit(cli.run(o));
  o = null;
}

let store, service, rules, seed;
let generation = 0;
let mainWindow = null;
const claimWindows = new Map();     // claim id -> [windows]
const dirty = new WeakMap();        // claim window -> unsaved estimate

function names() { return naming(rules, o.release, seed, generation); }

function writeLocatorMap() {
  const map = locators.build(o.release, seed, generation);
  const file = path.join(o.data, "locator-map.json");
  fs.writeFileSync(file + ".tmp", JSON.stringify(map, null, 2) + "\n", "utf8");
  fs.renameSync(file + ".tmp", file);
}

function startDrift() {
  if (!o.drift) return;
  setInterval(() => {
    generation++;
    writeLocatorMap();
    store.log("system", "drift", `generation ${generation}`);
    for (const win of BrowserWindow.getAllWindows()) win.webContents.send("wb:drift", generation);
  }, o.drift * 1000);
}

function buildMenu() {
  const n = names();
  const signedIn = !!service.user;
  const send = (command) => () => { if (mainWindow) mainWindow.webContents.send("wb:menu", command); };
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    { label: "&File", submenu: [
      { label: n.text("Export inbox…"), accelerator: "CmdOrCtrl+E", enabled: signedIn, click: send("export") },
      { type: "separator" },
      { label: n.text("Sign out"), enabled: signedIn, click: send("sign-out") },
      { label: n.text("Exit"), click: () => app.quit() },
    ] },
    { label: "&Claims", submenu: [
      { label: n.text("Open selected claim"), accelerator: "CmdOrCtrl+O", enabled: signedIn, click: send("open") },
      { label: n.text("Find"), accelerator: "CmdOrCtrl+F", enabled: signedIn, click: send("find") },
      { label: n.text("Refresh"), accelerator: "F5", enabled: signedIn, click: send("refresh") },
    ] },
    { label: "&Tools", submenu: [
      { label: n.text("Options…"), enabled: signedIn, click: send("options") },
    ] },
    { label: "&Help", submenu: [
      { label: n.text("About Claims Workbench"), accelerator: "F1", click: about },
    ] },
  ]));
}

function about() {
  const n = names();
  dialog.showMessageBox(mainWindow, {
    type: "info", title: n.text("About Claims Workbench"), buttons: ["OK"],
    message: n.text("Harbor Mutual Claims Workbench 1.0"),
    detail: `Version ${VERSION}, UI release ${o.release}\nToday is ${o.today}\nElectron ${process.versions.electron}`,
  });
}

function webPreferences() {
  return { preload: path.join(__dirname, "preload.js"), contextIsolation: true, sandbox: true, nodeIntegration: false };
}

function guard(win) {
  win.webContents.on("will-navigate", (e) => e.preventDefault());
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  win.once("ready-to-show", () => win.show());
}

function createMainWindow() {
  mainWindow = new BrowserWindow({
    width: 1180, height: 760, minWidth: 900, minHeight: 600, show: false, backgroundColor: "#f4f6f9",
    title: names().text("Harbor Mutual Claims Workbench 1.0"), webPreferences: webPreferences(),
  });
  guard(mainWindow);
  mainWindow.loadFile(path.join(RENDERER, "workbench.html"));
  mainWindow.on("closed", () => { mainWindow = null; app.quit(); });
}

function claimsChanged() {
  if (defects.has("inbox_stale")) return;
  if (mainWindow) mainWindow.webContents.send("wb:claims-changed");
}

function openClaim(id) {
  service.opened(id);
  const open = (claimWindows.get(id) || []).filter((w) => !w.isDestroyed());
  if (open.length && !defects.has("duplicate_window")) {
    if (open[0].isMinimized()) open[0].restore();
    open[0].focus();
    return { focused: true };
  }
  const win = new BrowserWindow({
    width: 980, height: 720, minWidth: 760, minHeight: 560, show: false, backgroundColor: "#f4f6f9",
    title: names().text("{claim} - Claim details").replace("{claim}", id), webPreferences: webPreferences(),
  });
  win.setMenu(null);
  guard(win);
  claimWindows.set(id, [...open, win]);
  // An unsaved estimate asks first, in the page (so every driver can answer it), whatever closes the window.
  win.on("close", (e) => {
    if (!dirty.get(win) || !service.settings().confirm_close || !service.user) return;
    e.preventDefault();
    win.webContents.send("wb:confirm-close");
  });
  if (defects.has("note_unlabeled")) {
    win.webContents.on("did-finish-load", () => {
      win.webContents.executeJavaScript(`(function strip() {
        if (!(window.HM && HM.naming && HM.$("note-label"))) { setTimeout(strip, 20); return; }
        const label = HM.$("note-label");
        HM.refs = HM.refs.filter(function (r) { return r[0] !== label; });
        label.removeAttribute("for");
      })()`);
    });
  }
  win.loadFile(path.join(RENDERER, "claim.html"), { query: { id } });
  return { focused: false };
}

function closeClaimWindows() {
  for (const wins of claimWindows.values()) for (const w of wins) if (!w.isDestroyed()) w.destroy();
  claimWindows.clear();
}

const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/* Every IPC call answers a value, or {error} for a refused one. */
function handle(name, fn) {
  ipcMain.handle("wb:" + name, async (event, ...args) => {
    try {
      return await fn(BrowserWindow.fromWebContents(event.sender), ...args);
    } catch (e) {
      if (e instanceof WorkbenchError) return { error: e.message };
      throw e;
    }
  });
}

function registerIpc() {
  handle("config", (win) => ({
    kind: win === mainWindow ? "workbench" : "claim", release: o.release, seed, generation, rules,
    today: o.today, version: VERSION,
  }));
  handle("session", () => service.user);
  handle("signIn", (_w, user, password) => {
    const result = service.signIn(user, password);
    if (result.ok) buildMenu();
    return result;
  });
  handle("signOut", () => {
    closeClaimWindows();
    service.signOut();
    buildMenu();
    if (mainWindow) mainWindow.webContents.send("wb:signed-out");
    return true;
  });
  handle("inbox", (_w, filter) => service.inbox(filter));
  handle("openClaim", (_w, id) => openClaim(id));
  handle("view", (_w, id) => service.view(id));
  handle("checkLine", (_w, id, line) => service.checkLine(id, line));
  handle("preview", (_w, id, lines) => service.preview(id, lines));
  handle("saveEstimate", (win, id, lines) => {
    const view = service.saveEstimate(id, lines);
    dirty.delete(win);
    claimsChanged();
    return view;
  });
  handle("screen", async (_w, id) => {
    service.editableClaim(id);
    await delay(defects.has("slow_screen") ? SLOW_SCREEN_MS : o.latencyMs);
    return service.screen(id);
  });
  for (const action of ["approve", "refer"]) {
    handle(action, (_w, id) => { const view = service[action](id); claimsChanged(); return view; });
  }
  handle("deny", (_w, id, reason, note) => { const view = service.deny(id, reason, note); claimsChanged(); return view; });
  handle("addNote", (_w, id, text) => service.addNote(id, text));
  handle("attach", async (win, id) => {
    service.requireClaim(id);
    const picked = await dialog.showOpenDialog(win, {
      title: "Attach a document", defaultPath: o.attachDir || app.getPath("documents"), properties: ["openFile"],
    });
    if (picked.canceled || !picked.filePaths.length) return { canceled: true };
    const file = picked.filePaths[0];
    return service.attach(id, { name: path.basename(file), size: fs.statSync(file).size });
  });
  handle("exportInbox", async (win, filter) => {
    service.requireUser();
    const saved = await dialog.showSaveDialog(win, {
      title: "Export the inbox", defaultPath: path.join(o.exportDir || app.getPath("documents"), `claims-${o.today}.csv`),
      filters: [{ name: "CSV files", extensions: ["csv"] }],
    });
    if (saved.canceled || !saved.filePath) return { canceled: true };
    const { csv, count } = service.exportCsv(filter, saved.filePath);
    fs.writeFileSync(saved.filePath, csv, "utf8");
    return { count, file: saved.filePath };
  });
  handle("activity", () => { service.requireUser(); return service.activity(); });
  handle("settings", () => service.settings());
  handle("saveSettings", (_w, s) => service.saveSettings(s));
  handle("setDirty", (win, on) => { dirty.set(win, !!on); return true; });
  handle("closeWindow", (win, discard) => {
    if (discard) dirty.delete(win);
    win.close();
    return true;
  });
}

if (o) {
  app.setName("Harbor Mutual Claims Workbench");
  app.commandLine.appendSwitch("force-renderer-accessibility");
  if (!app.commandLine.hasSwitch("user-data-dir")) app.setPath("userData", path.join(o.data, "electron"));
  defects.set(o.defects);
  rules = locators.rules();
  seed = o.releaseSeed != null ? o.releaseSeed : crypto.randomInt(0, 2147483647);
  store = Store.open(o.data, o.today, { reset: o.reset });
  service = new Service(store, { password: o.password });
  store.log("system", "launch", `version ${VERSION}, release ${o.release}, seed ${seed}, drift ${o.drift} s`);
  writeLocatorMap();

  app.whenReady().then(() => {
    app.setAccessibilitySupportEnabled(true);
    registerIpc();
    buildMenu();
    createMainWindow();
    startDrift();
  });
  app.on("window-all-closed", () => app.quit());
}
