import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  MAX_WIDTH,
  MIN_WIDTH,
  columnClass,
  frameLabel,
  hspLabel,
  hspSummary,
  labelChars,
  layoutHsp,
  layoutText,
  lineWidth,
  runs,
  strandLabel,
} from "../../src/blastkit/static/blastkit/viz/alignment.js";

// Made by the server's code (tests/js_fixtures.py).
const CASES = JSON.parse(readFileSync(new URL("./fixtures/alignments.json", import.meta.url), "utf8"));

test("fixtures cover every program, both strands and negative frames", () => {
  const programs = new Set(CASES.map((c) => c.program));
  for (const p of ["blastn", "blastp", "blastx", "tblastn", "tblastx"]) assert.ok(programs.has(p), p);
  assert.ok(CASES.some((c) => c.strand === "Plus/Minus"));
  assert.ok(CASES.some((c) => c.frame.startsWith("-")));
});

for (const c of CASES) {
  test(`layout matches the server: ${c.name}`, () => {
    for (const [width, text] of Object.entries(c.text)) {
      assert.equal(layoutText(layoutHsp(c.hsp, c.strings, c.program, Number(width))), text, `width ${width}`);
    }
    assert.equal(strandLabel(c.program, c.hsp), c.strand);
    assert.equal(frameLabel(c.hsp), c.frame);
  });
}

test("hspLabel: a-z, then aa, ab", () => {
  assert.equal(hspLabel(0), "a");
  assert.equal(hspLabel(25), "z");
  assert.equal(hspLabel(26), "aa");
  assert.equal(hspLabel(27), "ab");
  assert.equal(hspLabel(52), "ba");
});

test("lineWidth: multiple of 10 between 30 and 150", () => {
  assert.equal(lineWidth(100, 16), 80);
  assert.equal(lineWidth(40, 16), MIN_WIDTH);
  assert.equal(lineWidth(400, 16), MAX_WIDTH);
  const layout = layoutHsp(CASES[0].hsp, CASES[0].strings, CASES[0].program, 60);
  assert.equal(labelChars(layout), 7 + layout.pad + 2 + 2 + String(layout.lines.at(-1).qEnd).length);
});

test("columnClass and runs", () => {
  assert.equal(columnClass("A", "|", "A"), "i");
  assert.equal(columnClass("a", " ", "A"), "i");
  assert.equal(columnClass("K", "+", "R"), "s");
  assert.equal(columnClass("A", " ", "G"), "m");
  assert.equal(columnClass("-", " ", "G"), "g");
  assert.equal(columnClass("A", " ", "-"), "g");
  assert.deepEqual(runs("AAGT-C", "AAGT-C", "|| | |", "AATTAC"), [
    ["i", "AA"], ["m", "G"], ["i", "T"], ["g", "-"], ["i", "C"],
  ]);
});

test("hspSummary: the server's items", () => {
  const protein = CASES.find((c) => c.program === "blastp");
  const items = hspSummary(protein.hsp, "blastp", "a");
  assert.equal(items[0], "a.");
  assert.match(items[1], /^Score: \d+\.\d bits \(\d+\)$/);
  assert.ok(items.some((i) => i.startsWith("Positives: ")));
  const minus = CASES.find((c) => c.strand === "Plus/Minus");
  assert.ok(hspSummary(minus.hsp, "blastn", "b").includes("Strand: Plus/Minus"));
  const framed = CASES.find((c) => c.frame === "-1");
  assert.ok(hspSummary(framed.hsp, framed.program, "a").includes("Frame: -1"));
});
