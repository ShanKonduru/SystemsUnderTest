"use strict";
/* The seed data: three users and claims CLM-2001..CLM-2008. A contract: tests and documents refer to them. */

const USERS = [
  { id: "jlee", name: "Jordan Lee", role: "Adjuster", authority: 5000 },
  { id: "mchen", name: "Morgan Chen", role: "Senior adjuster", authority: 25000 },
  { id: "spatel", name: "Sam Patel", role: "Claims supervisor", authority: null },
];

function line(category, description, qty, unit) {
  return { category, description, qty, unit, amount: Math.round(qty * unit * 100) / 100 };
}

function claim(fields) {
  return {
    lines: [], payable: null, screen: null, decision: null, notes: [], documents: [], referred_to: null,
    ...fields,
  };
}

function claims() {
  return [
    claim({
      id: "CLM-2001", policy: "HMP-1001", policyholder: "Dana Whitfield", product: "Auto",
      policy_start: "2025-06-01", loss_date: "2026-10-20", reported_date: "2026-10-21", loss_type: "Collision",
      description: "Rear-ended at a junction; bumper, tailgate and lights damaged.",
      deductible: 500, limit: 25000, depreciation_pct: 20, status: "Open", assigned_to: "jlee",
    }),
    claim({
      id: "CLM-2002", policy: "HMP-1002", policyholder: "Okafor & Sons, LLC", product: "Home",
      policy_start: "2024-02-15", loss_date: "2026-10-12", reported_date: "2026-10-14", loss_type: "Water damage",
      description: "Burst pipe in the office kitchen; flooring and cabinets soaked.",
      deductible: 1000, limit: 150000, depreciation_pct: 10, status: "Open", assigned_to: "mchen",
    }),
    claim({
      id: "CLM-2003", policy: "HMP-1003", policyholder: "Priya Raman", product: "Auto",
      policy_start: "2026-10-01", loss_date: "2026-10-25", reported_date: "2026-10-26", loss_type: "Theft",
      description: "Vehicle stolen from a station car park; recovered with the stereo and wheels missing.",
      deductible: 250, limit: 18000, depreciation_pct: 0, status: "Open", assigned_to: "jlee",
    }),
    claim({
      id: "CLM-2004", policy: "HMP-1004", policyholder: "Luis Ortega", product: "Renters",
      policy_start: "2025-01-10", loss_date: "2026-08-15", reported_date: "2026-10-30", loss_type: "Theft",
      description: "Laptop and camera taken during a break-in while away.",
      deductible: 250, limit: 30000, depreciation_pct: 15, status: "Open", assigned_to: "jlee",
    }),
    claim({
      id: "CLM-2005", policy: "HMP-1005", policyholder: "Grace Kim", product: "Home",
      policy_start: "2023-05-20", loss_date: "2026-09-28", reported_date: "2026-09-29", loss_type: "Storm",
      description: "Storm tore shingles off the roof; debris in the garden.",
      deductible: 1000, limit: 300000, depreciation_pct: 10, status: "In review", assigned_to: "mchen",
      lines: [
        line("Parts", "Roof shingles", 1, 3200), line("Labour", "Roofer", 24, 65), line("Other", "Debris removal", 1, 450),
      ],
      payable: 3890,
    }),
    claim({
      id: "CLM-2006", policy: "HMP-1006", policyholder: "Tom Becker", product: "Auto",
      policy_start: "2024-11-11", loss_date: "2026-10-02", reported_date: "2026-10-02", loss_type: "Glass",
      description: "Stone chip spread across the windshield.",
      deductible: 100, limit: 20000, depreciation_pct: 0, status: "Approved", assigned_to: "mchen",
      lines: [line("Parts", "Windshield", 1, 380), line("Labour", "Fitting", 1, 60)],
      payable: 340,
      screen: { result: "Clear", reasons: [], signature: "Parts|Windshield|1|380\nLabour|Fitting|1|60",
        checked_by: "mchen", checked_at: "2026-10-05T10:12:00" },
      decision: { action: "approved", by: "mchen", at: "2026-10-05T10:20:00", payment_ref: "PAY-2006" },
    }),
    claim({
      id: "CLM-2007", policy: "HMP-1007", policyholder: "Aisha Bello", product: "Auto",
      policy_start: "2022-03-03", loss_date: "2026-09-14", reported_date: "2026-09-15", loss_type: "Collision",
      description: "Damage from a track day at a racing circuit.",
      deductible: 500, limit: 22000, depreciation_pct: 10, status: "Denied", assigned_to: "spatel",
      decision: { action: "denied", by: "spatel", at: "2026-09-20T15:02:00", reason: "Not covered",
        note: "Motorsport use is excluded." },
    }),
    claim({
      id: "CLM-2008", policy: "HMP-1008", policyholder: "Marta Novak", product: "Home",
      policy_start: "2025-12-01", loss_date: "2026-10-30", reported_date: "2026-10-31", loss_type: "Fire",
      description: "Kitchen fire from a pan; cabinets destroyed, smoke through the ground floor.",
      deductible: 2500, limit: 400000, depreciation_pct: 10, status: "Referred", assigned_to: "spatel",
      lines: [
        line("Parts", "Kitchen cabinets", 1, 14000), line("Labour", "Carpentry", 80, 70),
        line("Other", "Smoke cleaning", 1, 2400),
      ],
      payable: 18100,
      screen: { result: "Clear", reasons: [],
        signature: "Parts|Kitchen cabinets|1|14000\nLabour|Carpentry|80|70\nOther|Smoke cleaning|1|2400",
        checked_by: "jlee", checked_at: "2026-11-02T09:40:00" },
      referred_to: "spatel",
      notes: [{ at: "2026-11-02T09:45:00", by: "jlee", text: "Over my authority; referred for supervisor approval." }],
    }),
  ];
}

const SETTINGS = { default_status: "All", mine_only: false, confirm_close: true };

module.exports = { USERS, claims, SETTINGS };
