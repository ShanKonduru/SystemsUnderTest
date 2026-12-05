/* Harbor Mutual Claims Workbench - how each UI release names things. Shared by the windows (loaded as a script, it
 * sets HMReleaseCore) and by Node (the locator map, the self-test), so the map is exactly what the windows show.
 *
 * v1 keeps the authored ids; v2 renames them (line-qty -> hmLineQty); v3, v4 and every drift give random ids. Random
 * names are a hash of the launch seed, the drift generation and the authored id, so every window of one launch
 * agrees, and --release-seed makes them repeatable. */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.HMReleaseCore = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  function pascal(s) {
    return s.replace(/(^|[-_])([a-z0-9])/g, function (_, __, c) { return c.toUpperCase(); });
  }

  function fnv(text) {
    let h = 0x811c9dc5;
    for (let i = 0; i < text.length; i++) {
      h ^= text.charCodeAt(i);
      h = Math.imul(h, 0x01000193) >>> 0;
    }
    return h >>> 0;
  }

  function token(seed, generation, orig) {
    const a = fnv(seed + ":" + generation + ":" + orig).toString(36);
    const b = fnv(orig + "#" + generation + "#" + seed).toString(36);
    return "_" + (a + b).slice(0, 7);
  }

  /* The names of one release, for one launch (seed) and drift generation (0 = no drift yet). */
  function naming(rules, release, seed, generation) {
    generation = generation || 0;
    const scheme = generation > 0 ? "random" : ((rules.schemes || {})[release] || "authored");
    function rule(kind) { return ((rules[kind] || {})[release]) || null; }
    const text = rule("text") || {};
    const labels = rule("labels") || {};
    return {
      release: release, scheme: scheme, generation: generation, seed: seed,
      id: function (orig) {
        if (scheme === "authored") return orig;
        if (scheme === "renamed") return "hm" + pascal(orig);
        return token(seed, generation, orig);
      },
      testid: function (orig) {
        return generation > 0 || (rules.testid || {})[release] === false ? null : orig;
      },
      text: function (words) { return Object.prototype.hasOwnProperty.call(text, words) ? text[words] : words; },
      label: function (words) { return Object.prototype.hasOwnProperty.call(labels, words) ? labels[words] : words; },
      swaps: rule("swaps") || [],
      elements: rule("elements") || {},
    };
  }

  return { naming: naming, pascal: pascal, token: token };
});
