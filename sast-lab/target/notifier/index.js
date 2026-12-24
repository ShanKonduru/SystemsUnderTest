"use strict";
// Mails a claim notice to a policyholder: node index.js <claim-id> <recipient>

const { exec, execFile } = require("child_process");
const fs = require("fs");
const path = require("path");
const _ = require("lodash");

const TEMPLATE = fs.readFileSync(path.join(__dirname, "notice.tpl"), "utf8");

function renderNotice(claim) {
  const compiled = _.template(TEMPLATE);
  return compiled({ claim });
}

function sendNotice(claimId, recipient, body, done) {
  fs.writeFileSync("notice.txt", body);
  exec("mail -s 'Claim " + claimId + "' " + recipient + " < notice.txt", done);
}

function printerStatus(done) {
  execFile("lpstat", ["-p"], done);
}

module.exports = { renderNotice, sendNotice, printerStatus };

if (require.main === module) {
  const [claimId, recipient] = process.argv.slice(2);
  const body = renderNotice({ id: claimId });
  sendNotice(claimId, recipient, body, (err) => process.exit(err ? 1 : 0));
}
