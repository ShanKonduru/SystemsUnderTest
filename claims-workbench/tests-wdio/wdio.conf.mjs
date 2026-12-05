// The WebdriverIO baseline suite: WebdriverIO + @wdio/electron-service (chromedriver against the unpackaged app).
// Every test starts a fresh app on fresh seed data (browser.reloadSession() relaunches it with --reset).
// WORKBENCH_RELEASE and WORKBENCH_DEFECTS pass through to the app.
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..");
export const RUN_DIR = path.join(ROOT, ".test-output", "wdio", "run");
fs.mkdirSync(path.join(RUN_DIR, "export"), { recursive: true });

export const config = {
  runner: "local",
  specs: ["./specs/**/*.spec.mjs"],
  maxInstances: 1,
  capabilities: [{
    browserName: "electron",
    "wdio:electronServiceOptions": {
      // electron.exe itself, given the app with --app= (chromedriver puts its start URL first): it can't follow the
      // node_modules\.bin\electron.cmd shim that appEntryPoint uses on Windows.
      appBinaryPath: path.join(ROOT, "node_modules", "electron", "dist", process.platform === "win32" ? "electron.exe" : "electron"),
      appArgs: [`--app=${path.join(ROOT, "src", "main", "main.js")}`, "--reset", `--data=${path.join(RUN_DIR, "data")}`, `--export-dir=${path.join(RUN_DIR, "export")}`,
        `--attach-dir=${path.join(RUN_DIR, "export")}`, "--latency-ms=300",
        ...["RELEASE", "DEFECTS"].filter((k) => process.env["WORKBENCH_" + k])
          .map((k) => `--${k.toLowerCase()}=${process.env["WORKBENCH_" + k]}`)],
    },
  }],
  services: ["electron"],
  framework: "mocha",
  reporters: ["spec"],
  mochaOpts: { ui: "bdd", timeout: 90_000 },
  logLevel: "warn",
  outputDir: path.join(ROOT, ".test-output", "wdio", "logs"),
  waitforTimeout: 5_000,
};
