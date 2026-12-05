import { catches, expect, test } from "../workbench";

test("an adjuster signs in and sees the inbox", async ({ wb }) => {
  await wb.signedIn("jlee");
  await expect(wb.main.getByTestId("status-user")).toHaveText("Jordan Lee (Adjuster)");
  await expect(wb.main.getByTestId("status-count")).toHaveText("8 claims");
  expect(wb.record().activity.map((a: any) => a.kind)).toContain("sign_in");
});

test("a wrong password is refused", async ({ wb }) => {
  await wb.signIn("jlee", "wrong");
  await expect(wb.main.getByTestId("signin-error")).toHaveText("Invalid user name or password.");
  await expect(wb.main.getByTestId("inbox-table")).toBeHidden();
});

test("three wrong passwords lock sign-in", catches("no_lockout"), async ({ wb }) => {
  for (let i = 0; i < 3; i++) await wb.signIn("jlee", "wrong" + i);
  await expect(wb.main.getByTestId("signin-error")).toHaveText("Too many attempts. Restart the Claims Workbench.");
  await expect(wb.main.getByTestId("btn-sign-in")).toBeDisabled();
});
