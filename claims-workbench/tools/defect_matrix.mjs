#!/usr/bin/env node
/* Proves a baseline suite catches every planted defect, and passes on the clean build.
 *
 *   node tools/defect_matrix.mjs                         the Playwright suite: a clean run, then each defect against
 *                                                        the tests tagged @catches:<defect>
 *   node tools/defect_matrix.mjs --suite wdio            the WebdriverIO suite (tests titled ... @catches:<defect>)
 *   node tools/defect_matrix.mjs --suite pywinauto       the pywinauto suite (tests marked catches("<defect>"))
 *   node tools/defect_matrix.mjs --full                  each defect against the whole suite
 *   node tools/defect_matrix.mjs phantom_approve no_lockout
 *
 * The defect list comes from the app itself (node cli.js), so a new defect without a test fails the matrix.
 * Exit code 0: the clean run passed and every defect made at least one test fail. Needs an interactive desktop. */
import { spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const WIN = process.platform === "win32";
const NODE = process.execPath;
const PLAYWRIGHT = path.join(ROOT, "node_modules", "@playwright", "test", "cli.js");
const WDIO = path.join(ROOT, "node_modules", "@wdio", "cli", "bin", "wdio.js");

const SUITES = {
  playwright: {
    run: (defect) => [NODE, [PLAYWRIGHT, "test", "-c", "tests-playwright", ...(defect ? ["--grep", `@catches:${defect}\\b`] : [])], ROOT],
    none: (code, out) => /No tests found/i.test(out),
  },
  wdio: {
    run: (defect) => [NODE, [WDIO, "run", "tests-wdio/wdio.conf.mjs", ...(defect ? ["--mochaOpts.grep", `@catches:${defect}\\b`] : [])], ROOT],
    none: (code, out) => !/\d+ (passing|failing)/.test(out),
  },
  pywinauto: {
    run: (defect) => [path.join(ROOT, "tests-pywinauto", ".venv", WIN ? "Scripts/python.exe" : "bin/python"),
      ["-m", "pytest", "-q", "-p", "no:cacheprovider", ...(defect ? ["--catching", defect] : [])], path.join(ROOT, "tests-pywinauto")],
    none: (code) => code === 5,
  },
};

function knownDefects() {
  const r = spawnSync(process.execPath, ["cli.js", "--defects", "?", "--help"], { cwd: ROOT, encoding: "utf8" });
  const m = /Known: (.+)\./.exec(r.stderr);
  if (!m) throw new Error(`could not read the defect list from cli.js: ${r.stderr}`);
  return m[1].split(",").map((d) => d.trim());
}

function run(suite, defect, full) {
  const [cmd, args, cwd] = SUITES[suite].run(full ? null : defect);
  const started = Date.now();
  const r = spawnSync(cmd, args, {
    cwd, encoding: "utf8", maxBuffer: 64 * 1024 * 1024,
    env: { ...process.env, WORKBENCH_DEFECTS: defect || "" },
  });
  const out = (r.stdout || "") + (r.stderr || "");
  const summary = out.split(/\r?\n/).map((l) => l.trim()).filter((l) =>
    /(\d+ (passed|failed|passing|failing|skipped))|Spec Files|No tests found/.test(l)).slice(-2).join(" | ");
  return { code: r.status, out, summary, seconds: (Date.now() - started) / 1000 };
}

function main() {
  const argv = process.argv.slice(2);
  let suite = "playwright";
  let full = false;
  const wanted = [];
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--suite") suite = argv[++i];
    else if (argv[i] === "--full") full = true;
    else if (argv[i] === "--help") { console.log("node tools/defect_matrix.mjs [--suite playwright|wdio|pywinauto] [--full] [defect ...]"); return 0; }
    else wanted.push(argv[i]);
  }
  if (!SUITES[suite]) { console.error(`unknown suite ${suite}; one of ${Object.keys(SUITES).join(", ")}`); return 2; }
  const known = knownDefects();
  const unknown = wanted.filter((d) => !known.includes(d));
  if (unknown.length) { console.error(`unknown defects: ${unknown.join(", ")}; known: ${known.join(", ")}`); return 2; }
  const defects = wanted.length ? wanted : known;

  let ok = true;
  const clean = run(suite, "", false);
  ok &&= clean.code === 0;
  console.log(`${suite}: ${"clean build".padEnd(24)} ${(clean.code === 0 ? "PASS" : "FAIL").padEnd(7)} ${clean.seconds.toFixed(0).padStart(5)} s  ${clean.summary}`);
  if (clean.code !== 0) console.log(clean.out.split(/\r?\n/).slice(-40).join("\n"));
  for (const defect of defects) {
    const r = run(suite, defect, full);
    let verdict;
    if (SUITES[suite].none(r.code, r.out)) verdict = "NO TEST";
    else verdict = r.code !== 0 ? "CAUGHT" : "MISSED";
    ok &&= verdict === "CAUGHT";
    console.log(`${suite}: ${defect.padEnd(24)} ${verdict.padEnd(7)} ${r.seconds.toFixed(0).padStart(5)} s  ${r.summary}`);
  }
  console.log(ok ? "PASSED: the suite passes clean and catches every defect" : "FAILED");
  return ok ? 0 : 1;
}

process.exitCode = main();
