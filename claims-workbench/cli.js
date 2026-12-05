#!/usr/bin/env node
"use strict";
/* node cli.js --self-test | --locator-map v2 [--release-seed N] [--out FILE] | --help
 * Refuses bad options with exit code 2; an unknown defect name lists the known ones ("Known: a, b."). */

const options = require("./src/core/options");
const cli = require("./src/core/cli");

try {
  process.exitCode = cli.run(options.parse(process.argv.slice(2), process.env, __dirname));
} catch (e) {
  if (!(e instanceof options.OptionsError)) throw e;
  process.stderr.write(e.message + "\n");
  process.exitCode = 2;
}
