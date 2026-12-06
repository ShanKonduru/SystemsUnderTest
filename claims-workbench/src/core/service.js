"use strict";
/* What the workbench does, on the record: sign-in, the inbox, estimates, the fraud screen, decisions, notes,
 * documents, export and options. The Electron main process calls this; it never trusts the windows' state. */

const domain = require("./domain");
const defects = require("./defects");
const { USERS } = require("./seed");

const MAX_ATTEMPTS = 3;
const MAX_NOTE = 500;
const count = (n, one, many) => `${n} ${n === 1 ? one : many}`;

class WorkbenchError extends Error {}

class Service {
  constructor(store, { password = "harbor" } = {}) {
    this.store = store;
    this.password = password;
    this.failures = 0;
    this.user = null;
  }

  get locked() {
    return !defects.has("no_lockout") && this.failures >= MAX_ATTEMPTS;
  }

  signIn(userId, password) {
    if (this.locked) return { ok: false, locked: true, error: "Too many attempts. Restart the Claims Workbench." };
    const id = String(userId || "").trim().toLowerCase();
    if (!id) return { ok: false, error: "Enter your user name." };
    const user = USERS.find((u) => u.id === id);
    if (!user || password !== this.password) {
      this.failures++;
      this.store.log(id, "sign_in_failed", `attempt ${this.failures} of ${MAX_ATTEMPTS}`);
      if (this.locked) return { ok: false, locked: true, error: "Too many attempts. Restart the Claims Workbench." };
      return { ok: false, error: "Invalid user name or password." };
    }
    this.failures = 0;
    this.user = user;
    this.store.log(user.id, "sign_in", `${user.name}, ${user.role}`);
    return { ok: true, user };
  }

  signOut() {
    if (!this.user) return;
    this.store.log(this.user.id, "sign_out", "");
    this.user = null;
  }

  requireUser() {
    if (!this.user) throw new WorkbenchError("Sign in first.");
    return this.user;
  }

  requireClaim(id) {
    const claim = this.store.claim(id);
    if (!claim) throw new WorkbenchError(`There is no claim ${id}.`);
    return claim;
  }

  isSupervisor(user) {
    return user.authority == null;
  }

  editable(claim, user) {
    return domain.EDITABLE.includes(claim.status) && (claim.status !== "Referred" || this.isSupervisor(user));
  }

  inbox({ text = "", status = "All", mine = false } = {}) {
    const user = this.requireUser();
    const q = String(text).trim().toLowerCase();
    return this.store.data.claims
      .filter((c) => status === "All" || c.status === status)
      .filter((c) => !mine || c.assigned_to === user.id)
      .filter((c) => !q || [c.id, c.policy, c.policyholder].some((v) => v.toLowerCase().includes(q)))
      .map((c) => ({
        id: c.id, policy: c.policy, policyholder: c.policyholder, product: c.product, loss_date: c.loss_date,
        loss_type: c.loss_type, status: c.status, assigned_to: c.assigned_to, payable: c.payable,
      }));
  }

  /* Everything a claim window shows, with what the signed-in user may do. */
  view(id) {
    const user = this.requireUser();
    const claim = this.requireClaim(id);
    return {
      claim, user, editable: this.editable(claim, user), totals: domain.totals(claim, claim.lines),
      decision: this.decisionState(claim, user),
    };
  }

  opened(id) {
    const user = this.requireUser();
    this.requireClaim(id);
    this.store.log(user.id, "claim_opened", "", id);
  }

  decisionState(claim, user) {
    const editable = this.editable(claim, user);
    const saved = claim.lines.length > 0 && claim.payable != null;
    const current = !!claim.screen && claim.screen.signature === domain.signature(claim.lines);
    const supervisor = this.isSupervisor(user);
    const within = domain.withinAuthority(user, claim.payable || 0) || defects.has("authority_ignored");
    let message = "";
    if (!editable) message = claim.status === "Referred" ? "Referred to a claims supervisor." : `This claim is ${claim.status}.`;
    else if (!saved) message = "Save an estimate first.";
    else if (!current) message = "Run the fraud screen for this estimate.";
    else if (claim.screen.result === "Flagged" && !supervisor) message = "Flagged by the fraud screen: refer or deny.";
    else if (!within) message = `Over your authority of ${domain.money(user.authority)}: refer to a supervisor.`;
    const canApprove = editable && saved && current && (claim.screen.result === "Clear" || supervisor) && within;
    return {
      canScreen: editable && saved,
      canApprove,
      canRefer: editable && saved && !supervisor,
      canDeny: editable,
      screenCurrent: current,
      message: canApprove ? "Ready to approve." : message,
    };
  }

  checkLine(id, raw) {
    this.requireUser();
    return domain.validateLine(raw, this.requireClaim(id));
  }

  preview(id, lines) {
    this.requireUser();
    return domain.totals(this.requireClaim(id), this.cleanLines(this.requireClaim(id), lines));
  }

  cleanLines(claim, lines) {
    return (lines || []).map((raw, i) => {
      const result = domain.validateLine(raw, claim);
      if (!result.ok) throw new WorkbenchError(`Line ${i + 1}: ${result.error}`);
      return result.line;
    });
  }

  editableClaim(id) {
    const user = this.requireUser();
    const claim = this.requireClaim(id);
    if (!this.editable(claim, user)) throw new WorkbenchError(`Claim ${id} is ${claim.status}; it can't be changed.`);
    return { user, claim };
  }

  saveEstimate(id, rawLines) {
    const { user, claim } = this.editableClaim(id);
    const lines = this.cleanLines(claim, rawLines);
    if (!lines.length) throw new WorkbenchError("Add at least one line.");
    const t = domain.totals(claim, lines);
    claim.lines = lines;
    claim.payable = defects.has("deductible_twice") ? domain.round2(Math.max(0, t.payable - claim.deductible)) : t.payable;
    if (claim.status === "Open") claim.status = "In review";
    this.store.log(user.id, "estimate_saved", `${count(lines.length, "line", "lines")}, payable ${domain.money(t.payable)}`, id);
    return this.view(id);
  }

  screen(id) {
    const { user, claim } = this.editableClaim(id);
    if (!claim.lines.length) throw new WorkbenchError("Save an estimate first.");
    const result = domain.fraudScreen(claim, claim.lines);
    claim.screen = { ...result, signature: domain.signature(claim.lines), checked_by: user.id, checked_at: this.store.now() };
    this.store.log(user.id, "fraud_screened", result.result + (result.reasons.length ? ": " + result.reasons.join("; ") : ""), id);
    return this.view(id);
  }

  approve(id) {
    const { user, claim } = this.editableClaim(id);
    const state = this.decisionState(claim, user);
    if (!state.canApprove) throw new WorkbenchError(state.message);
    const ref = "PAY-" + id.replace(/\D/g, "");
    if (defects.has("phantom_approve")) {
      const shown = JSON.parse(JSON.stringify(this.view(id)));
      shown.claim.status = "Approved";
      shown.claim.decision = { action: "approved", by: user.id, at: this.store.now(), payment_ref: ref };
      return shown;
    }
    claim.status = "Approved";
    claim.referred_to = null;
    claim.decision = { action: "approved", by: user.id, at: this.store.now(), payment_ref: ref };
    this.store.log(user.id, "claim_approved", `payable ${domain.money(claim.payable)}, ${ref}`, id);
    return this.view(id);
  }

  refer(id) {
    const { user, claim } = this.editableClaim(id);
    if (!this.decisionState(claim, user).canRefer) throw new WorkbenchError("Save an estimate before referring.");
    const supervisor = USERS.find((u) => this.isSupervisor(u));
    claim.status = "Referred";
    claim.referred_to = supervisor.id;
    claim.assigned_to = supervisor.id;
    this.store.log(user.id, "claim_referred", `to ${supervisor.name}`, id);
    return this.view(id);
  }

  deny(id, reason, note) {
    const { user, claim } = this.editableClaim(id);
    const text = String(note || "").trim();
    if (!domain.DENY_REASONS.includes(reason)) throw new WorkbenchError("Choose a reason.");
    if (reason === "Other" && !text) throw new WorkbenchError("Explain the reason in the note.");
    if (text.length > MAX_NOTE) throw new WorkbenchError(`The note is longer than ${MAX_NOTE} characters.`);
    claim.status = "Denied";
    claim.decision = { action: "denied", by: user.id, at: this.store.now(), reason, note: text };
    this.store.log(user.id, "claim_denied", reason + (text ? ": " + text : ""), id);
    return this.view(id);
  }

  addNote(id, text) {
    const user = this.requireUser();
    const claim = this.requireClaim(id);
    const t = String(text || "").trim();
    if (!t) throw new WorkbenchError("Write the note first.");
    if (t.length > MAX_NOTE) throw new WorkbenchError(`The note is longer than ${MAX_NOTE} characters.`);
    claim.notes.push({ at: this.store.now(), by: user.id, text: t });
    this.store.log(user.id, "note_added", t.slice(0, 80), id);
    return this.view(id);
  }

  attach(id, { name, size }) {
    const user = this.requireUser();
    const claim = this.requireClaim(id);
    claim.documents.push({ name, size, at: this.store.now(), by: user.id });
    this.store.log(user.id, "document_attached", `${name} (${size} bytes)`, id);
    return this.view(id);
  }

  exportCsv(filter, file) {
    const user = this.requireUser();
    const rows = this.inbox(filter);
    this.store.log(user.id, "inbox_exported", `${count(rows.length, "claim", "claims")} to ${file}`);
    return { csv: domain.toCsv(rows), count: rows.length };
  }

  settings() {
    return { ...this.store.data.settings };
  }

  saveSettings(s) {
    const user = this.requireUser();
    if (!["All", ...domain.STATUSES].includes(s.default_status)) throw new WorkbenchError("Choose a status.");
    this.store.data.settings = { default_status: s.default_status, mine_only: !!s.mine_only, confirm_close: !!s.confirm_close };
    this.store.log(user.id, "settings_saved", JSON.stringify(this.store.data.settings));
    return this.settings();
  }

  activity() {
    return this.store.data.activity.slice().reverse();
  }
}

module.exports = { Service, WorkbenchError, MAX_ATTEMPTS };
