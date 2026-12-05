import { catches, expect, test } from "../workbench";

const SMALL = [
  { category: "Parts", description: "Bumper", qty: 1, unit: "1200.00" },
  { category: "Labour", description: "Body shop", qty: 6, unit: "85.00" },
];
const LARGE = [{ category: "Other", description: "Frame repair", qty: 1, unit: "6000.00" }];

test("approving a clear claim within authority pays it", catches("phantom_approve", "slow_screen"), async ({ wb }) => {
  await wb.signedIn("jlee");
  const claim = await wb.openClaim("CLM-2001");
  await claim.saveEstimate(SMALL);
  await claim.runScreen("Clear");
  await claim.page.getByTestId("btn-approve").click();
  await expect(claim.page.getByTestId("claim-status")).toHaveText("Approved");
  await expect(claim.page.getByTestId("decision-message")).toHaveText("Approved: payment PAY-2001.");
  const saved = wb.claimRecord("CLM-2001");
  expect(saved.status).toBe("Approved");
  expect(saved.decision.payment_ref).toBe("PAY-2001");
  expect(saved.payable).toBe(970);
});

test("over the adjuster's authority the claim can only be referred", catches("authority_ignored"), async ({ wb }) => {
  await wb.signedIn("jlee");
  const claim = await wb.openClaim("CLM-2001");
  await claim.saveEstimate(LARGE);
  await claim.runScreen("Clear");
  await expect(claim.page.getByTestId("btn-approve")).toBeDisabled();
  await expect(claim.page.getByTestId("decision-message")).toHaveText("Over your authority of 5,000.00: refer to a supervisor.");
  await claim.page.getByTestId("btn-refer").click();
  await expect(claim.page.getByTestId("claim-status")).toHaveText("Referred");
  const saved = wb.claimRecord("CLM-2001");
  expect([saved.status, saved.assigned_to]).toEqual(["Referred", "spatel"]);
});

test("a flagged claim can't be approved by an adjuster", async ({ wb }) => {
  await wb.signedIn("jlee");
  const claim = await wb.openClaim("CLM-2003");
  await claim.saveEstimate([{ category: "Parts", description: "Stereo", qty: 1, unit: "800" }]);
  await claim.runScreen("Flagged");
  await expect(claim.page.getByTestId("screen-reasons")).toHaveText("Loss within 30 days of the policy start");
  await expect(claim.page.getByTestId("btn-approve")).toBeDisabled();
  await expect(claim.page.getByTestId("btn-refer")).toBeEnabled();
  expect(wb.claimRecord("CLM-2003").screen.result).toBe("Flagged");
});

test("denying for Other needs a note", async ({ wb }) => {
  await wb.signedIn("jlee");
  const claim = await wb.openClaim("CLM-2002");
  await claim.tab("decision");
  await claim.page.getByTestId("btn-deny").click();
  await claim.page.getByTestId("deny-reason").selectOption("Other");
  await claim.page.getByTestId("btn-confirm-deny").click();
  await expect(claim.page.getByTestId("deny-error")).toHaveText("Explain the reason in the note.");
  await claim.page.getByTestId("deny-note").fill("Wear and tear, not a sudden escape of water.");
  await claim.page.getByTestId("btn-confirm-deny").click();
  await expect(claim.page.getByTestId("claim-status")).toHaveText("Denied");
  const saved = wb.claimRecord("CLM-2002");
  expect([saved.status, saved.decision.reason]).toEqual(["Denied", "Other"]);
});

test("a decision shows in the inbox without a refresh", catches("inbox_stale"), async ({ wb }) => {
  await wb.signedIn("jlee");
  const claim = await wb.openClaim("CLM-2004");
  await claim.tab("decision");
  await claim.page.getByTestId("btn-deny").click();
  await claim.page.getByTestId("deny-reason").selectOption("Policy lapsed");
  await claim.page.getByTestId("btn-confirm-deny").click();
  await expect(claim.page.getByTestId("claim-status")).toHaveText("Denied");
  await expect(await wb.rowStatus("CLM-2004")).toHaveText("Denied");
});
