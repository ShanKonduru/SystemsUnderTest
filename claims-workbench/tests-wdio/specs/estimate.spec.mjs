import { $, $$, addLine, catches, claimRecord, expect, startClean, openClaim, signedIn, tab } from "../workbench.mjs";

const CLM_2001 = [
  { category: "Parts", description: "Bumper and tailgate", qty: 1, unit: "1200.00" },
  { category: "Labour", description: "Body shop", qty: 6, unit: "85.00" },
  { category: "Rental", description: "Hire car", qty: 5, unit: "40.00" },
];

describe("estimate", () => {
  beforeEach(startClean);

  it("the saved payable is the payable on screen" + catches("deductible_twice"), async () => {
    await signedIn("jlee");
    await openClaim("CLM-2001");
    await tab("estimate");
    for (const line of CLM_2001) await addLine(line);
    await expect($("#est-gross")).toHaveText("1,910.00");
    await expect($("#est-depreciation")).toHaveText("240.00");
    await expect($("#est-net")).toHaveText("1,670.00");
    await expect($("#est-deductible")).toHaveText("500.00");
    await expect($("#est-payable")).toHaveText("1,170.00");
    await $("#btn-save-estimate").click();
    await expect($("#estimate-message")).toHaveText("Estimate saved.");
    const saved = claimRecord("CLM-2001");
    expect(saved.status).toBe("In review");
    expect(saved.payable).toBe(1170);
    expect(saved.lines).toHaveLength(3);
  });

  it("a 30-day rental at 40.00 a day is covered, 31 days is not" + catches("rental_cap_off_by_one"), async () => {
    await signedIn("jlee");
    await openClaim("CLM-2003");
    await tab("estimate");
    await addLine({ category: "Rental", description: "Hire car", qty: 31, unit: "40.00" });
    await expect($("#line-error")).toHaveText("Rental is covered for at most 30 days.");
    await $("#line-qty").setValue("30");
    await $("#btn-add-line").click();
    await expect($("#line-error")).toHaveText("");
    await expect($("#est-gross")).toHaveText("1,200.00");
  });

  it("a line is validated before it is added", async () => {
    await signedIn("jlee");
    await openClaim("CLM-2002");
    await tab("estimate");
    await addLine({ category: "Parts", description: "Flooring", qty: 0, unit: "10" });
    await expect($("#line-error")).toHaveText("The quantity must be a whole number from 1 to 999.");
    await $("#line-qty").setValue("2");
    await $("#line-unit").setValue("10.005");
    await $("#btn-add-line").click();
    await expect($("#line-error")).toHaveText("The unit cost must be from 0.01 to 100,000.00.");
    await expect($$("#estimate-rows tr")).toBeElementsArrayOfSize(0);
  });
});
