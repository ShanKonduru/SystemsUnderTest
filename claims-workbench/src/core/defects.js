"use strict";
/* Planted defects: a "buggy build" for test runs only, switched on with --defects a,b or WORKBENCH_DEFECTS.
 * Off by default; an unknown name is refused, so a typo never runs a clean build by accident. The app never reveals
 * which defects are on: not on screen, not in the record, not in the locator map.
 *
 * Where each one lives:
 *   deductible_twice       service.saveEstimate      the record's payable takes the deductible off twice
 *   rental_cap_off_by_one  domain.validateLine       a 30-day rental is refused
 *   authority_ignored      service.decisionState     an adjuster may approve above their authority limit
 *   phantom_approve        service.approve           approval is reported but never written
 *   inbox_stale            main.claimsChanged        the inbox is not told that a claim changed
 *   export_unquoted        domain.toCsv              fields with commas or quotes are written unquoted
 *   no_lockout             service.signIn            sign-in never locks after 3 wrong passwords
 *   slow_screen            main (fraud screen)       the fraud screen takes 12 seconds, whatever --latency-ms says
 *   note_unlabeled         main (claim window)       the New note box loses its label, so it has no accessible name
 *   duplicate_window       main.openClaim            opening a claim that is already open opens a second window
 */

const KNOWN = [
  "deductible_twice", "rental_cap_off_by_one", "authority_ignored", "phantom_approve", "inbox_stale",
  "export_unquoted", "no_lockout", "slow_screen", "note_unlabeled", "duplicate_window",
];

let active = new Set();

class OptionsError extends Error {}

function parse(text) {
  const names = String(text || "").split(",").map((s) => s.trim()).filter(Boolean);
  for (const name of names) {
    if (!KNOWN.includes(name)) throw new OptionsError(`Unknown defect "${name}". Known: ${KNOWN.join(", ")}.`);
  }
  return names;
}

function set(names) { active = new Set(names); }
function has(name) { return active.has(name); }

module.exports = { KNOWN, OptionsError, parse, set, has };
