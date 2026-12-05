/* The main window: sign-in, the claims inbox, activity and options. */
(async function () {
  "use strict";

  const cfg = await HM.init();
  const $ = HM.$, h = HM.h;
  const statusFilter = () => $("filter-status").value;
  let rows = [];
  let sort = { key: "id", dir: 1 };
  let selected = null;
  let user = null;

  $("status-release").textContent = "Release " + cfg.release;

  function say(text) { $("status-text").textContent = text; }

  /* --- sign-in ---------------------------------------------------------------------------------------------- */

  function showSignIn() {
    user = null;
    HM.show($("view-main"), false);
    HM.show($("view-signin"), true);
    $("signin-password").value = "";
    $("signin-error").textContent = "";
    $("signin-user").focus();
  }

  $("signin-form").addEventListener("submit", async function (e) {
    e.preventDefault();
    const result = await window.wb.signIn($("signin-user").value, $("signin-password").value);
    if (!result.ok) {
      $("signin-error").textContent = result.error;
      if (result.locked) {
        $("btn-sign-in").disabled = true;
        $("signin-password").disabled = true;
        return;
      }
      $("signin-password").select();
      $("signin-password").focus();
      return;
    }
    await enter(result.user);
  });

  async function enter(u) {
    user = u;
    const settings = await window.wb.settings();
    $("filter-text").value = "";
    $("filter-status").value = settings.default_status;
    $("filter-mine").checked = settings.mine_only;
    $("status-user").textContent = u.name + " (" + u.role + ")";
    HM.show($("view-signin"), false);
    HM.show($("view-main"), true);
    selectTab("tab-inbox");
    selected = null;
    await loadInbox();
    say("Signed in as " + u.name + ".");
    $("filter-text").focus();
  }

  async function signOut() {
    await window.wb.signOut();
  }

  /* --- inbox ------------------------------------------------------------------------------------------------ */

  function filter() {
    return { text: $("filter-text").value, status: statusFilter(), mine: $("filter-mine").checked };
  }

  async function loadInbox() {
    if (!user) return;
    rows = await window.wb.inbox(filter());
    renderInbox();
  }

  function compare(a, b) {
    const x = a[sort.key], y = b[sort.key];
    if (x === y) return 0;
    if (x == null) return 1;
    if (y == null) return -1;
    return (x < y ? -1 : 1) * sort.dir;
  }

  function renderInbox() {
    const body = $("inbox-rows");
    body.replaceChildren();
    rows.slice().sort(compare).forEach(function (r) {
      const tr = h("tr", {
        tabindex: "0", "data-claim": r.id, class: r.id === selected ? "selected" : null,
        onclick: function () { select(r.id); },
        onfocus: function () { select(r.id); },
        ondblclick: function () { openClaim(r.id); },
        onkeydown: function (e) {
          if (e.key === "Enter") { e.preventDefault(); openClaim(r.id); }
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            const next = e.key === "ArrowDown" ? tr.nextElementSibling : tr.previousElementSibling;
            if (next) { select(next.getAttribute("data-claim")); next.focus(); }
          }
        },
      }, [
        h("td", { text: r.id }), h("td", { text: r.policyholder }), h("td", { text: r.product }),
        h("td", { text: r.loss_date }), h("td", { text: r.loss_type }), h("td", { text: r.status }),
        h("td", { text: r.assigned_to }), h("td", { class: "num", text: HM.money(r.payable) }),
      ]);
      body.append(tr);
    });
    if (selected && !rows.some(function (r) { return r.id === selected; })) selected = null;
    $("status-count").textContent = rows.length + (rows.length === 1 ? " claim" : " claims");
  }

  function select(id) {
    selected = id;
    Array.from($("inbox-rows").children).forEach(function (tr) {
      tr.classList.toggle("selected", tr.getAttribute("data-claim") === id);
    });
  }

  async function openClaim(id) {
    id = id || selected;
    if (!id) { say("Select a claim first."); return; }
    select(id);
    const result = await window.wb.openClaim(id);
    if (result && result.error) { say(result.error); return; }
    say("Opened " + id + ".");
  }

  $("filter-text").addEventListener("input", loadInbox);
  $("filter-status").addEventListener("change", loadInbox);
  $("filter-mine").addEventListener("change", loadInbox);
  $("inbox-table").querySelectorAll("th[data-sort]").forEach(function (th) {
    th.addEventListener("click", function () {
      const key = th.getAttribute("data-sort");
      sort = { key: key, dir: sort.key === key ? -sort.dir : 1 };
      renderInbox();
    });
  });

  async function refresh() {
    await loadInbox();
    say("Inbox refreshed.");
  }

  async function exportInbox() {
    const result = await window.wb.exportInbox(filter());
    if (result.error) { say(result.error); return; }
    if (result.canceled) { say("Export canceled."); return; }
    say("Exported " + result.count + (result.count === 1 ? " claim" : " claims") + " to " + result.file + ".");
  }

  $("btn-open-claim").addEventListener("click", function () { openClaim(null); });
  $("btn-refresh").addEventListener("click", refresh);
  $("btn-export").addEventListener("click", exportInbox);
  $("btn-sign-out").addEventListener("click", signOut);

  /* --- activity --------------------------------------------------------------------------------------------- */

  async function loadActivity() {
    const entries = await window.wb.activity();
    if (entries.error) return;
    $("activity-rows").replaceChildren.apply($("activity-rows"), entries.map(function (a) {
      return h("tr", {}, [
        h("td", { text: a.at.replace("T", " ") }), h("td", { text: a.user }), h("td", { text: a.kind }),
        h("td", { text: a.claim || "" }), h("td", { text: a.detail }),
      ]);
    }));
  }

  const selectTab = HM.tabs(["tab-inbox", "tab-activity"], function (id) {
    if (id === "tab-activity") loadActivity();
  });
  $("btn-refresh-activity").addEventListener("click", loadActivity);

  /* --- options ---------------------------------------------------------------------------------------------- */

  async function openOptions() {
    const s = await window.wb.settings();
    $("opt-default-status").value = s.default_status;
    $("opt-mine").checked = s.mine_only;
    $("opt-confirm-close").checked = s.confirm_close;
    HM.show($("options-dialog"), true);
    $("opt-default-status").focus();
  }

  function closeOptions() {
    HM.show($("options-dialog"), false);
    $("filter-text").focus();
  }

  $("options-form").addEventListener("submit", async function (e) {
    e.preventDefault();
    const result = await window.wb.saveSettings({
      default_status: $("opt-default-status").value, mine_only: $("opt-mine").checked,
      confirm_close: $("opt-confirm-close").checked,
    });
    if (result.error) { say(result.error); return; }
    closeOptions();
    say("Options saved.");
  });
  $("btn-options-cancel").addEventListener("click", closeOptions);
  $("options-dialog").addEventListener("keydown", function (e) { if (e.key === "Escape") closeOptions(); });

  /* --- the main process ------------------------------------------------------------------------------------- */

  window.wb.on("claims-changed", loadInbox);
  window.wb.on("signed-out", showSignIn);
  window.wb.on("menu", function (command) {
    if (!user) return;
    if (command === "export") exportInbox();
    else if (command === "open") openClaim(null);
    else if (command === "find") { selectTab("tab-inbox"); $("filter-text").focus(); $("filter-text").select(); }
    else if (command === "refresh") refresh();
    else if (command === "options") openOptions();
    else if (command === "sign-out") signOut();
  });

  const current = await window.wb.session();
  if (current) await enter(current); else showSignIn();
})();
