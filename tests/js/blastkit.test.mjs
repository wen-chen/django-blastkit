// Unit tests for the browser modules, run with: node --test "tests/js/**/*.test.mjs"
import assert from "node:assert/strict";
import { test } from "node:test";

import { detectType, parseQueries } from "../../src/blastkit/static/blastkit/blastkit.js";

test("detectType: nucleotide when ACGTUN are more than 90% of the letters", () => {
  assert.equal(detectType("ACGTACGTAC"), "nucleotide");
  assert.equal(detectType("acgu ngt"), "nucleotide");
  assert.equal(detectType("ACGTACGTACGTACGTACGR"), "nucleotide"); // 19/20 = 95%
  assert.equal(detectType("ACGTACGTAR"), "protein"); // 9/10 = 90%, not more than 90%
});

test("detectType: protein otherwise; null for no letters", () => {
  assert.equal(detectType("MEEPQSDPSV"), "protein");
  assert.equal(detectType("123 \n"), null);
});

test("parseQueries: raw sequence, digits and spaces removed", () => {
  assert.deepEqual(parseQueries("1 acgt acgt\n11 ACGT"), ["acgtacgtACGT"]);
  assert.deepEqual(parseQueries("  \n"), []);
});

test("parseQueries: FASTA records", () => {
  assert.deepEqual(parseQueries(">a desc\nAC GT\r\nAA\n>b\n\n>c\nMM"), ["ACGTAA", "", "MM"]);
});
