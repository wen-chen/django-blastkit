import assert from "node:assert/strict";
import { test } from "node:test";

import {
  bins,
  formatEvalue,
  formatPosition,
  linearScale,
  logScale,
  niceStep,
  ticks,
} from "../../src/blastkit/static/blastkit/viz/scale.js";

test("niceStep: 1, 2 or 5 × 10^n", () => {
  assert.equal(niceStep(100, 5), 20);
  assert.equal(niceStep(534, 5), 100);
  assert.equal(niceStep(1, 4), 0.2);
  assert.equal(niceStep(7000, 5), 1000);
  assert.equal(niceStep(0, 5), 1);
});

test("ticks: nice values within the range", () => {
  assert.deepEqual(ticks(0, 100, 5), [0, 20, 40, 60, 80, 100]);
  assert.deepEqual(ticks(0, 1, 5), [0, 0.2, 0.4, 0.6, 0.8, 1]);
  assert.deepEqual(ticks(5, 5), [5]);
  assert.deepEqual(ticks(100, 0, 5), [0, 20, 40, 60, 80, 100]);
});

test("ticks: sequence positions start at 1", () => {
  assert.deepEqual(ticks(1, 534, 5, { integer: true }), [1, 100, 200, 300, 400, 500]);
  assert.deepEqual(ticks(1, 10, 5, { integer: true }), [1, 2, 4, 6, 8, 10]);
  assert.deepEqual(ticks(1, 3, 10, { integer: true }), [1, 2, 3]);
});

test("linearScale and invert", () => {
  const x = linearScale([1, 101], [0, 200]);
  assert.equal(x(1), 0);
  assert.equal(x(51), 100);
  assert.equal(x.invert(200), 101);
  assert.equal(linearScale([3, 3], [0, 10])(3), 5);
});

test("logScale: clamps zero e-values", () => {
  const y = logScale([1e-100, 1], [0, 100]);
  assert.equal(y(1e-100), 0);
  assert.equal(y(1e-50), 50);
  assert.ok(Math.abs(y.invert(50) - 1e-50) < 1e-60);
  assert.equal(logScale([1e-10, 1], [0, 10], 1e-10)(0), 0);
});

test("bins: nice widths, every value counted once", () => {
  const values = [0, 5, 9, 10, 19, 20, 99, 100];
  const result = bins(values, 10);
  assert.equal(result[0].start, 0);
  assert.equal(result[0].end - result[0].start, 10);
  assert.equal(result.reduce((n, b) => n + b.count, 0), values.length);
  assert.equal(result.at(-1).count, 2); // 99 and 100 share the last bin
  assert.deepEqual(bins([7, 7]), [{ start: 7, end: 7, count: 2 }]);
  assert.deepEqual(bins([NaN]), []);
});

test("formatPosition and formatEvalue", () => {
  assert.equal(formatPosition(1200), "1,200");
  assert.equal(formatPosition(1500000), "1.5 M");
  assert.equal(formatEvalue(0), "0.0");
  assert.equal(formatEvalue(3.25e-45), "3.2e-45");
  assert.equal(formatEvalue(3e-45), "3e-45");
  assert.equal(formatEvalue(0.0123), "0.012");
  assert.equal(formatEvalue(4.13), "4.1");
});
