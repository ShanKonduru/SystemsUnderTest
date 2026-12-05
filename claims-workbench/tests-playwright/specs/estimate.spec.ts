import { catches, expect, test } from "../workbench";

const CLM_2001 = [
  { category: "Parts", description: "Bumper and tailgate", qty: 1, unit: "1200.00" },
  { category: "Labour", description: "Body shop", qty: 6, unit: "85.00" },
  { category: "Rental", description: "Hire car", qty: 5, unit: "40.00" },
];

test("the saved payable is the payable on screen", catches("deductible_twice"), async ({ wb }) => {
  await wb.signedIn("jlee");
  const claim = await wb.openClaim("CLM-2001");
  await claim.tab("estimate");
  for (const line of CLM_2001) await claim.addLine(line);
  await expect(claim.total("gross")).toHaveText("1,910.00");
  await expect(claim.total("depreciation")).toHaveText("240.00");
  await expect(claim.total("net")).toHaveText("1,670.00");
  await expect(claim.total("deductible")).toHaveText("500.00");
  await expect(claim.total("payable")).toHaveText("1,170.00");
  await claim.page.getByTestId("btn-save-estimate").click();
  await expect(claim.page.getByTestId("estimate-message")).toHaveText("Estimate saved.");
  const saved = wb.claimRecord("CLM-2001");
  expect(saved.status).toBe("In review");
  expect(saved.payable).toBe(1170);
  expect(saved.lines).toHaveLength(3);
});

test("a 30-day rental at 40.00 a day is covered, 31 days is not", catches("rental_cap_off_by_one"), async ({ wb }) => {
  await wb.signedIn("jlee");
  const claim = await wb.openClaim("CLM-2001");
  await claim.tab("estimate");
  await claim.addLine({ category: "Rental", description: "Hire car", qty: 31, unit: "40.00" });
  await expect(claim.page.getByTestId("line-error")).toHaveText("Rental is covered for at most 30 days.");
  await claim.page.getByTestId("line-qty").fill("30");
  await claim.page.getByTestId("btn-add-line").click();
  await expect(claim.page.getByTestId("line-error")).toHaveText("");
  await expect(claim.total("gross")).toHaveText("1,200.00");
});

test("a line is validated before it is added", async ({ wb }) => {
  await wb.signedIn("jlee");
  const claim = await wb.openClaim("CLM-2002");
  await claim.tab("estimate");
  await claim.addLine({ category: "Parts", description: "Flooring", qty: 0, unit: "10" });
  await expect(claim.page.getByTestId("line-error")).toHaveText("The quantity must be a whole number from 1 to 999.");
  await claim.page.getByTestId("line-qty").fill("2");
  await claim.page.getByTestId("line-unit").fill("10.005");
  await claim.page.getByTestId("btn-add-line").click();
  await expect(claim.page.getByTestId("line-error")).toHaveText("The unit cost must be from 0.01 to 100,000.00.");
  await expect(claim.page.getByTestId("estimate-table").locator("tbody tr")).toHaveCount(0);
});
