// Colour requirements of spec v0.2 section 12.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  ALIGNMENT_COLORS,
  CATEGORICAL,
  CHORD_COLORS,
  EVALUE_COLORS,
  THEME,
  contrast,
  evalueClass,
  evalueVar,
  lightness,
  parseHex,
} from "../../src/blastkit/static/blastkit/viz/colors.js";

const CSS = readFileSync(
  new URL("../../src/blastkit/static/blastkit/blastkit.css", import.meta.url),
  "utf8"
);

test("evalueClass: fixed thresholds, bounds included in the stronger class", () => {
  assert.equal(evalueClass(0), 1);
  assert.equal(evalueClass(1e-100), 1);
  assert.equal(evalueClass(1.1e-100), 2);
  assert.equal(evalueClass(1e-50), 2);
  assert.equal(evalueClass(1e-10), 3);
  assert.equal(evalueClass(2e-10), 4);
  assert.equal(evalueClass(1e-3), 4);
  assert.equal(evalueClass(0.0011), 5);
  assert.equal(evalueClass(10), 5);
  assert.equal(evalueVar(3), "--bk-evalue-3");
});

for (const theme of ["light", "dark"]) {
  test(`e-value colours (${theme}): >= 3:1 on the background, adjacent L* differ by >= 10`, () => {
    const colors = EVALUE_COLORS[theme];
    assert.equal(colors.length, 5);
    for (const color of colors) {
      assert.ok(contrast(color, THEME[theme].background) >= 3, `${color} on ${theme}`);
    }
    for (let i = 1; i < colors.length; i += 1) {
      const diff = Math.abs(lightness(colors[i]) - lightness(colors[i - 1]));
      assert.ok(diff >= 10, `${colors[i - 1]} / ${colors[i]}: ΔL* ${diff.toFixed(1)}`);
    }
  });

  test(`chord colours (${theme}): >= 3:1 on the background, all different`, () => {
    const colors = [...CHORD_COLORS[theme], CHORD_COLORS.query[theme]];
    assert.equal(CHORD_COLORS[theme].length, 8);
    for (const color of colors) {
      assert.ok(contrast(color, THEME[theme].background) >= 3, `${color} on ${theme}`);
    }
    assert.equal(new Set(colors).size, 9);
  });

  test(`alignment colours (${theme}): text >= 4.5:1, categories distinguishable`, () => {
    const colors = Object.values(ALIGNMENT_COLORS[theme]);
    for (const color of colors) {
      assert.ok(contrast(color, THEME[theme].text) >= 4.5, `${color} with ${theme} text`);
    }
    assert.equal(new Set(colors).size, 3);
  });
}

test("light e-values run from dark (strongest) to light; dark theme the reverse", () => {
  const light = EVALUE_COLORS.light.map(lightness);
  const dark = EVALUE_COLORS.dark.map(lightness);
  assert.deepEqual([...light].sort((a, b) => a - b), light);
  assert.deepEqual([...dark].sort((a, b) => b - a), dark);
});

test("contrast and parseHex", () => {
  assert.equal(Math.round(contrast("#000", "#fff")), 21);
  assert.equal(contrast("#123456", "#123456"), 1);
  assert.deepEqual(parseHex("#0af"), [0, 170, 255]);
  assert.throws(() => parseHex("blue"));
  assert.equal(CATEGORICAL.length, 8);
});

test("blastkit.css defines the same default colours", () => {
  const [lightBlock, darkBlock] = [
    CSS.split("/* -- Result page (0.2)")[1].split("}")[0],
    CSS.split('[data-bs-theme="dark"] .bk')[1].split("}")[0],
  ];
  const vars = (block) =>
    Object.fromEntries([...block.matchAll(/(--bk-[\w-]+):\s*(#[0-9a-f]+);/gi)].map((m) => [m[1], m[2]]));
  for (const [theme, block] of [["light", lightBlock], ["dark", darkBlock]]) {
    const css = vars(block);
    EVALUE_COLORS[theme].forEach((color, i) => assert.equal(css[`--bk-evalue-${i + 1}`], color));
    for (const [name, color] of Object.entries(ALIGNMENT_COLORS[theme])) {
      assert.equal(css[`--bk-align-${name}`], color);
    }
    CHORD_COLORS[theme].forEach((color, i) => assert.equal(css[`--bk-chord-${i + 1}`], color));
    assert.equal(css["--bk-chord-query"], CHORD_COLORS.query[theme]);
  }
});
