import assert from "node:assert/strict";
import { test } from "node:test";

import {
  HSP,
  ReportError,
  bestHsp,
  databaseTitles,
  coveredLength,
  hitRange,
  hitSummary,
  hspObject,
  indexReport,
  isReverse,
  loadReport,
  queryRange,
  validateReport,
} from "../../src/blastkit/static/blastkit/viz/data.js";

//         bit    evalue  id  pos   gaps len qf  qt   hf   ht  qfr hfr score
const H1 = [180.5, 1e-50, 95, null, 2, 100, 1, 100, 201, 300, 1, 1, 200];
const H2 = [50.2, 1e-5, 40, null, 0, 50, 151, 200, 90, 41, 1, -1, 54];

function report() {
  return {
    format: 4,
    job: "x",
    program: "blastn",
    queries: [
      {
        index: 0,
        id: "q1",
        description: "",
        length: 200,
        anchor: "query-1",
        hits: [{ num: 1, id: "s1", description: "", length: 400, url: null, hsps: [H2, H1] }],
      },
      { index: 1, id: "q2", description: "", length: 50, anchor: "query-2", hits: [] },
    ],
  };
}

test("validateReport accepts report.json format 2", () => {
  assert.equal(validateReport(report()).queries.length, 2);
});

test("validateReport rejects broken data", () => {
  const cases = [
    null,
    { format: 1, queries: [] },
    { format: 1 },
    (() => { const r = report(); r.queries[1].index = 5; return r; })(),
    (() => { const r = report(); r.queries[0].hits[0].hsps = []; return r; })(),
    (() => { const r = report(); r.queries[0].hits[0].hsps[0] = [1, 2]; return r; })(),
    (() => { const r = report(); delete r.queries[0].hits[0].num; return r; })(),
    (() => { const r = report(); delete r.queries[0].length; return r; })(),
    (() => { const r = report(); r.queries[0].hits = null; return r; })(),
  ];
  for (const data of cases) assert.throws(() => validateReport(data), ReportError);
});

test("ranges and strand", () => {
  assert.deepEqual(queryRange(H2), [151, 200]);
  assert.deepEqual(hitRange(H2), [41, 90]);
  assert.equal(isReverse(H1), false);
  assert.equal(isReverse(H2), true);
  assert.equal(hspObject(H1).bitScore, 180.5);
  assert.equal(hspObject(H1).hitFrame, 1);
  assert.equal(Object.keys(HSP).length, 13);
  assert.equal(hspObject(H1).score, 200);
});

test("coveredLength merges overlapping and adjacent intervals", () => {
  assert.equal(coveredLength([[1, 10], [5, 20], [21, 30], [40, 49]]), 40);
  assert.equal(coveredLength([]), 0);
});

test("hitSummary matches the server's definitions", () => {
  const hit = report().queries[0].hits[0];
  assert.equal(bestHsp(hit), H1);
  const s = hitSummary(hit, 200);
  assert.equal(s.bitScore, 180.5);
  assert.equal(s.evalue, 1e-50);
  assert.equal(s.identity, 95);
  assert.equal(s.queryCover, 75); // 1-100 and 151-200 of 200
  assert.equal(hitSummary(hit, 0).queryCover, 0);
});

test("indexReport adds summaries and counts", () => {
  const r = indexReport(report());
  assert.equal(r.queries[0].hitCount, 1);
  assert.equal(r.queries[1].hitCount, 0);
  assert.equal(r.queries[0].hits[0].summary.length, 400);
});

test("loadReport: fetches, validates, reports server errors", async () => {
  const ok = async () => ({ ok: true, json: async () => report() });
  assert.equal((await loadReport("/r", ok)).queries[0].hitCount, 1);
  const tooLarge = async () => ({
    ok: false,
    status: 409,
    json: async () => ({ error: "This result is too large to display." }),
  });
  await assert.rejects(loadReport("/r", tooLarge), /too large/);
  const html = async () => ({ ok: false, status: 502, json: async () => { throw new SyntaxError(); } });
  await assert.rejects(loadReport("/r", html), /HTTP 502/);
});

test("databaseTitles: only for searches in several databases", () => {
  assert.equal(databaseTitles({ databases: [{ key: "a", title: "A" }] }), null);
  assert.equal(databaseTitles({}), null);
  const titles = databaseTitles({ databases: [{ key: "a", title: "A" }, { key: "b", title: "B" }] });
  assert.equal(titles.get("b"), "B");
});
