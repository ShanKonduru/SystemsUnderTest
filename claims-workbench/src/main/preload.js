"use strict";
/* The only bridge between a window and the main process: window.wb. Windows run sandboxed, without Node. */

const { contextBridge, ipcRenderer } = require("electron");

const call = (channel) => (...args) => ipcRenderer.invoke("wb:" + channel, ...args);

const CHANNELS = [
  "config", "signIn", "signOut", "session", "inbox", "openClaim", "view", "checkLine", "preview", "saveEstimate",
  "screen", "approve", "refer", "deny", "addNote", "attach", "exportInbox", "activity", "settings", "saveSettings",
  "setDirty", "closeWindow",
];

const api = {};
for (const name of CHANNELS) api[name] = call(name);
const EVENTS = ["drift", "claims-changed", "menu", "signed-out", "confirm-close"];
api.on = (event, handler) => {
  if (!EVENTS.includes(event)) throw new Error("Unknown event " + event);
  ipcRenderer.on("wb:" + event, (_e, ...args) => handler(...args));
};

contextBridge.exposeInMainWorld("wb", api);
