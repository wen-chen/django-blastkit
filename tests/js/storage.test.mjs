import assert from "node:assert/strict";
import { test } from "node:test";

import { jsonStore, sectionOpen, withSection } from "../../src/blastkit/static/blastkit/viz/storage.js";
import { currentIndex, filterQueries } from "../../src/blastkit/static/blastkit/viz/sidebar.js";

function memory() {
  const map = new Map();
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
  };
}

test("jsonStore: round trip, fallback, broken JSON", () => {
  const backend = memory();
  const store = jsonStore("localStorage", backend);
  assert.equal(store.get("a", 1), 1);
  assert.equal(store.set("a", { b: 2 }), true);
  assert.deepEqual(store.get("a"), { b: 2 });
  backend.setItem("bad", "{");
  assert.equal(store.get("bad", "x"), "x");
});

test("jsonStore: no storage available (Node, private mode)", () => {
  const store = jsonStore("localStorage");
  assert.equal(store.get("a", 3), 3);
  assert.equal(store.set("a", 1), false);
  const full = jsonStore("x", { ...memory(), setItem: () => { throw new Error("quota"); } });
  assert.equal(full.set("a", 1), false);
});

test("section state", () => {
  let state = withSection(null, "hits", false);
  state = withSection(state, "alignments", 1);
  assert.deepEqual(state, { hits: false, alignments: true });
  assert.equal(sectionOpen(state, "hits"), false);
  assert.equal(sectionOpen(state, "lengths"), undefined);
  assert.equal(sectionOpen("junk", "hits"), undefined);
});

test("filterQueries: case-insensitive, every word must match", () => {
  const items = [{ text: "seq1 Danio rerio" }, { text: "SEQ2 Homo sapiens" }, { text: "x" }];
  assert.deepEqual(filterQueries(items, "seq"), [0, 1]);
  assert.deepEqual(filterQueries(items, "seq homo"), [1]);
  assert.deepEqual(filterQueries(items, "  "), [0, 1, 2]);
});

test("currentIndex: last section above the line", () => {
  assert.equal(currentIndex([100, 900, 1800], 200), 0);
  assert.equal(currentIndex([-500, 150, 900], 200), 1);
  assert.equal(currentIndex([-900, -500, -10], 200), 2);
  assert.equal(currentIndex([], 200), 0);
});
