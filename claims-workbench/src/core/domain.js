"use strict";
/* Business rules of the Claims Workbench: estimate lines and totals, the fraud screen, authority and the CSV export.
 * Pure functions; amounts are numbers rounded to cents after every step, half away from zero. */

const defects = require("./defects");

const CATEGORIES = ["Parts", "Labour", "Rental", "Other"];
const STATUSES = ["Open", "In review", "Referred", "Approved", "Denied"];
const EDITABLE = ["Open", "In review", "Referred"];
const DENY_REASONS = ["Not covered", "Policy lapsed", "Fraud suspected", "Duplicate claim", "Other"];
const RENTAL_MAX_DAYS = 30;
const RENTAL_MAX_RATE = 40;
const MAX_UNIT_COST = 100000;
const MAX_DESCRIPTION = 60;
const NEW_POLICY_DAYS = 30;
const LATE_REPORT_DAYS = 60;
const LIMIT_SHARE = 0.8;

function round2(x) {
  const cents = Math.round(Math.abs(x) * 100 + 1e-7);
  return (Math.sign(x) || 1) * cents / 100;
}

function money(x) {
  return round2(x).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function days(fromIso, toIso) {
  return Math.round((Date.parse(toIso + "T00:00:00Z") - Date.parse(fromIso + "T00:00:00Z")) / 86400000);
}

function isIsoDate(s) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(s))) return false;
  const d = new Date(s + "T00:00:00Z");
  return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === s;
}

/* A line as typed: {category, description, qty, unit}, qty and unit as text or numbers. Returns
 * {ok: true, line} with the clean line and its amount, or {ok: false, error, field}. */
function validateLine(raw, claim) {
  const category = String(raw.category || "");
  const description = String(raw.description || "").trim();
  const qtyText = String(raw.qty == null ? "" : raw.qty).trim();
  const unitText = String(raw.unit == null ? "" : raw.unit).replace(/,/g, "").trim();
  if (!CATEGORIES.includes(category)) return { ok: false, field: "category", error: "Choose a category." };
  if (category === "Rental" && claim.product !== "Auto") {
    return { ok: false, field: "category", error: "Rental is only covered on Auto claims." };
  }
  if (!description) return { ok: false, field: "description", error: "Enter a description." };
  if (description.length > MAX_DESCRIPTION) {
    return { ok: false, field: "description", error: `The description is longer than ${MAX_DESCRIPTION} characters.` };
  }
  if (!/^\d+$/.test(qtyText) || Number(qtyText) < 1 || Number(qtyText) > 999) {
    return { ok: false, field: "qty", error: "The quantity must be a whole number from 1 to 999." };
  }
  if (!/^\d+(\.\d{1,2})?$/.test(unitText) || Number(unitText) <= 0 || Number(unitText) > MAX_UNIT_COST) {
    return { ok: false, field: "unit", error: "The unit cost must be from 0.01 to 100,000.00." };
  }
  const qty = Number(qtyText);
  const unit = round2(Number(unitText));
  if (category === "Rental") {
    const maxDays = defects.has("rental_cap_off_by_one") ? RENTAL_MAX_DAYS - 1 : RENTAL_MAX_DAYS;
    if (qty > maxDays) return { ok: false, field: "qty", error: `Rental is covered for at most ${RENTAL_MAX_DAYS} days.` };
    if (unit > RENTAL_MAX_RATE) {
      return { ok: false, field: "unit", error: `Rental is covered up to ${money(RENTAL_MAX_RATE)} a day.` };
    }
  }
  return { ok: true, line: { category, description, qty, unit, amount: round2(qty * unit) } };
}

/* Totals of an estimate: gross, depreciation (Parts only), net, deductible and the payable amount, capped at the
 * coverage limit and never below zero. */
function totals(claim, lines) {
  const gross = round2(lines.reduce((sum, l) => sum + l.amount, 0));
  const parts = round2(lines.filter((l) => l.category === "Parts").reduce((sum, l) => sum + l.amount, 0));
  const depreciation = round2(parts * claim.depreciation_pct / 100);
  const net = round2(gross - depreciation);
  const payable = round2(Math.max(0, Math.min(claim.limit, net - claim.deductible)));
  return { gross, depreciation, net, deductible: claim.deductible, payable };
}

/* What the estimate is, for telling whether a screen still applies to it. */
function signature(lines) {
  return lines.map((l) => [l.category, l.description, l.qty, l.unit].join("|")).join("\n");
}

function fraudScreen(claim, lines) {
  const reasons = [];
  if (days(claim.policy_start, claim.loss_date) < NEW_POLICY_DAYS) {
    reasons.push(`Loss within ${NEW_POLICY_DAYS} days of the policy start`);
  }
  if (days(claim.loss_date, claim.reported_date) > LATE_REPORT_DAYS) {
    reasons.push(`Reported more than ${LATE_REPORT_DAYS} days after the loss`);
  }
  if (totals(claim, lines).net > claim.limit * LIMIT_SHARE) {
    reasons.push(`Estimate over ${LIMIT_SHARE * 100}% of the coverage limit`);
  }
  return { result: reasons.length ? "Flagged" : "Clear", reasons };
}

function withinAuthority(user, amount) {
  return user.authority == null || amount <= user.authority;
}

function csvField(value) {
  const s = value == null ? "" : String(value);
  if (defects.has("export_unquoted")) return s;
  return /[",\r\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
}

const CSV_COLUMNS = [
  ["Claim", "id"], ["Policy", "policy"], ["Policyholder", "policyholder"], ["Product", "product"],
  ["Loss date", "loss_date"], ["Loss type", "loss_type"], ["Status", "status"], ["Assigned to", "assigned_to"],
  ["Payable", "payable"],
];

function toCsv(rows) {
  const lines = [CSV_COLUMNS.map(([title]) => title).join(",")];
  for (const row of rows) {
    lines.push(CSV_COLUMNS.map(([, key]) => csvField(key === "payable" && row[key] != null ? row[key].toFixed(2) : row[key])).join(","));
  }
  return lines.join("\r\n") + "\r\n";
}

module.exports = {
  CATEGORIES, STATUSES, EDITABLE, DENY_REASONS, RENTAL_MAX_DAYS, RENTAL_MAX_RATE,
  round2, money, days, isIsoDate, validateLine, totals, signature, fraudScreen, withinAuthority, toCsv,
};
