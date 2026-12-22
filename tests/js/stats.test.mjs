import assert from "node:assert/strict";
import { test } from "node:test";

import { binTotal, histogramLayout, tableRows, thin } from "../../src/blastkit/static/blastkit/viz/histogram.js";
import {
  evalueHistogram,
  hspCountHistogram,
  lengthHistogram,
  niceBins,
  percentHistogram,
  queryLengthInHitUnits,
  reportStatistics,
} from "../../src/blastkit/static/blastkit/viz/stats.js";

//                bit evalue id pos gaps len qf qt hf ht qfr hfr score
const hsp = (evalue, qf = 1, qt = 100, identity = 90, len = 100) => [100, evalue, identity, null, 0, len, qf, qt, 1, 100, null, null, 200];
const hit = (length, ...hsps) => ({ length, hsps });

test("query length in hit units", () => {
  assert.equal(queryLengthInHitUnits("blastn", 534), 534);
  assert.equal(queryLengthInHitUnits("blastx", 900), 300);
  assert.equal(queryLengthInHitUnits("tblastn", 300), 900);
  assert.equal(queryLengthInHitUnits("tblastx", 900), 900);
  assert.equal(queryLengthInHitUnits("blastp", 393), 393);
});

test("niceBins: 10-30 contiguous bins of a nice width, covering the extra value", () => {
  const values = Array.from({ length: 400 }, (_, i) => 100 + i * 7);
  const bins = niceBins(values, 5000);
  assert.ok(bins.length >= 10 && bins.length <= 30, `${bins.length} bins`);
  const step = bins[0].end - bins[0].start;
  assert.ok([1, 2, 5].includes(step / 10 ** Math.floor(Math.log10(step))));
  bins.forEach((b, i) => i && assert.equal(b.start, bins[i - 1].end));
  assert.ok(bins[0].start <= 100 && bins.at(-1).end > 5000);
  assert.equal(niceBins([7, 7, 7]).length, 1);
  assert.deepEqual(niceBins([]), []);
});

test("lengthHistogram: stacked by each hit's best e-value class, marker at the query", () => {
  const hits = [hit(500, hsp(1e-60), hsp(1e-5)), hit(520, hsp(0)), hit(2400, hsp(1e-5))];
  const h = lengthHistogram(hits, "blastx", 3000);
  const counts = h.bins.map((b) => b.segments.map((s) => s.count));
  assert.equal(counts.flat().reduce((a, b) => a + b), 3);
  // 500 (best 1e-60: class 2) and 520 (best 0: class 1) share a bin; 2400 (1e-5: class 4)
  const at = (length) => counts[h.bins.findIndex((b) => b.start <= length && length < b.end)];
  assert.deepEqual(at(500), [1, 1, 0, 0, 0]);
  assert.deepEqual(at(2400), [0, 0, 0, 1, 0]);
  assert.equal(h.marker.value, 1000);
  assert.equal(h.marker.label, "Query: 1,000 aa");
  assert.equal(h.xLabel, "Hit length (aa)");
  assert.equal(h.edges.length, h.bins.length + 1);
});

test("lengthHistogram: the axis is not stretched to a far query length", () => {
  const hits = [hit(380, hsp(0)), hit(400, hsp(0)), hit(700, hsp(1e-20))];
  const far = lengthHistogram(hits, "blastx", 11579); // 3,860 aa
  assert.ok(far.bins.at(-1).end < 1000);
  assert.equal(far.marker.value, 3860);
  const near = lengthHistogram(hits, "blastp", 900);
  assert.ok(near.bins.at(-1).end > 900);
});

test("evalueHistogram: zero bin, decades, grouping", () => {
  const h = evalueHistogram([0, 0, 1e-5, 3e-5, 0.5]);
  assert.deepEqual(h.bins.map((b) => [b.tick, b.count]), [["0", 2], ["1e-5", 2], ["1e-4", 0], ["1e-3", 0], ["1e-2", 0], ["1e-1", 1]]);
  const wide = evalueHistogram([1e-180, 1e-2]);
  assert.ok(wide.bins.length <= 20);
  assert.equal(wide.bins.reduce((s, b) => s + b.count, 0), 2);
  assert.deepEqual(evalueHistogram([]).bins.map((b) => b.count), [0]);
});

test("percentHistogram and hspCountHistogram", () => {
  const p = percentHistogram([0, 4.9, 5, 99, 100], "Identity", "HSPs");
  assert.equal(p.bins.length, 20);
  assert.deepEqual([p.bins[0].count, p.bins[1].count, p.bins[19].count], [2, 1, 2]);
  assert.equal(p.edges.length, 21);
  const c = hspCountHistogram([1, 1, 2, 9, 10, 40]);
  assert.deepEqual(c.bins.map((b) => b.count), [2, 1, 0, 0, 0, 0, 0, 0, 1, 2]);
  assert.equal(c.bins[9].tick, "≥10");
});

test("reportStatistics: five histograms over all hits and HSPs", () => {
  const queries = [
    { length: 200, hits: [{ ...hit(100, hsp(0, 1, 100), hsp(1e-3, 101, 200, 50)), summary: { queryCover: 100 } }] },
    { length: 100, hits: [{ ...hit(100, hsp(1e-50, 1, 50)), summary: { queryCover: 50 } }] },
  ];
  const stats = reportStatistics(queries);
  assert.deepEqual(stats.map((s) => s.key), ["evalue", "identity", "hsps", "hsp-cover", "hit-cover"]);
  const total = (s) => s.bins.reduce((a, b) => a + binTotal(b), 0);
  assert.deepEqual(stats.map(total), [2, 3, 2, 3, 2]);
  const cover = stats[3].bins;
  assert.equal(cover[10].count, 3); // 50%, 50%, 50% per HSP
  assert.equal(stats[4].bins[19].count, 1);
});

test("histogramLayout: bars, stacking, ticks, marker", () => {
  const bins = [
    { label: "a", start: 0, end: 10, segments: [{ evalueClass: 1, count: 2 }, { evalueClass: 3, count: 1 }] },
    { label: "b", start: 10, end: 20, segments: [{ evalueClass: 1, count: 0 }] },
    { label: "c", start: 20, end: 30, segments: [{ evalueClass: 5, count: 4 }] },
  ];
  const layout = histogramLayout(bins, 600, { edges: ["0", "10", "20", "30"], marker: { value: 15, label: "Q" } });
  assert.equal(layout.bars.length, 3);
  assert.equal(layout.bars[1].segments.length, 0);
  const [s1, s2] = layout.bars[0].segments;
  assert.ok(Math.abs(s1.y - (s2.y + s2.height)) < 1e-9); // stacked without gaps
  assert.ok(layout.bars[2].segments[0].y < s2.y); // taller bar
  assert.ok(Math.abs(layout.marker.x - (layout.x0 + layout.x1) / 2) < 1e-9);
  // the tallest bar stays below the marker label (baseline at y = 12)
  assert.ok(Math.min(...layout.bars.flatMap((b) => b.segments.map((s) => s.y))) >= 24);
  const plain = histogramLayout(bins, 600, { edges: ["0", "10", "20", "30"] });
  assert.ok(plain.bars[2].segments[0].y < layout.bars[2].segments[0].y); // no marker: full height
  assert.equal(layout.xTicks[0].label, "0");
  assert.equal(layout.yTicks[0].value, 0);
  assert.ok(layout.yTicks.at(-1).value >= 4);
  const outside = histogramLayout(bins, 600, { marker: { value: 99, label: "Q" } });
  assert.deepEqual(outside.marker, { x: outside.x1, label: "Q →", offscale: true });
  const before = histogramLayout(bins, 600, { marker: { value: -5, label: "Q" } });
  assert.equal(before.marker.label, "← Q");
  const narrow = histogramLayout(Array.from({ length: 30 }, (_, i) => ({ tick: `1e-${100 + i}`, count: i })), 320);
  assert.ok(narrow.xTicks.length < 30);
  assert.equal(thin(10, 100, 3), 1);
  assert.ok(thin(30, 10, 6) > 1);
});

test("tableRows", () => {
  assert.deepEqual(tableRows([{ label: "x", count: 3 }]), [["x", 3]]);
  assert.deepEqual(tableRows([{ label: "y", segments: [{ evalueClass: 2, count: 1 }] }]), [["y", 1, 0, 1, 0, 0, 0]]);
});
