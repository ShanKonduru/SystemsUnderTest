"use strict";
/* Launch options: the test hooks. Each has a WORKBENCH_* variable; the command line wins.
 *
 * Options the workbench doesn't know are left alone: Electron, Chromium and the drivers (Playwright, chromedriver)
 * add switches of their own. Known options with a bad value, and unknown defects, are refused. */

const path = require("path");
const defects = require("./defects");
const domain = require("./domain");
const { OptionsError } = defects;

const RELEASES = ["v1", "v2", "v3", "v4"];

const HELP = `Harbor Mutual Claims Workbench

  npx electron . [options]          the app
  node cli.js --self-test           the built-in checks, exit 0 = all passed
  node cli.js --locator-map R [--out FILE] [--release-seed N]

Options (each with its environment variable; the command line wins):
  --reset                  start from the seed data
  --today YYYY-MM-DD       fixed "today"                          WORKBENCH_TODAY (2026-11-03)
  --data DIR               system of record and locator map       WORKBENCH_DATA (claims-workbench\\data)
  --release v1..v4         UI release                             WORKBENCH_RELEASE (v1)
  --release-seed N         repeatable v3/v4 names                 WORKBENCH_RELEASE_SEED (random)
  --drift N                rename every element every N s         WORKBENCH_DRIFT_SECONDS (0 = off, else 2-300)
  --latency-ms N           how long the fraud screen takes        WORKBENCH_LATENCY_MS (800, 0-30000)
  --password TEXT          sign-in password                       WORKBENCH_PASSWORD (harbor)
  --export-dir DIR         folder the Export dialog opens in      WORKBENCH_EXPORT_DIR (Documents)
  --attach-dir DIR         folder the Attach dialog opens in      WORKBENCH_ATTACH_DIR (Documents)
  --defects a,b            test runs only: planted defects        WORKBENCH_DEFECTS (none)
  --help                   this text
`;

function defaults(appDir) {
  return {
    reset: false, today: "2026-11-03", data: path.join(appDir, "data"), release: "v1", releaseSeed: null,
    drift: 0, latencyMs: 800, password: "harbor", exportDir: null, attachDir: null, defects: [],
    help: false, selfTest: false, locatorMap: null, out: null,
  };
}

const VALUE = {
  "--today": ["today", "WORKBENCH_TODAY"], "--data": ["data", "WORKBENCH_DATA"],
  "--release": ["release", "WORKBENCH_RELEASE"], "--release-seed": ["releaseSeed", "WORKBENCH_RELEASE_SEED"],
  "--drift": ["drift", "WORKBENCH_DRIFT_SECONDS"], "--latency-ms": ["latencyMs", "WORKBENCH_LATENCY_MS"],
  "--password": ["password", "WORKBENCH_PASSWORD"], "--export-dir": ["exportDir", "WORKBENCH_EXPORT_DIR"],
  "--attach-dir": ["attachDir", "WORKBENCH_ATTACH_DIR"], "--defects": ["defects", "WORKBENCH_DEFECTS"],
  "--locator-map": ["locatorMap", null], "--out": ["out", null],
};
const FLAG = { "--reset": "reset", "--help": "help", "--self-test": "selfTest" };

function integer(text, name, min, max) {
  if (!/^\d+$/.test(String(text)) || Number(text) < min || Number(text) > max) {
    throw new OptionsError(`${name} must be a whole number from ${min} to ${max}.`);
  }
  return Number(text);
}

/* argv: the arguments after the program (Electron's own path and the app path may be among them). */
function parse(argv, env, appDir) {
  const o = defaults(appDir);
  const raw = {};
  for (const [opt, [key, variable]] of Object.entries(VALUE)) {
    if (variable && env[variable] != null && env[variable] !== "") raw[key] = [opt, env[variable]];
  }
  for (let i = 0; i < argv.length; i++) {
    let arg = argv[i];
    let value = null;
    const eq = arg.indexOf("=");
    if (arg.startsWith("--") && eq > 0) { value = arg.slice(eq + 1); arg = arg.slice(0, eq); }
    if (FLAG[arg]) { o[FLAG[arg]] = true; continue; }
    if (VALUE[arg]) {
      if (value == null) {
        if (i + 1 >= argv.length) throw new OptionsError(`${arg} needs a value.`);
        value = argv[++i];
      }
      raw[VALUE[arg][0]] = [arg, value];
    }
  }
  for (const [key, [opt, value]] of Object.entries(raw)) {
    switch (key) {
      case "today":
        if (!domain.isIsoDate(value)) throw new OptionsError(`${opt} must be a date like 2026-11-03.`);
        o.today = value; break;
      case "release": case "locatorMap":
        if (!RELEASES.includes(value)) throw new OptionsError(`${opt} must be one of ${RELEASES.join(", ")}.`);
        o[key] = value; break;
      case "releaseSeed": o.releaseSeed = integer(value, opt, 0, 2147483647); break;
      case "drift":
        o.drift = integer(value, opt, 0, 300);
        if (o.drift === 1) throw new OptionsError(`${opt} must be 0 (off) or from 2 to 300.`);
        break;
      case "latencyMs": o.latencyMs = integer(value, opt, 0, 30000); break;
      case "password":
        if (!value) throw new OptionsError(`${opt} must not be empty.`);
        o.password = value; break;
      case "defects": o.defects = defects.parse(value); break;
      default: o[key] = path.resolve(value);
    }
  }
  return o;
}

module.exports = { parse, HELP, RELEASES, OptionsError };
