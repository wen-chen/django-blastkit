import assert from "node:assert/strict";
import { test } from "node:test";

import { extraCell, extraColumns, formatNumber } from "../../src/blastkit/static/blastkit/viz/data.js";
import { EXTRA_SORT, filterHits, nextSort, searchText, sortHits } from "../../src/blastkit/static/blastkit/viz/table.js";

const COLUMNS = [
  { key: "gene", label: "Gene", type: "text" },
  { key: "expr", label: "Expression", type: "number" },
  { key: "site", label: "Site", type: "link" },
];
const hit = (num, extra) => ({
  num,
  id: `seq${num}`,
  description: "transcript",
  extra,
  summary: { bitScore: 1, evalue: 1, identity: 1, queryCover: 1, length: 1 },
});
const HITS = [
  hit(1, { gene: "tp53", expr: 2.5, site: { text: "TP53 page", url: "/tp53" } }),
  hit(2, { gene: "sox2" }),
  hit(3, { expr: 10 }),
  hit(4, undefined),
];

test("extraColumns: report columns, or none", () => {
  assert.deepEqual(extraColumns({ columns: COLUMNS }), COLUMNS);
  assert.deepEqual(extraColumns({}), []);
  assert.deepEqual(extraColumns(null), []);
  assert.deepEqual(extraColumns({ columns: "x" }), []);
});

test("formatNumber matches the server", () => {
  const cases = [
    [3, "3"],
    [12.5, "12.5"],
    [1 / 3, "0.333333"],
    [1.2345e-5, "1.2345e-05"],
    [1e-5, "1e-05"],
    [1234567.5, "1.23457e+06"],
    [1e7, "10000000"],
    [-2.5e-7, "-2.5e-07"],
    [1e20, "1e+20"],
  ];
  for (const [value, text] of cases) assert.equal(formatNumber(value), text, String(value));
});

test("extraCell: text, number, link, missing", () => {
  assert.deepEqual(extraCell(COLUMNS[0], HITS[0]), { text: "tp53", url: null });
  assert.deepEqual(extraCell(COLUMNS[1], HITS[0]), { text: "2.5", url: null });
  assert.deepEqual(extraCell(COLUMNS[2], HITS[0]), { text: "TP53 page", url: "/tp53" });
  assert.deepEqual(extraCell(COLUMNS[2], hit(9, { site: { url: "/x" } })), { text: "/x", url: "/x" });
  assert.deepEqual(extraCell(COLUMNS[1], HITS[1]), { text: "", url: null });
  assert.deepEqual(extraCell(COLUMNS[0], HITS[3]), { text: "", url: null });
});

test("number columns sort best (largest) first, missing values last", () => {
  const key = `${EXTRA_SORT}expr`;
  const sort = nextSort({ key: "num", dir: "asc" }, key);
  assert.deepEqual(sort, { key, dir: "desc" });
  assert.deepEqual(sortHits(HITS, sort).map((h) => h.num), [3, 1, 2, 4]);
  const reversed = nextSort(sort, key);
  assert.deepEqual(sortHits(HITS, reversed).map((h) => h.num), [1, 3, 2, 4]);
  assert.deepEqual(nextSort(reversed, key), { key: "num", dir: "asc" });
  assert.deepEqual(nextSort(sort, "unknown"), { key: "num", dir: "asc" });
});

test("the text filter searches the extra columns", () => {
  assert.equal(searchText(HITS[0], COLUMNS), "seq1 transcript tp53 2.5 tp53 page");
  assert.equal(searchText(HITS[3], COLUMNS), "seq4 transcript");
  assert.deepEqual(filterHits(HITS, { text: "SOX2" }, COLUMNS).map((h) => h.num), [2]);
  assert.deepEqual(filterHits(HITS, { text: "page" }, COLUMNS).map((h) => h.num), [1]);
  assert.deepEqual(filterHits(HITS, { text: "sox2" }).map((h) => h.num), []);
});
