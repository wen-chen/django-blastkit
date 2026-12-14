import assert from "node:assert/strict";
import { test } from "node:test";

import { MIN_END_WIDTH, hitmapLayout, widen } from "../../src/blastkit/static/blastkit/viz/hitmap.js";
import {
  AXIS_HEIGHT,
  LABEL_WIDTH,
  MIN_WIDTH,
  ROW_GAP,
  ROW_HEIGHT,
  hspTooltip,
  legendLayout,
  overviewLayout,
  rowTooltip,
  unit,
} from "../../src/blastkit/static/blastkit/viz/overview.js";

//    bit  evalue  id pos gaps len qf qt   hf   ht  qfr  hfr score
const hsp = (evalue, qf, qt, hf, ht, qfr = null, hfr = null) => [100, evalue, 90, null, 0, 100, qf, qt, hf, ht, qfr, hfr, 200];
const hit = (num, hsps, length = 1000) => ({ num, id: `s${num}`, description: `hit ${num}`, length, hsps });

test("unit: query and hit coordinates per program", () => {
  const cases = {
    blastn: ["bp", "bp"], blastp: ["aa", "aa"], blastx: ["bp", "aa"], tblastn: ["aa", "bp"], tblastx: ["bp", "bp"],
  };
  for (const [program, [q, h]] of Object.entries(cases)) {
    assert.equal(unit(program, "query"), q, program);
    assert.equal(unit(program, "hit"), h, program);
  }
});

test("overviewLayout: rows in the given order, HSPs placed on the query axis", () => {
  const hits = [hit(3, [hsp(1e-5, 1, 500, 1, 500)]), hit(1, [hsp(1e-60, 501, 1000, 1, 500)])];
  const layout = overviewLayout(hits, 1000, 1000);
  assert.deepEqual(layout.rows.map((r) => r.num), [3, 1]);
  assert.equal(layout.rows[0].y, AXIS_HEIGHT);
  assert.equal(layout.rows[1].y, AXIS_HEIGHT + ROW_HEIGHT + ROW_GAP);
  const [a] = layout.rows[0].hsps;
  const [b] = layout.rows[1].hsps;
  assert.equal(a.x, LABEL_WIDTH);
  assert.ok(Math.abs(b.x + b.width - layout.x1) < 1e-9);
  assert.equal(a.evalueClass, 4);
  assert.equal(b.evalueClass, 2);
  assert.equal(layout.axis[0].value, 1);
  assert.equal(layout.axis[0].x, LABEL_WIDTH);
  assert.ok(layout.height > layout.legend.bottom);
});

test("overviewLayout: weakest HSP first (best on top), joining line, reverse mark", () => {
  const h = hit(1, [hsp(1e-30, 1, 100, 1, 100), hsp(1e-80, 300, 400, 500, 400), hsp(1e-3, 600, 650, 1, 50)]);
  const [row] = overviewLayout([h], 1000, 800).rows;
  assert.deepEqual(row.hsps.map((x) => x.index), [2, 0, 1]);
  assert.equal(row.hsps.find((x) => x.index === 1).reverse, true);
  assert.equal(row.hsps.find((x) => x.index === 0).reverse, false);
  assert.ok(row.line[0] < row.line[1]);
  assert.equal(overviewLayout([hit(2, [hsp(0, 1, 10, 1, 10)])], 1000, 800).rows[0].line, null);
});

test("overviewLayout: minimum width and tiny HSPs stay visible", () => {
  const layout = overviewLayout([hit(1, [hsp(1, 5, 5, 1, 1)])], 100000, 100);
  assert.equal(layout.width, MIN_WIDTH);
  assert.ok(layout.rows[0].hsps[0].width >= 1);
});

test("legendLayout: one row when wide, wraps when narrow", () => {
  const wide = legendLayout(0, 100, 600);
  assert.deepEqual(new Set(wide.items.map((i) => i.y)), new Set([100]));
  const narrow = legendLayout(0, 100, 276);
  assert.ok(new Set(narrow.items.map((i) => i.y)).size > 1);
  assert.ok(narrow.bottom > wide.bottom);
  assert.equal(narrow.items[0].label, "E ≤ 1e-100");
});

test("tooltips", () => {
  const h = hit(4, [hsp(1e-20, 10, 109, 300, 201), hsp(0.5, 1, 9, 1, 9, -2, 1)]);
  const lines = hspTooltip(h, 0, "blastn");
  assert.equal(lines[0], "4. s4 (HSP a)");
  assert.equal(lines[1], "hit 4");
  assert.match(lines[2], /^E-value 1e-20 · 100\.0 bits · identity 90\.0%$/);
  assert.equal(lines[3], "Query 10–109 bp · hit 300–201 bp");
  assert.equal(lines.at(-1), "Minus strand");
  assert.equal(hspTooltip(h, 1, "tblastx").at(-1), "Frame −2/+1");
  assert.deepEqual(rowTooltip({ num: 1, id: "x", description: "" }), ["1. x"]);
  const titles = new Map([["a", "Genome A"]]);
  assert.deepEqual(rowTooltip({ num: 2, id: "y", description: "d", db: "a" }, titles), ["2. y", "d", "Database: Genome A"]);
});

test("hitmapLayout: same direction is a band, opposite directions cross", () => {
  const plus = hitmapLayout(hit(1, [hsp(1e-50, 1, 100, 201, 300)], 400), 100, 600);
  const [p] = plus.shapes;
  assert.equal(p.crossed, false);
  assert.ok(p.points[0][0] < p.points[1][0]); // query: left to right
  assert.ok(p.points[3][0] < p.points[2][0]); // hit: start left of end
  const minus = hitmapLayout(hit(1, [hsp(1e-50, 1, 100, 300, 201)], 400), 100, 600);
  const [m] = minus.shapes;
  assert.equal(m.crossed, true);
  assert.ok(m.points[3][0] > m.points[2][0]); // hit start (300) right of its end (201)
  const frame = hitmapLayout(hit(1, [hsp(1e-50, 1, 300, 1, 100, -1, null)], 100), 300, 600);
  assert.equal(frame.shapes[0].crossed, true); // blastx, query frame -1
  const both = hitmapLayout(hit(1, [hsp(1e-50, 1, 300, 1, 300, -1, -2)], 300), 300, 600);
  assert.equal(both.shapes[0].crossed, false); // tblastx -1/-2: same direction
});

test("hitmapLayout: axes scaled independently, labels a, b; best on top", () => {
  const layout = hitmapLayout(hit(1, [hsp(1e-10, 1, 50, 1, 5000), hsp(1e-90, 51, 100, 1, 10)], 10000), 100, 800);
  assert.deepEqual(layout.shapes.map((s) => s.label), ["a", "b"]);
  assert.deepEqual(layout.shapes.map((s) => s.index), [0, 1]); // weaker (a) drawn first
  assert.equal(layout.queryTicks[0].value, 1);
  assert.equal(layout.hitTicks[0].value, 1);
  assert.equal(layout.queryTicks[0].x, layout.hitTicks[0].x);
  assert.ok(layout.hitTicks.at(-1).value > 5000);
  assert.ok(layout.shapes[0].points[2][0] - layout.shapes[0].points[3][0] > layout.shapes[0].points[1][0] - layout.shapes[0].points[0][0]);
});

test("widen: short intervals get a minimum width, direction kept", () => {
  assert.deepEqual(widen(10, 50), [10, 50]);
  assert.deepEqual(widen(10, 11), [10.5 - MIN_END_WIDTH / 2, 10.5 + MIN_END_WIDTH / 2]);
  const [a, b] = widen(20, 19);
  assert.ok(a > b && Math.abs(a - b - MIN_END_WIDTH) < 1e-9);
});

test("hitmapLayout: a 43 bp HSP on a 5 kb query stays visible", () => {
  // cdkn1a example: query 3566-3608 on a 5352 bp query, hit 43 -> 1 on a 1993 bp transcript
  const layout = hitmapLayout(hit(1, [hsp(5e-12, 3566, 3608, 43, 1)], 1993), 5352, 400);
  const [shape] = layout.shapes;
  assert.ok(Math.abs(shape.points[1][0] - shape.points[0][0]) >= MIN_END_WIDTH - 1e-9);
  assert.ok(Math.abs(shape.points[2][0] - shape.points[3][0]) >= MIN_END_WIDTH - 1e-9);
  assert.equal(shape.crossed, true);
  assert.ok(shape.link, "a thin shape is also drawn as a line");
  const wide = hitmapLayout(hit(1, [hsp(0, 1, 3000, 1, 1993)], 1993), 5352, 400).shapes[0];
  assert.equal(wide.link, null);
});
