import fs from "node:fs";
import path from "node:path";
import { catches, expect, test } from "../workbench";

test("opening a claim that is already open brings its window back", catches("duplicate_window"), async ({ wb }) => {
  await wb.signedIn("jlee");
  await wb.openClaim("CLM-2005");
  await wb.main.bringToFront();
  await wb.row("CLM-2005").click();
  await wb.main.getByTestId("btn-open-claim").click();
  await expect(wb.main.getByTestId("status-text")).toHaveText("Opened CLM-2005.");
  await expect.poll(() => wb.record().activity.filter((a: any) => a.kind === "claim_opened").length).toBe(2);
  await wb.main.waitForTimeout(1000);
  expect(wb.app.windows()).toHaveLength(2);
});

test("the new note box is labelled and a note is kept", catches("note_unlabeled"), async ({ wb }) => {
  await wb.signedIn("jlee");
  const claim = await wb.openClaim("CLM-2005");
  await claim.tab("notes");
  await claim.page.getByLabel("New note").fill("Called the policyholder; roofer booked for Friday.");
  await claim.page.getByTestId("btn-add-note").click();
  await expect(claim.page.getByTestId("notes-list")).toContainText("roofer booked for Friday");
  expect(wb.claimRecord("CLM-2005").notes.at(-1).text).toBe("Called the policyholder; roofer booked for Friday.");
});

test("a document is attached through the Open dialog", async ({ wb }) => {
  await wb.signedIn("jlee");
  const file = path.join(wb.exportDir, "police-report.pdf");
  fs.writeFileSync(file, "%PDF-1.4 police report");
  const claim = await wb.openClaim("CLM-2003");
  await claim.tab("notes");
  await wb.answerDialogs(file);
  await claim.page.getByTestId("btn-attach").click();
  await expect(claim.page.getByTestId("docs-table").locator("tbody tr")).toContainText("police-report.pdf");
  expect(wb.claimRecord("CLM-2003").documents[0]).toMatchObject({ name: "police-report.pdf", size: 22, by: "jlee" });
});

test("signing out closes the claim windows", async ({ wb }) => {
  await wb.signedIn("jlee");
  await wb.openClaim("CLM-2001");
  await wb.main.getByTestId("btn-sign-out").click();
  await expect(wb.main.getByTestId("btn-sign-in")).toBeVisible();
  await expect.poll(() => wb.app.windows().length).toBe(1);
  expect(wb.record().activity.at(-1).kind).toBe("sign_out");
});

test("closing with an unsaved estimate asks first", async ({ wb }) => {
  await wb.signedIn("jlee");
  const claim = await wb.openClaim("CLM-2001");
  await claim.tab("estimate");
  await claim.addLine({ category: "Parts", description: "Bumper", qty: 1, unit: "100" });
  await claim.page.getByTestId("btn-close-claim").click();
  await expect(claim.page.getByTestId("btn-confirm-discard")).toBeVisible();
  await claim.page.getByTestId("btn-keep-editing").click();
  await expect(claim.page.getByTestId("estimate-table").locator("tbody tr")).toHaveCount(1);
  await claim.page.getByTestId("btn-close-claim").click();
  await Promise.all([claim.page.waitForEvent("close"), claim.page.getByTestId("btn-confirm-discard").click()]);
  expect(wb.app.windows()).toHaveLength(1);
  expect(wb.claimRecord("CLM-2001").lines).toHaveLength(0);
});
