import { defineConfig } from "@playwright/test";

// The Playwright baseline suite: drives the Electron app through Playwright's Electron API (_electron) and checks
// outcomes in the system of record. WORKBENCH_RELEASE and WORKBENCH_DEFECTS pass through to the app.
export default defineConfig({
  testDir: "specs",
  outputDir: "../.test-output/playwright",
  timeout: 60_000,
  expect: { timeout: 5_000 },
  fullyParallel: false,
  // CI: one app at a time, and one retry for a launch that a cold runner can lose (a planted defect fails both tries).
  workers: process.env.CI ? 1 : 2,
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"]],
  use: { trace: "retain-on-failure" },
});
