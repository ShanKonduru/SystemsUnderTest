import fs from "node:fs";
import path from "node:path";
import { catches, expect, test } from "../workbench";

/* A small CSV reader: quoted fields, doubled quotes, CRLF rows. */
function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [], field = "", quoted = false;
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

test("the inbox filters by text, status and assignment", async ({ wb }) => {
  await wb.signedIn("jlee");
  const rows = wb.main.getByTestId("inbox-table").locator("tbody tr");
  await wb.main.getByTestId("filter-text").fill("okafor");
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("CLM-2002");
  await wb.main.getByTestId("filter-text").fill("");
  await wb.main.getByTestId("filter-status").selectOption("Open");
  await expect(rows).toHaveCount(4);
  await wb.main.getByTestId("filter-mine").check();
  await expect(rows).toHaveCount(3);
  await expect(wb.main.getByTestId("status-count")).toHaveText("3 claims");
});

test("export writes every visible claim as valid CSV", catches("export_unquoted"), async ({ wb }) => {
  await wb.signedIn("jlee");
  const file = path.join(wb.exportDir, "inbox.csv");
  await wb.answerDialogs(file);
  await wb.main.getByTestId("btn-export").click();
  await expect(wb.main.getByTestId("status-text")).toHaveText(`Exported 8 claims to ${file}.`);
  const rows = parseCsv(fs.readFileSync(file, "utf8"));
  expect(rows).toHaveLength(9);
  for (const row of rows) expect(row).toHaveLength(9);
  expect(rows.find((r) => r[0] === "CLM-2002")![2]).toBe("Okafor & Sons, LLC");
  expect(wb.record().activity.at(-1).kind).toBe("inbox_exported");
});

test("the native menu exports too", async ({ wb }) => {
  await wb.signedIn("jlee");
  const file = path.join(wb.exportDir, "from-menu.csv");
  await wb.answerDialogs(file);
  await wb.menu("File", "Export inbox…");
  await expect(wb.main.getByTestId("status-text")).toHaveText(`Exported 8 claims to ${file}.`);
  expect(fs.existsSync(file)).toBe(true);
});
