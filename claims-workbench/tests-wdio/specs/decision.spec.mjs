import {
  $, catches, claimRecord, expect, startClean, mainWindow, openClaim, row, runScreen, saveEstimate, signedIn, tab,
} from "../workbench.mjs";

const SMALL = [
  { category: "Parts", description: "Bumper", qty: 1, unit: "1200.00" },
  { category: "Labour", description: "Body shop", qty: 6, unit: "85.00" },
];
const LARGE = [{ category: "Other", description: "Flooring and cabinets", qty: 1, unit: "7000.00" }];

describe("decision", () => {
  beforeEach(startClean);

  it("approving a clear claim within authority pays it" + catches("phantom_approve", "slow_screen"), async () => {
    await signedIn("jlee");
    await openClaim("CLM-2001");
    await saveEstimate(SMALL);
    await runScreen("Clear");
    await $("#btn-approve").click();
    await expect($("#claim-status")).toHaveText("Approved");
    await expect($("#decision-message")).toHaveText("Approved: payment PAY-2001.");
    const saved = claimRecord("CLM-2001");
    expect(saved.status).toBe("Approved");
    expect(saved.decision.payment_ref).toBe("PAY-2001");
    expect(saved.payable).toBe(970);
  });

  it("over the adjuster's authority the claim can only be referred" + catches("authority_ignored"), async () => {
    await signedIn("jlee");
    await openClaim("CLM-2002");
    await saveEstimate(LARGE);
    await runScreen("Clear");
    await expect($("#btn-approve")).toBeDisabled();
    await expect($("#decision-message")).toHaveText("Over your authority of 5,000.00: refer to a supervisor.");
    await $("#btn-refer").click();
    await expect($("#claim-status")).toHaveText("Referred");
    const saved = claimRecord("CLM-2002");
    expect([saved.status, saved.assigned_to]).toEqual(["Referred", "spatel"]);
  });

  it("a flagged claim can't be approved by an adjuster", async () => {
    await signedIn("jlee");
    await openClaim("CLM-2003");
    await saveEstimate([{ category: "Parts", description: "Stereo", qty: 1, unit: "800" }]);
    await runScreen("Flagged");
    await expect($("#screen-reasons")).toHaveText("Loss within 30 days of the policy start");
    await expect($("#btn-approve")).toBeDisabled();
    await expect($("#btn-refer")).toBeEnabled();
    expect(claimRecord("CLM-2003").screen.result).toBe("Flagged");
  });

  it("denying for Other needs a note", async () => {
    await signedIn("jlee");
    await openClaim("CLM-2005");
    await tab("decision");
    await $("#btn-deny").click();
    await $("#deny-reason").selectByVisibleText("Other");
    await $("#btn-confirm-deny").click();
    await expect($("#deny-error")).toHaveText("Explain the reason in the note.");
    await $("#deny-note").setValue("Wear and tear, not storm damage.");
    await $("#btn-confirm-deny").click();
    await expect($("#claim-status")).toHaveText("Denied");
    const saved = claimRecord("CLM-2005");
    expect([saved.status, saved.decision.reason]).toEqual(["Denied", "Other"]);
  });

  it("a decision shows in the inbox without a refresh" + catches("inbox_stale"), async () => {
    await signedIn("jlee");
    await openClaim("CLM-2004");
    await tab("decision");
    await $("#btn-deny").click();
    await $("#deny-reason").selectByVisibleText("Policy lapsed");
    await $("#btn-confirm-deny").click();
    await expect($("#claim-status")).toHaveText("Denied");
    await mainWindow();
    await expect(row("CLM-2004").$("td:nth-child(6)")).toHaveText("Denied");
  });
});
