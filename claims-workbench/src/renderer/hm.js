/* Harbor Mutual Claims Workbench - UI releases and live drift, in a window.
 *
 * Each page is authored once, as release v1. HM.init() asks the main process for this launch's release, seed and
 * drift generation and rewrites the page: fields swapped, texts (data-t) and labels reworded, some buttons turned
 * into links or <div role="button">, then every id, id reference and data-testid renamed. On a drift the main process
 * sends a new generation and every id is renamed again; behaviour never changes.
 *
 * App code never queries by rendered ids: HM.$(authoredId) returns the element whatever it is called right now,
 * and HM.h() creates elements (dynamic rows carry no ids). CSS must never select by id or data-testid.
 */
(function () {
  "use strict";

  const ID_REFS = ["for", "aria-labelledby", "aria-describedby", "aria-controls"];

  const HM = {
    config: null, naming: null,
    reg: Object.create(null),       // authored id -> element
    testids: Object.create(null),   // authored id -> authored data-testid
    refs: [],                       // [element, attribute, authored ids]

    async init() {
      const cfg = await window.wb.config();
      HM.config = cfg;
      HM.naming = HMReleaseCore.naming(cfg.rules, cfg.release, cfg.seed, cfg.generation);
      HM.apply(document);
      window.wb.on("drift", function (generation) { HM.drift(generation); });
      return cfg;
    },

    apply(root) {
      const n = HM.naming;
      root.querySelectorAll("[id]").forEach(function (el) {
        HM.reg[el.id] = el;
        if (el.hasAttribute("data-testid")) HM.testids[el.id] = el.getAttribute("data-testid");
      });
      n.swaps.forEach(function (pair) {
        const x = HM.reg[pair[0]], y = HM.reg[pair[1]];
        if (!x || !y) return;
        const mark = document.createComment("swap");
        x.replaceWith(mark); y.replaceWith(x); mark.replaceWith(y);
      });
      root.querySelectorAll("[data-t]").forEach(function (el) {
        el.textContent = n.text(el.textContent.trim());
        el.removeAttribute("data-t");
      });
      root.querySelectorAll("label").forEach(function (el) {
        if (!el.children.length) el.textContent = n.label(el.textContent.trim());
      });
      Object.keys(n.elements).forEach(function (key) {
        if (HM.reg[key]) HM.reg[key] = retag(HM.reg[key], n.elements[key]);
      });
      ID_REFS.forEach(function (attr) {
        root.querySelectorAll("[" + attr + "]").forEach(function (el) {
          HM.refs.push([el, attr, el.getAttribute(attr).split(/\s+/).filter(Boolean)]);
        });
      });
      HM.rename();
    },

    rename() {
      const n = HM.naming;
      Object.keys(HM.reg).forEach(function (key) {
        const el = HM.reg[key];
        el.id = n.id(key);
        if (HM.testids[key] != null) {
          const t = n.testid(HM.testids[key]);
          if (t) el.setAttribute("data-testid", t); else el.removeAttribute("data-testid");
        }
      });
      HM.refs.forEach(function (r) { r[0].setAttribute(r[1], r[2].map(n.id).join(" ")); });
    },

    drift(generation) {
      const c = HM.config;
      HM.naming = HMReleaseCore.naming(c.rules, c.release, c.seed, generation);
      HM.rename();
    },

    $(orig) { return HM.reg[orig] || null; },
    text(words) { return HM.naming.text(words); },
    label(words) { return HM.naming.label(words); },

    /* h("td", {class: "num", text: "12.00"}, [children]) */
    h(tag, attrs, children) {
      const el = document.createElement(tag);
      Object.keys(attrs || {}).forEach(function (k) {
        const v = attrs[k];
        if (v == null || v === false) return;
        if (k === "text") el.textContent = v;
        else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v === true ? "" : v);
      });
      (children || []).forEach(function (c) { if (c != null) el.append(c); });
      return el;
    },

    money(x) {
      return x == null ? "" : Number(x).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    },

    show(el, on) { el.hidden = !on; },

    /* Tabs: a tablist of role=tab buttons, each with aria-controls naming its panel (authored ids). */
    tabs(tabIds, onSelect) {
      function select(id) {
        tabIds.forEach(function (t) {
          const tab = HM.$(t), on = t === id;
          tab.setAttribute("aria-selected", on ? "true" : "false");
          tab.tabIndex = on ? 0 : -1;
          HM.$("panel-" + t.replace(/^tab-/, "")).hidden = !on;
        });
        if (onSelect) onSelect(id);
      }
      tabIds.forEach(function (t, i) {
        const tab = HM.$(t);
        tab.addEventListener("click", function () { select(t); });
        tab.addEventListener("keydown", function (e) {
          const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
          if (!step) return;
          const next = tabIds[(i + step + tabIds.length) % tabIds.length];
          select(next);
          HM.$(next).focus();
        });
      });
      return select;
    },
  };

  /* v4: a <button> becomes a link or a <div role="button"> that still clicks, focuses and honours `disabled`. */
  function retag(el, kind) {
    const n = document.createElement(kind === "link" ? "a" : "div");
    Array.from(el.attributes).forEach(function (a) {
      if (a.name !== "type" && a.name !== "disabled") n.setAttribute(a.name, a.value);
    });
    while (el.firstChild) n.append(el.firstChild);
    if (kind === "link") n.setAttribute("href", "#");
    else { n.setAttribute("role", "button"); n.setAttribute("tabindex", "0"); }
    Object.defineProperty(n, "disabled", {
      configurable: true,
      get: function () { return n.getAttribute("aria-disabled") === "true"; },
      set: function (v) { if (v) n.setAttribute("aria-disabled", "true"); else n.removeAttribute("aria-disabled"); },
    });
    n.addEventListener("click", function (e) {
      e.preventDefault();
      if (n.disabled) e.stopImmediatePropagation();
    }, true);
    n.addEventListener("keydown", function (e) {
      if (e.key === " " || (e.key === "Enter" && kind !== "link")) { e.preventDefault(); n.click(); }
    });
    el.replaceWith(n);
    return n;
  }

  window.HM = HM;
})();
