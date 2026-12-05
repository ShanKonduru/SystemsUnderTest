/* A claim window: summary, estimate, fraud screen and decision, notes and documents. */
(async function () {
  "use strict";

  await HM.init();
  const $ = HM.$, h = HM.h;
  const id = new URLSearchParams(window.location.search).get("id");
  document.title = HM.text("{claim} - Claim details").replace("{claim}", id);

  let view = null;
  let lines = [];
  let dirty = false;

  const selectTab = HM.tabs(["tab-summary", "tab-estimate", "tab-decision", "tab-notes"]);

  function setDirty(on) {
    dirty = on;
    window.wb.setDirty(on);
  }

  function copy(ls) { return ls.map(function (l) { return Object.assign({}, l); }); }

  /* --- render ----------------------------------------------------------------------------------------------- */

  function render(v) {
    view = v;
    const c = v.claim;
    $("claim-heading").textContent = c.id + " · " + c.policyholder;
    $("claim-status").textContent = c.status;
    $("claim-status").setAttribute("data-status", c.status);
    const fields = {
      "sum-policy": c.policy, "sum-policyholder": c.policyholder, "sum-product": c.product,
      "sum-policy-start": c.policy_start, "sum-loss-date": c.loss_date, "sum-reported": c.reported_date,
      "sum-loss-type": c.loss_type, "sum-assigned": c.assigned_to, "sum-deductible": HM.money(c.deductible),
      "sum-limit": HM.money(c.limit), "sum-depreciation": c.depreciation_pct + "%",
      "sum-payment-ref": c.decision && c.decision.payment_ref ? c.decision.payment_ref : "", "sum-description": c.description,
    };
    Object.keys(fields).forEach(function (k) { $(k).value = fields[k]; });
    $("line-category").querySelector("option:nth-child(3)").disabled = c.product !== "Auto";
    ["line-category", "line-description", "line-qty", "line-unit", "btn-add-line"].forEach(function (k) {
      $(k).disabled = !v.editable;
    });
    renderLines();
    renderDecision();
    renderNotes();
  }

  async function renderLines() {
    const body = $("estimate-rows");
    body.replaceChildren();
    lines.forEach(function (l, i) {
      const remove = h("button", {
        type: "button", class: "link", "aria-label": "Remove line " + (i + 1), text: HM.text("Remove"),
        onclick: function () { lines.splice(i, 1); setDirty(true); renderLines(); },
      });
      remove.disabled = !view.editable;
      body.append(h("tr", {}, [
        h("td", { text: l.category }), h("td", { text: l.description }), h("td", { class: "num", text: String(l.qty) }),
        h("td", { class: "num", text: HM.money(l.unit) }), h("td", { class: "num", text: HM.money(l.amount) }),
        h("td", {}, [remove]),
      ]));
    });
    const t = await window.wb.preview(id, lines);
    if (t.error) return;
    $("est-gross").value = HM.money(t.gross);
    $("est-depreciation").value = HM.money(t.depreciation);
    $("est-net").value = HM.money(t.net);
    $("est-deductible").value = HM.money(t.deductible);
    $("est-payable").value = HM.money(t.payable);
    $("btn-save-estimate").disabled = !view.editable || !dirty || !lines.length;
    $("btn-discard").disabled = !dirty;
    renderDecision();
  }

  function renderDecision() {
    const c = view.claim, d = view.decision;
    $("decision-payable").textContent = c.payable == null ? "–" : HM.money(c.payable);
    $("decision-authority").textContent = view.user.authority == null
      ? "Your authority: no limit" : "Your authority: " + HM.money(view.user.authority);
    $("btn-run-screen").disabled = !d.canScreen || dirty;
    $("btn-approve").disabled = !d.canApprove || dirty;
    $("btn-refer").disabled = !d.canRefer || dirty;
    $("btn-deny").disabled = !d.canDeny;
    if (!$("screen-progress").hidden) return;
    if (!c.screen) $("screen-result").textContent = "Not screened.";
    else if (!d.screenCurrent) $("screen-result").textContent = "Out of date: the estimate changed.";
    else $("screen-result").textContent = c.screen.result;
    $("screen-reasons").replaceChildren.apply($("screen-reasons"),
      (c.screen && d.screenCurrent ? c.screen.reasons : []).map(function (r) { return h("li", { text: r }); }));
    if (dirty) $("decision-message").textContent = "Save the estimate first.";
    else if (c.status === "Approved") $("decision-message").textContent = "Approved: payment " + c.decision.payment_ref + ".";
    else if (c.status === "Denied") $("decision-message").textContent = "Denied: " + c.decision.reason + ".";
    else $("decision-message").textContent = d.message;
  }

  function renderNotes() {
    const c = view.claim;
    $("notes-list").replaceChildren.apply($("notes-list"), c.notes.slice().reverse().map(function (n) {
      return h("li", {}, [h("span", { class: "muted", text: n.at.replace("T", " ") + " · " + n.by }), h("p", { text: n.text })]);
    }));
    $("docs-rows").replaceChildren.apply($("docs-rows"), c.documents.map(function (doc) {
      return h("tr", {}, [h("td", { text: doc.name }), h("td", { class: "num", text: String(doc.size) }), h("td", { text: doc.by })]);
    }));
  }

  async function load() {
    const v = await window.wb.view(id);
    if (v.error) { $("claim-heading").textContent = v.error; return; }
    lines = copy(v.claim.lines);
    render(v);
  }

  /* --- estimate --------------------------------------------------------------------------------------------- */

  const FIELD = { category: "line-category", description: "line-description", qty: "line-qty", unit: "line-unit" };

  $("btn-add-line").addEventListener("click", async function () {
    const raw = {
      category: $("line-category").value, description: $("line-description").value,
      qty: $("line-qty").value, unit: $("line-unit").value,
    };
    const result = await window.wb.checkLine(id, raw);
    if (result.error || !result.ok) {
      $("line-error").textContent = result.error;
      if (result.field) $(FIELD[result.field]).focus();
      return;
    }
    $("line-error").textContent = "";
    lines.push(result.line);
    setDirty(true);
    $("line-description").value = "";
    $("line-qty").value = "";
    $("line-unit").value = "";
    $("estimate-message").textContent = "";
    await renderLines();
    $("line-description").focus();
  });

  $("btn-save-estimate").addEventListener("click", async function () {
    const v = await window.wb.saveEstimate(id, lines);
    if (v.error) { $("estimate-message").textContent = v.error; return; }
    setDirty(false);
    lines = copy(v.claim.lines);
    render(v);
    $("estimate-message").textContent = "Estimate saved.";
  });

  $("btn-discard").addEventListener("click", function () {
    lines = copy(view.claim.lines);
    setDirty(false);
    $("estimate-message").textContent = "Changes discarded.";
    renderLines();
  });

  /* --- fraud screen and decision ---------------------------------------------------------------------------- */

  $("btn-run-screen").addEventListener("click", async function () {
    $("btn-run-screen").disabled = true;
    $("btn-approve").disabled = true;
    HM.show($("screen-progress"), true);
    $("screen-result").textContent = "Screening…";
    $("screen-reasons").replaceChildren();
    const v = await window.wb.screen(id);
    HM.show($("screen-progress"), false);
    if (v.error) { $("screen-result").textContent = v.error; renderDecision(); return; }
    render(v);
  });

  async function decide(promise, done) {
    const v = await promise;
    if (v.error) { $("decision-message").textContent = v.error; return false; }
    render(v);
    if (done) $("decision-message").textContent = done(v);
    return true;
  }

  $("btn-approve").addEventListener("click", function () { decide(window.wb.approve(id)); });
  $("btn-refer").addEventListener("click", function () {
    decide(window.wb.refer(id), function () { return "Referred to a claims supervisor."; });
  });

  function closeDeny() {
    HM.show($("deny-dialog"), false);
    $("btn-deny").focus();
  }

  $("btn-deny").addEventListener("click", function () {
    $("deny-reason").value = "";
    $("deny-note").value = "";
    $("deny-error").textContent = "";
    HM.show($("deny-dialog"), true);
    $("deny-reason").focus();
  });
  $("deny-form").addEventListener("submit", async function (e) {
    e.preventDefault();
    const v = await window.wb.deny(id, $("deny-reason").value, $("deny-note").value);
    if (v.error) { $("deny-error").textContent = v.error; return; }
    HM.show($("deny-dialog"), false);
    render(v);
  });
  $("btn-cancel-deny").addEventListener("click", closeDeny);
  $("deny-dialog").addEventListener("keydown", function (e) { if (e.key === "Escape") closeDeny(); });

  /* --- notes and documents ---------------------------------------------------------------------------------- */

  $("btn-add-note").addEventListener("click", async function () {
    const v = await window.wb.addNote(id, $("note-text").value);
    if (v.error) { $("note-error").textContent = v.error; return; }
    $("note-error").textContent = "";
    $("note-text").value = "";
    view = v;
    renderNotes();
  });

  $("btn-attach").addEventListener("click", async function () {
    const v = await window.wb.attach(id);
    if (v.error) { $("note-error").textContent = v.error; return; }
    if (v.canceled) return;
    view = v;
    renderNotes();
  });

  /* --- closing: an unsaved estimate asks first (the Close button, the window's X, or quitting the app) ----------- */

  function askDiscard() {
    HM.show($("discard-dialog"), true);
    $("btn-keep-editing").focus();
  }

  function keepEditing() {
    HM.show($("discard-dialog"), false);
    selectTab("tab-estimate");
  }

  $("btn-close-claim").addEventListener("click", async function () {
    if (dirty && (await window.wb.settings()).confirm_close) askDiscard();
    else window.wb.closeWindow();
  });
  $("btn-confirm-discard").addEventListener("click", function () { window.wb.closeWindow(true); });
  $("btn-keep-editing").addEventListener("click", keepEditing);
  $("discard-dialog").addEventListener("keydown", function (e) { if (e.key === "Escape") keepEditing(); });
  window.wb.on("confirm-close", askDiscard);

  await load();
  selectTab("tab-summary");
})();
