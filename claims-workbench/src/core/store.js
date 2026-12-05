"use strict";
/* The system of record: <data>\workbench.json, written atomically (temp file, then rename) after every change. */

const fs = require("fs");
const path = require("path");
const seed = require("./seed");

const FILE = "workbench.json";

class Store {
  constructor(dir, today, clock) {
    this.dir = dir;
    this.file = path.join(dir, FILE);
    this.today = today;
    this.clock = clock || (() => new Date());
    this.data = null;
  }

  /* Loads the record, or seeds it when there is none, it is unreadable, or reset is asked for. */
  static open(dir, today, { reset = false, clock } = {}) {
    const store = new Store(dir, today, clock);
    fs.mkdirSync(dir, { recursive: true });
    let data = null;
    if (!reset && fs.existsSync(store.file)) {
      try { data = JSON.parse(fs.readFileSync(store.file, "utf8")); } catch { data = null; }
    }
    if (data && Array.isArray(data.claims)) {
      store.data = data;
    } else {
      store.data = { version: 1, claims: seed.claims(), settings: { ...seed.SETTINGS }, activity: [] };
      store.log("system", "reset", "Seed data: claims CLM-2001 to CLM-2008");
    }
    return store;
  }

  now() {
    return this.today + "T" + this.clock().toTimeString().slice(0, 8);
  }

  claim(id) {
    return this.data.claims.find((c) => c.id === id) || null;
  }

  log(user, kind, detail, claim) {
    const seq = this.data.activity.length ? this.data.activity[this.data.activity.length - 1].seq + 1 : 1;
    this.data.activity.push({ seq, at: this.now(), user, kind, claim: claim || null, detail: detail || "" });
    this.save();
  }

  save() {
    const tmp = this.file + ".tmp";
    fs.writeFileSync(tmp, JSON.stringify(this.data, null, 2) + "\n", "utf8");
    fs.renameSync(tmp, this.file);
  }
}

module.exports = { Store, FILE };
