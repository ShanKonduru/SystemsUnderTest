import fs from "node:fs";
import path from "node:path";
import {
  $, $$, EXPORT_DIR, addLine, answerDialogs, browser, catches, claimRecord, expect, startClean, mainWindow, openClaim,
  record, row, signedIn, tab,
} from "../workbench.mjs";

describe("windows", () => {
  beforeEach(startClean);

  it("opening a claim that is already open brings its window back" + catches("duplicate_window"), async () => {
    await signedIn("jlee");
    await openClaim("CLM-2005");
    await mainWindow();
    await row("CLM-2005").click();
    await $("#btn-open-claim").click();
    await expect($("#status-text")).toHaveText("Opened CLM-2005.");
    await browser.waitUntil(() => record().activity.filter((a) => a.kind === "claim_opened").length === 2);
    await browser.pause(1000);
    expect(await browser.getWindowHandles()).toHaveLength(2);
  });

  it("the new note box is labelled and a note is kept" + catches("note_unlabeled"), async () => {
    await signedIn("jlee");
    await openClaim("CLM-2005");
    await tab("notes");
    const box = await $("#note-text");
    await expect(box).toHaveComputedLabel("New note");
    await box.setValue("Called the policyholder; roofer booked for Friday.");
    await $("#btn-add-note").click();
    await expect($("#notes-list")).toHaveText(expect.stringContaining("roofer booked for Friday"));
    expect(claimRecord("CLM-2005").notes.at(-1).text).toBe("Called the policyholder; roofer booked for Friday.");
  });

  it("a document is attached through the Open dialog", async () => {
    await signedIn("jlee");
    const file = path.join(EXPORT_DIR, "police-report.pdf");
    fs.writeFileSync(file, "%PDF-1.4 police report");
    await openClaim("CLM-2003");
    await tab("notes");
    await answerDialogs(file);
    await $("#btn-attach").click();
    await expect($("#docs-rows")).toHaveText(expect.stringContaining("police-report.pdf"));
    expect(claimRecord("CLM-2003").documents[0]).toMatchObject({ name: "police-report.pdf", size: 22, by: "jlee" });
  });

  it("signing out closes the claim windows", async () => {
    await signedIn("jlee");
    await openClaim("CLM-2001");
    await mainWindow();
    await $("#btn-sign-out").click();
    await expect($("#btn-sign-in")).toBeDisplayed();
    await browser.waitUntil(async () => (await browser.getWindowHandles()).length === 1);
    expect(record().activity.at(-1).kind).toBe("sign_out");
  });

  it("closing with an unsaved estimate asks first", async () => {
    await signedIn("jlee");
    await openClaim("CLM-2001");
    await tab("estimate");
    await addLine({ category: "Parts", description: "Bumper", qty: 1, unit: "100" });
    await $("#btn-close-claim").click();
    await expect($("#btn-confirm-discard")).toBeDisplayed();
    await $("#btn-keep-editing").click();
    await expect($$("#estimate-rows tr")).toBeElementsArrayOfSize(1);
    await $("#btn-close-claim").click();
    await $("#btn-confirm-discard").click();
    await browser.waitUntil(async () => (await browser.getWindowHandles()).length === 1);
    expect(claimRecord("CLM-2001").lines).toHaveLength(0);
  });
});
