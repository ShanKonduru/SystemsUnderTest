import { $, expect, startClean, record, signIn, signedIn } from "../workbench.mjs";

describe("sign-in", () => {
  beforeEach(startClean);

  it("an adjuster signs in and sees the inbox", async () => {
    await signedIn("jlee");
    await expect($("#status-user")).toHaveText("Jordan Lee (Adjuster)");
    await expect($("#status-count")).toHaveText("8 claims");
    expect(record().activity.map((a) => a.kind)).toContain("sign_in");
  });

  it("a wrong password is refused", async () => {
    await signIn("jlee", "wrong");
    await expect($("#signin-error")).toHaveText("Invalid user name or password.");
    await expect($("#inbox-table")).not.toBeDisplayed();
  });

});
