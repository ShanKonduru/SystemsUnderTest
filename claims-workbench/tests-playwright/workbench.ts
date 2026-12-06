/* Screen objects for the Playwright suite. They locate by data-testid, as a recorded Playwright suite would: the suite
 * passes on v1 and v2 (which keep data-testid) and stops at the first locator on v3 and v4. */
import { _electron as electron, expect, test as base, type ElectronApplication, type Page } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

export const ROOT = path.resolve(__dirname, "..");
export const SCREEN_TIMEOUT = 8_000;      // the fraud screen takes --latency-ms (300 here); 12 s is a defect

export type Line = { category: string; description: string; qty: number | string; unit: number | string };

export class Workbench {
  constructor(public app: ElectronApplication, public main: Page, public dir: string) {}

  get dataDir() { return path.join(this.dir, "data"); }
  get exportDir() { return path.join(this.dir, "export"); }

  record(): any {
    return JSON.parse(fs.readFileSync(path.join(this.dataDir, "workbench.json"), "utf8"));
  }

  claimRecord(id: string): any {
    return this.record().claims.find((c: any) => c.id === id);
  }

  async signIn(user = "jlee", password = "harbor") {
    await this.main.getByTestId("signin-user").fill(user);
    await this.main.getByTestId("signin-password").fill(password);
    await this.main.getByTestId("btn-sign-in").click();
  }

  async signedIn(user = "jlee") {
    await this.signIn(user);
    await expect(this.main.getByTestId("inbox-table")).toBeVisible();
  }

  row(id: string) {
    return this.main.getByTestId("inbox-table").locator("tbody tr", { hasText: id });
  }

  async rowStatus(id: string) {
    return this.row(id).locator("td").nth(5);
  }

  /* Opens a claim by double-clicking its row and returns its window. */
  async openClaim(id: string): Promise<ClaimWindow> {
    const [page] = await Promise.all([this.app.waitForEvent("window"), this.row(id).dblclick()]);
    const claim = new ClaimWindow(page, id);
    await expect(page.getByTestId("claim-heading")).toContainText(id);
    return claim;
  }

  /* Clicks a native menu item, the way a user would pick it (Playwright can't reach native menus). */
  async menu(top: string, item: string) {
    await this.app.evaluate(({ Menu, BrowserWindow }, [top, item]) => {
      const menu = Menu.getApplicationMenu()!.items.find((m) => m.label.replace("&", "") === top)!;
      const entry = menu.submenu!.items.find((m) => m.label === item)!;
      entry.click(undefined, BrowserWindow.getAllWindows()[0], undefined as any);
    }, [top, item]);
  }

  /* Answers the next native Save or Open dialog with this file. */
  async answerDialogs(file: string) {
    await this.app.evaluate(({ dialog }, file) => {
      dialog.showSaveDialog = (async () => ({ canceled: false, filePath: file })) as any;
      dialog.showOpenDialog = (async () => ({ canceled: false, filePaths: [file] })) as any;
    }, file);
  }
}

export class ClaimWindow {
  constructor(public page: Page, public id: string) {}

  tab(name: "summary" | "estimate" | "decision" | "notes") {
    return this.page.getByTestId("tab-" + name).click();
  }

  async addLine({ category, description, qty, unit }: Line) {
    await this.page.getByTestId("line-category").selectOption(category);
    await this.page.getByTestId("line-description").fill(description);
    await this.page.getByTestId("line-qty").fill(String(qty));
    await this.page.getByTestId("line-unit").fill(String(unit));
    await this.page.getByTestId("btn-add-line").click();
  }

  async saveEstimate(lines: Line[]) {
    await this.tab("estimate");
    for (const line of lines) {
      await this.addLine(line);
      await expect(this.page.getByTestId("line-error")).toHaveText("");
    }
    await this.page.getByTestId("btn-save-estimate").click();
    await expect(this.page.getByTestId("estimate-message")).toHaveText("Estimate saved.");
  }

  async runScreen(expected: "Clear" | "Flagged") {
    await this.tab("decision");
    await this.page.getByTestId("btn-run-screen").click();
    await expect(this.page.getByTestId("screen-result")).toHaveText(expected, { timeout: SCREEN_TIMEOUT });
  }

  total(name: "gross" | "depreciation" | "net" | "deductible" | "payable") {
    return this.page.getByTestId("est-" + name);
  }
}

export const test = base.extend<{ wb: Workbench }>({
  wb: async ({}, use, testInfo) => {
    const dir = testInfo.outputPath("run");
    fs.mkdirSync(path.join(dir, "export"), { recursive: true });
    const app = await electron.launch({
      args: [ROOT, "--reset", "--data", path.join(dir, "data"), "--export-dir", path.join(dir, "export"),
        "--attach-dir", path.join(dir, "export"), "--latency-ms", "300"],
      cwd: ROOT,
    });
    const main = await app.firstWindow();
    await main.waitForLoadState("domcontentloaded");
    await use(new Workbench(app, main, dir));
    // app.close() would wait on the "Discard the unsaved estimate and close the claim?" prompt a test may leave behind: end the app instead.
    const exited = new Promise((resolve) => app.process().once("exit", resolve));
    await app.evaluate(({ app }) => setTimeout(() => app.exit(0), 0)).catch(() => {});
    await exited;
  },
});

export const catches = (...defects: string[]) => ({ tag: defects.map((d) => "@catches:" + d) });
export { expect };
