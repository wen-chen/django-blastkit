import assert from "node:assert/strict";
import { test } from "node:test";

import {
  hitsParam,
  hitsUrl,
  queryUrl,
  selectionProblem,
  sequenceState,
  singleUrl,
} from "../../src/blastkit/static/blastkit/viz/downloads.js";

test("hit lists and URLs", () => {
  assert.equal(hitsParam([[0, 1], [0, 5], [1, 3]]), "0.1,0.5,1.3");
  assert.equal(hitsParam([]), "");
  assert.equal(queryUrl("/blast/job/x/sequences/full/", 2), "/blast/job/x/sequences/full/?scope=query&query=2");
  assert.equal(hitsUrl("/blast/job/x/alignment-fasta/", [[1, 4]]), "/blast/job/x/alignment-fasta/?hits=1.4");
  const template = "/blast/job/x/sequence/{query}/{hit}/";
  assert.equal(singleUrl(template, 0, 12), "/blast/job/x/sequence/0/12/");
  assert.equal(singleUrl(template, 3, 1, true), "/blast/job/x/sequence/3/1/?download=1");
});

test("sequenceState: the mode of the hit's database in a search of several", () => {
  const sequences = { mode: "direct", modes: { a: "direct", b: "none" } };
  assert.equal(sequenceState(sequences, 500, 10000, "a").available, true);
  assert.equal(sequenceState(sequences, 500, 10000, "b").available, false);
  assert.equal(sequenceState(sequences, 500, 10000, "other").available, true);
});

test("sequenceState: available unless mode none; viewable up to the limit", () => {
  assert.deepEqual(sequenceState({ mode: "direct" }, 500, 10000), { available: true, viewable: true });
  assert.deepEqual(sequenceState({ mode: "scan" }, 10001, 10000), { available: true, viewable: false });
  assert.deepEqual(sequenceState({ mode: "none" }, 10, 10000), { available: false, viewable: false });
  assert.deepEqual(sequenceState(undefined, 10, 10000), { available: false, viewable: false });
});

test("selectionProblem", () => {
  assert.equal(selectionProblem(3, 5000, ""), "");
  assert.match(selectionProblem(5001, 5000, ""), /at most 5000/);
  assert.equal(selectionProblem(1, 5000, "Not available."), "Not available.");
});
