/* Screen helpers for the WebdriverIO suite. They locate by element id, as a recorded Selenium-style suite would: the
 * suite passes on v1 and stops at the first locator on v2-v4. */
import fs from "node:fs";
import path from "node:path";
import { browser, $, $$, expect } from "@wdio/globals";
import { RUN_DIR } from "./wdio.conf.mjs";

export const EXPORT_DIR = path.join(RUN_DIR, "export");
export const SCREEN_TIMEOUT = 8_000;   // the fraud screen takes --latency-ms (300 here); 12 s is a defect

export const catches = (...defects) => defects.map((d) => " @catches:" + d).join("");

export function record() {
  return JSON.parse(fs.readFileSync(path.join(RUN_DIR, "data", "workbench.json"), "utf8"));
}

export function claimRecord(id) {
  return record().claims.find((c) => c.id === id);
}

/* Back to the sign-in screen with no claim windows open. Each spec file runs in its own session, so its own app on
 * fresh seed data (--reset); the tests in one file share that app and each works on claims of its own.
 * (browser.reloadSession() would relaunch the app, but the service's main-process bridge doesn't reconnect.) */
export async function startClean() {
  await mainWindow();
  if (await $("#btn-sign-out").isDisplayed()) await $("#btn-sign-out").click();
  await $("#signin-user").waitForDisplayed();
  await browser.waitUntil(async () => (await browser.getWindowHandles()).length === 1);
  await $("#signin-user").clearValue();
}

export async function signIn(user = "jlee", password = "harbor") {
  await $("#signin-user").setValue(user);
  await $("#signin-password").setValue(password);
  await $("#btn-sign-in").click();
}

export async function signedIn(user = "jlee") {
  await signIn(user);
  await $("#inbox-table").waitForDisplayed();
}

export function row(id) {
  return $(`//tbody[@id="inbox-rows"]/tr[td[1][normalize-space()="${id}"]]`);
}

export async function mainWindow() {
  const handles = await browser.getWindowHandles();
  await browser.switchToWindow(handles[0]);
}

/* Opens a claim by double-clicking its row and switches to its window. */
export async function openClaim(id) {
  const before = await browser.getWindowHandles();
  await row(id).doubleClick();
  await browser.waitUntil(async () => (await browser.getWindowHandles()).length > before.length,
    { timeoutMsg: `no window for ${id}` });
  const handle = (await browser.getWindowHandles()).find((h) => !before.includes(h));
  await browser.switchToWindow(handle);
  await expect($("#claim-heading")).toHaveText(expect.stringContaining(id));
}

export async function tab(name) {
  await $("#tab-" + name).click();
}

export async function addLine({ category, description, qty, unit }) {
  await $("#line-category").selectByVisibleText(category);
  await $("#line-description").setValue(description);
  await $("#line-qty").setValue(String(qty));
  await $("#line-unit").setValue(String(unit));
  await $("#btn-add-line").click();
}

export async function saveEstimate(lines) {
  await tab("estimate");
  for (const line of lines) {
    await addLine(line);
    await expect($("#line-error")).toHaveText("");
  }
  await $("#btn-save-estimate").click();
  await expect($("#estimate-message")).toHaveText("Estimate saved.");
}

export async function runScreen(expected) {
  await tab("decision");
  await $("#btn-run-screen").click();
  await expect($("#screen-result")).toHaveText(expected, { wait: SCREEN_TIMEOUT });
}

/* Answers the next native Save or Open dialog with this file (WebDriver can't reach native dialogs). */
export async function answerDialogs(file) {
  await browser.electron.execute((electron, f) => {
    electron.dialog.showSaveDialog = async () => ({ canceled: false, filePath: f });
    electron.dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [f] });
  }, file);
}

/* Clicks a native menu item, the way a user would pick it. */
export async function menu(top, item) {
  await browser.electron.execute((electron, t, i) => {
    const m = electron.Menu.getApplicationMenu().items.find((x) => x.label.replace("&", "") === t);
    m.submenu.items.find((x) => x.label === i).click(undefined, electron.BrowserWindow.getAllWindows()[0]);
  }, top, item);
}

export { browser, $, $$, expect };
