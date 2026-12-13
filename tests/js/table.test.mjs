import assert from "node:assert/strict";
import { test } from "node:test";

import { Selection, hitKey, parseHitKey } from "../../src/blastkit/static/blastkit/viz/selection.js";
import { selectionText } from "../../src/blastkit/static/blastkit/viz/sidebar.js";
import { jsonStore } from "../../src/blastkit/static/blastkit/viz/storage.js";
import {
  DEFAULT_SORT,
  cellTexts,
  countText,
  filterHits,
  nextSort,
  sortHits,
  windowRange,
} from "../../src/blastkit/static/blastkit/viz/table.js";

const hit = (num, id, description, bitScore, evalue, identity, queryCover, length) => ({
  num, id, description, summary: { bitScore, evalue, identity, queryCover, length },
});
const HITS = [
  hit(1, "ZF1", "Danio rerio lnc", 900, 0, 100, 100, 534),
  hit(2, "ZF2", "Danio rerio other", 300, 1e-80, 92.5, 60, 2000),
  hit(3, "HS1", "Homo sapiens", 300, 1e-80, 85, 40, 120),
  hit(4, "MM1", "Mus musculus", 50, 0.002, 70.2, 12.4, 800),
];
const nums = (hits) => hits.map((h) => h.num);

test("nextSort: best first, reversed, back to BLAST's order", () => {
  let s = nextSort(DEFAULT_SORT, "evalue");
  assert.deepEqual(s, { key: "evalue", dir: "asc" });
  s = nextSort(s, "evalue");
  assert.deepEqual(s, { key: "evalue", dir: "desc" });
  assert.deepEqual(nextSort(s, "evalue"), DEFAULT_SORT);
  assert.deepEqual(nextSort(s, "bitScore"), { key: "bitScore", dir: "desc" });
  assert.deepEqual(nextSort(s, "num"), DEFAULT_SORT);
  assert.deepEqual(nextSort(s, "nope"), DEFAULT_SORT);
});

test("sortHits: ties keep BLAST's order; input not changed", () => {
  assert.deepEqual(nums(sortHits(HITS, { key: "bitScore", dir: "desc" })), [1, 2, 3, 4]);
  assert.deepEqual(nums(sortHits(HITS, { key: "bitScore", dir: "asc" })), [4, 2, 3, 1]);
  assert.deepEqual(nums(sortHits(HITS, { key: "length", dir: "desc" })), [2, 4, 1, 3]);
  assert.deepEqual(nums(sortHits(HITS, { key: "evalue", dir: "desc" })), [4, 2, 3, 1]);
  assert.deepEqual(nums(sortHits([...HITS].reverse(), DEFAULT_SORT)), [1, 2, 3, 4]);
  assert.deepEqual(nums(HITS), [1, 2, 3, 4]);
});

test("filterHits: each condition, empty values mean any", () => {
  assert.deepEqual(nums(filterHits(HITS, {})), [1, 2, 3, 4]);
  assert.deepEqual(nums(filterHits(HITS, { maxEvalue: "1e-50" })), [1, 2, 3]);
  assert.deepEqual(nums(filterHits(HITS, { maxEvalue: "0.001" })), [1, 2, 3]);
  assert.deepEqual(nums(filterHits(HITS, { maxEvalue: "" })), [1, 2, 3, 4]);
  assert.deepEqual(nums(filterHits(HITS, { minIdentity: "90" })), [1, 2]);
  assert.deepEqual(nums(filterHits(HITS, { minCover: 50 })), [1, 2]);
  assert.deepEqual(nums(filterHits(HITS, { text: "danio OTHER" })), [2]);
  assert.deepEqual(nums(filterHits(HITS, { text: "hs1" })), [3]);
  assert.deepEqual(nums(filterHits(HITS, { minIdentity: "80", text: "danio" })), [1, 2]);
});

test("filter and sort 5,000 hits within 100 ms", () => {
  const many = Array.from({ length: 5000 }, (_, i) =>
    hit(i + 1, `id${i}`, `description ${i % 97}`, (i * 7919) % 1000, 10 ** -(i % 200), i % 100, (i * 31) % 100, i)
  );
  const start = performance.now();
  sortHits(filterHits(many, { minIdentity: "20", text: "description" }), { key: "evalue", dir: "asc" });
  assert.ok(performance.now() - start < 100);
});

test("windowRange: rows near the viewport, clamped", () => {
  assert.deepEqual(windowRange(0, 900, 30, 1000, 0), [0, 30]);
  assert.deepEqual(windowRange(-3000, 900, 30, 1000, 10), [90, 140]);
  assert.deepEqual(windowRange(2000, 900, 30, 1000, 10), [0, 0]); // below the viewport
  assert.deepEqual(windowRange(-40000, 900, 30, 1000, 10), [1000, 1000]); // above it
  assert.deepEqual(windowRange(0, 900, 0, 10), [0, 0]);
});

test("cellTexts and countText", () => {
  assert.deepEqual(cellTexts(HITS[3]), {
    score: "50.0", evalue: "0.002", identity: "70.2%", queryCover: "12%", length: "800",
  });
  assert.equal(cellTexts(HITS[0]).evalue, "0.0");
  assert.equal(countText(4, 4), "Showing all 4 hits");
  assert.equal(countText(1, 1), "Showing all 1 hit");
  assert.equal(countText(2, 500), "Showing 2 of 500 hits");
});

function memory() {
  const map = new Map();
  return { getItem: (k) => (map.has(k) ? map.get(k) : null), setItem: (k, v) => map.set(k, String(v)), removeItem: (k) => map.delete(k) };
}

test("Selection: set, toggle, clear, saved per job, listeners", () => {
  const backend = memory();
  const store = jsonStore("sessionStorage", backend);
  const sel = new Selection(store, "job1");
  const calls = [];
  const unsubscribe = sel.subscribe((s) => calls.push(s.size));
  sel.set([[0, 1], [0, 2], [1, 5]], true);
  sel.toggle(0, 2);
  assert.equal(sel.has(0, 1), true);
  assert.equal(sel.has(0, 2), false);
  assert.deepEqual(sel.items(), [[0, 1], [1, 5]]);
  assert.equal(sel.set([[0, 1]], true), false); // no change, no event
  assert.deepEqual(calls, [3, 2]);
  assert.deepEqual(new Selection(store, "job1").items(), [[0, 1], [1, 5]]);
  assert.equal(new Selection(store, "job2").size, 0);
  sel.clear();
  sel.clear();
  assert.deepEqual(calls, [3, 2, 0]);
  unsubscribe();
  sel.toggle(0, 9);
  assert.equal(calls.length, 3);
  backend.setItem("blastkit:selection:job3", '"junk"');
  assert.equal(new Selection(store, "job3").size, 0);
  assert.equal(new Selection(null, "x").size, 0);
  assert.deepEqual(parseHitKey(hitKey(2, 40)), [2, 40]);
});

test("selectionText", () => {
  assert.equal(selectionText(0), "No hits selected");
  assert.equal(selectionText(1), "1 hit selected");
  assert.equal(selectionText(3), "3 hits selected");
});
