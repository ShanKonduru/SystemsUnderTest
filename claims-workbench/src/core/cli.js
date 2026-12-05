"use strict";
/* The console side of the workbench (node cli.js, or the app with these options): help, self-test, locator map. */

const fs = require("fs");
const options = require("./options");
const locators = require("./locators");
const selftest = require("./selftest");

function run(o, out = process.stdout) {
  if (o.help) { out.write(options.HELP); return 0; }
  if (o.selfTest) return selftest.run(out);
  if (o.locatorMap) {
    const seed = o.releaseSeed != null ? o.releaseSeed : Math.floor(Math.random() * 2147483647);
    const text = JSON.stringify(locators.build(o.locatorMap, seed, 0), null, 2) + "\n";
    if (o.out) fs.writeFileSync(o.out, text, "utf8"); else out.write(text);
    return 0;
  }
  out.write("Nothing to do here: launch the app with npx electron . (see --help).\n");
  return 2;
}

module.exports = { run };
