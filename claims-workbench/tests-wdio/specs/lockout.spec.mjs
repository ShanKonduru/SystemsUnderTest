import { $, catches, expect, signIn, startClean } from "../workbench.mjs";

// In a spec file (so an app) of its own: wrong passwords anywhere else in the same app would count towards the lock.
describe("lockout", () => {
  beforeEach(startClean);

  it("three wrong passwords lock sign-in" + catches("no_lockout"), async () => {
    for (let i = 0; i < 3; i++) await signIn("jlee", "wrong" + i);
    await expect($("#signin-error")).toHaveText("Too many attempts. Restart the Claims Workbench.");
    await expect($("#btn-sign-in")).toBeDisabled();
  });
});
