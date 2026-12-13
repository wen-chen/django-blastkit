import assert from "node:assert/strict";
import { test } from "node:test";

import { exportFileName, exportBaseName, isTransparent, styleText, tooltipPosition } from "../../src/blastkit/static/blastkit/viz/svg.js";

test("exportFileName", () => {
  const job = "1a2b3c4d-0000-4000-8000-000000000000";
  assert.equal(exportFileName(job, 0, "overview", "svg"), "blast-1a2b3c4d-q1-overview.svg");
  assert.equal(exportFileName(job, null, "stats evalue", "png"), "blast-1a2b3c4d-stats-evalue.png");
  assert.equal(exportFileName("../1f", 2, "a/b", "svg"), "blast-1f-q3-a-b.svg");
});

test("tooltipPosition: next to the pointer, flipped at the edges, never over it", () => {
  const size = { width: 100, height: 40 };
  const view = { width: 800, height: 600 };
  assert.deepEqual(tooltipPosition({ x: 10, y: 10 }, size, view), { x: 22, y: 22 });
  assert.deepEqual(tooltipPosition({ x: 790, y: 590 }, size, view), { x: 678, y: 538 });
  const pos = tooltipPosition({ x: 750, y: 300 }, size, view);
  assert.ok(pos.x + size.width < 750);
  assert.deepEqual(tooltipPosition({ x: 50, y: 20 }, { width: 900, height: 700 }, view), { x: 0, y: 0 });
});

test("styleText skips empty values", () => {
  assert.equal(styleText({ fill: "rgb(0, 0, 0)", stroke: "", opacity: null }), "fill: rgb(0, 0, 0)");
});

test("isTransparent", () => {
  assert.equal(isTransparent("rgba(0, 0, 0, 0)"), true);
  assert.equal(isTransparent("transparent"), true);
  assert.equal(isTransparent(""), true);
  assert.equal(isTransparent("rgb(33, 37, 41)"), false);
  assert.equal(isTransparent("rgba(33, 37, 41, 0.5)"), false);
});
