import fs from "node:fs";
import path from "node:path";
import { $, $$, EXPORT_DIR, browser, answerDialogs, catches, expect, startClean, menu, record, signedIn } from "../workbench.mjs";

/* A small CSV reader: quoted fields, doubled quotes, CRLF rows. */
function parseCsv(text) {
  const rows = [];
  let row = [], field = "", quoted = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (quoted) {
      if (ch === '"' && text[i + 1] === '"') { field += '"'; i++; }
      else if (ch === '"') quoted = false;
      else field += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === ",") { row.push(field); field = ""; }
    else if (ch === "\n") { row.push(field.replace(/\r$/, "")); rows.push(row); row = []; field = ""; }
    else field += ch;
  }
  return rows;
}

describe("inbox", () => {
  beforeEach(startClean);

  it("the inbox filters by text, status and assignment", async () => {
    await signedIn("jlee");
    await $("#filter-text").setValue("okafor");
    await expect($$("#inbox-rows tr")).toBeElementsArrayOfSize(1);
    await expect($("#inbox-rows tr")).toHaveText(expect.stringContaining("CLM-2002"));
    await $("#filter-text").click();
    await browser.keys(["Control", "a"]);
    await browser.keys("Backspace");     // typed, so the inbox hears it (clearValue fires no input event)
    await $("#filter-status").selectByVisibleText("Open");
    await expect($$("#inbox-rows tr")).toBeElementsArrayOfSize(4);
    await $("#filter-mine").click();
    await expect($$("#inbox-rows tr")).toBeElementsArrayOfSize(3);
    await expect($("#status-count")).toHaveText("3 claims");
  });

  it("export writes every visible claim as valid CSV" + catches("export_unquoted"), async () => {
    await signedIn("jlee");
    const file = path.join(EXPORT_DIR, "inbox.csv");
    await answerDialogs(file);
    await $("#btn-export").click();
    await expect($("#status-text")).toHaveText(`Exported 8 claims to ${file}.`);
    const rows = parseCsv(fs.readFileSync(file, "utf8"));
    expect(rows).toHaveLength(9);
    for (const r of rows) expect(r).toHaveLength(9);
    expect(rows.find((r) => r[0] === "CLM-2002")[2]).toBe("Okafor & Sons, LLC");
    expect(record().activity.at(-1).kind).toBe("inbox_exported");
  });

  it("the native menu exports too", async () => {
    await signedIn("jlee");
    const file = path.join(EXPORT_DIR, "from-menu.csv");
    await answerDialogs(file);
    await menu("File", "Export inbox…");
    await expect($("#status-text")).toHaveText(`Exported 8 claims to ${file}.`);
    expect(fs.existsSync(file)).toBe(true);
  });
});
