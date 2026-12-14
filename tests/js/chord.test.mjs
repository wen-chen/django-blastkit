// Chord diagram (spec v0.2 section 7.5).
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  MAX_ARCS,
  MAX_QUERIES,
  angleOf,
  arcAngles,
  arcPath,
  chordData,
  chordLayout,
  chordRows,
  labelPlacement,
  nucleotideFactor,
  ribbonPath,
  shorten,
  span,
} from "../../src/blastkit/static/blastkit/viz/chord.js";

//                                      bit evalue id pos gaps len qf qt hf ht qfr hfr score
const hsp = (qf, qt, hf, ht, evalue = 1e-20) => [100, evalue, 90, null, 0, 100, qf, qt, hf, ht, null, null, 200];
const hit = (num, id, length, ...hsps) => ({ num, id, seqid: id, length, description: `hit ${id}`, hsps });
const query = (index, id, length, hits) => ({ index, id, length, description: "", hits });
const report = (program, queries) => ({ program, queries });
const TAU = 2 * Math.PI;
const close = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);

test("nucleotide factor: protein sides of translated searches count 3 per residue", () => {
  assert.equal(nucleotideFactor("blastn", "query"), 1);
  assert.equal(nucleotideFactor("blastp", "query"), 1);
  assert.equal(nucleotideFactor("blastp", "hit"), 1);
  assert.equal(nucleotideFactor("blastx", "query"), 1);
  assert.equal(nucleotideFactor("blastx", "hit"), 3);
  assert.equal(nucleotideFactor("tblastn", "query"), 3);
  assert.equal(nucleotideFactor("tblastn", "hit"), 1);
  assert.equal(nucleotideFactor("tblastx", "hit"), 1);
});

test("span: 0-based offsets, reversed ranges stay reversed", () => {
  assert.deepEqual(span(1, 100), [0, 100]);
  assert.deepEqual(span(100, 1), [100, 0]);
  assert.deepEqual(span(2, 10, 3), [3, 30]);
});

test("chordData: queries with hits, then top hits; shared hits once; translated units", () => {
  const r = report("blastx", [
    query(0, "q1", 900, [hit(1, "A", 300, hsp(1, 900, 1, 300)), hit(2, "B", 100, hsp(4, 300, 100, 2)), hit(3, "C", 50, hsp(1, 90, 1, 30))]),
    query(1, "q2", 600, []),
    query(2, "q3", 300, [hit(1, "B", 100, hsp(1, 300, 1, 100))]),
  ]);
  const chord = chordData(r, 2);
  assert.deepEqual(chord.arcs.map((a) => a.key), ["q0", "q2", "hA", "hB"]);
  assert.deepEqual(chord.arcs.map((a) => a.group), [0, 1, 0, 0]);
  assert.equal(chord.arcs[2].scaled, 900); // 300 aa
  assert.deepEqual(chord.arcs[3].hits, [{ query: 0, num: 2 }, { query: 2, num: 1 }]);
  assert.equal(chord.ribbons.length, 3);
  assert.deepEqual(chord.ribbons[1].h, [300, 3]); // minus frame: reversed, in bp
  assert.equal(chord.ribbons[2].group, 1);
  assert.equal(chord.ribbons[0].evalueClass, 3);
});

test("chordData: limits", () => {
  const many = Array.from({ length: MAX_QUERIES + 1 }, (_, i) => query(i, `q${i}`, 100, [hit(1, `h${i}`, 100, hsp(1, 100, 1, 100))]));
  assert.match(chordData(report("blastn", many), 5).error, /limit: 10 queries/);
  const hits = Array.from({ length: MAX_ARCS }, (_, i) => hit(i + 1, `h${i}`, 100, hsp(1, 100, 1, 100)));
  assert.match(chordData(report("blastn", [query(0, "q", 100, hits)]), MAX_ARCS).error, /limit: 60 sequences/);
  assert.equal(chordData(report("blastn", [query(0, "q", 100, hits)]), MAX_ARCS - 1).arcs.length, MAX_ARCS);
});

test("arcAngles: proportional with gaps, a minimum for short sequences, full circle", () => {
  const angles = arcAngles([1000, 1000, 1]);
  const gap = (2 * Math.PI) / 180;
  close(angles[2].end - angles[2].start, (3 * Math.PI) / 180);
  close(angles[0].end - angles[0].start, angles[1].end - angles[1].start);
  close(angles.at(-1).end + gap / 2, TAU);
  for (let i = 1; i < angles.length; i += 1) close(angles[i].start - angles[i - 1].end, gap);
  assert.deepEqual(arcAngles([]), []);
  const one = arcAngles([5]);
  close(one[0].end - one[0].start, TAU);
  // so many arcs that the minimum shrinks: all equal
  const crowded = arcAngles(new Array(150).fill(1).map((_, i) => (i === 0 ? 1e9 : 1)), { gapDeg: 0 });
  assert.ok(crowded.every((a) => a.end > a.start));
});

test("angleOf: position along the arc, clamped", () => {
  const arc = { start: 1, end: 2, scaled: 100 };
  close(angleOf(arc, 0), 1);
  close(angleOf(arc, 50), 1.5);
  close(angleOf(arc, 500), 2);
});

test("paths and labels", () => {
  assert.match(arcPath(90, 100, 0, Math.PI / 2), /^M0\.00,-100\.00 A100,100 0 0 1 100\.00,0\.00 L90\.00,0\.00 A90,90 0 0 0 0\.00,-90\.00 Z$/);
  assert.match(arcPath(90, 100, 0, 1.5 * Math.PI), / 0 1 1 /); // large arc
  const twisted = ribbonPath(100, [0, 0.1], [Math.PI, Math.PI - 0.1]);
  assert.match(twisted, /Q0,0 .* 0 0 0 /);
  const right = labelPlacement(100, Math.PI / 2);
  assert.deepEqual([right.anchor, right.rotate], ["start", 0]);
  const left = labelPlacement(100, 1.5 * Math.PI);
  assert.deepEqual([left.anchor, left.rotate], ["end", 0]);
  assert.equal(shorten("ZFLNCT00008"), "ZFLNCT00008");
  assert.equal(shorten("sp|P04637|P53_HUMAN"), "sp|P04637|P53_HUMAN");
  assert.equal(shorten("ref|XM_087251236.1|_LONG"), "ref|XM_087251236.1|…");
});

test("chordLayout: every ribbon ends on its arcs; labels only on arcs long enough", () => {
  const hits = Array.from({ length: 5 }, (_, i) => hit(i + 1, `h${i}`, i === 4 ? 10 : 2000, hsp(1, 100, 1, 100)));
  const chord = chordData(report("blastn", [query(0, "q", 5000, hits)]), 5);
  const layout = chordLayout(chord, 600);
  assert.equal(layout.arcs.length, 6);
  assert.equal(layout.ribbons.length, 5);
  assert.ok(layout.inner < layout.outer && layout.outer <= 300);
  assert.ok(layout.arcs.slice(0, 5).every((a) => a.label));
  assert.ok(layout.ribbons.every((r) => r.path.startsWith("M") && r.path.endsWith("Z")));
  const small = chordLayout(chord, 320);
  assert.ok(small.outer > 20);
});

test("chordRows: query, hit, HSP count, best e-value", () => {
  const r = report("blastn", [query(0, "q1", 100, [hit(1, "A", 100, hsp(1, 50, 1, 50, 1e-30), hsp(60, 90, 1, 30, 0))])]);
  assert.deepEqual(chordRows(r, 5), [["q1", "1. A", 2, "0.0"]]);
});

test("chordData: the same ID in two databases makes two arcs", () => {
  const a = { ...hit(1, "X", 100, hsp(1, 100, 1, 100)), db: "one" };
  const b = { ...hit(2, "X", 100, hsp(1, 100, 1, 100)), db: "two" };
  const chord = chordData(report("blastn", [query(0, "q", 100, [a, b])]), 5);
  assert.deepEqual(chord.arcs.map((arc) => arc.key), ["q0", "hone|X", "htwo|X"]);
});
