// Unit tests for the browser modules, run with: node --test "tests/js/**/*.test.mjs"
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  detectType,
  fastqToFasta,
  formatBytes,
  isFastq,
  isGzip,
  parseQueries,
  readSequenceFile,
  summarizeSequences,
} from "../../src/blastkit/static/blastkit/blastkit.js";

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

const bytes = (text) => new TextEncoder().encode(text);

test("isFastq and fastqToFasta: ID and sequence only", () => {
  const fq = "@read1 extra words\nACGTN\n+\nIIII#\n\n@read2\nGGCC\n+read2\n!!!!\n";
  assert.ok(isFastq(fq));
  assert.ok(isFastq("\n\n" + fq));
  assert.equal(fastqToFasta(fq), ">read1\nACGTN\n>read2\nGGCC\n");
  assert.equal(fastqToFasta("@r\r\nAC\r\n+\r\nII\r\n"), ">r\nAC\n");
  assert.ok(!isFastq(">seq\nACGT\n"));
  assert.ok(!isFastq("@only two\nACGT"));
  assert.equal(fastqToFasta("@r\nACGT\n+\nII\n"), null); // quality length differs
  assert.equal(fastqToFasta("@r\nACGT\n+\n"), null); // incomplete record
  assert.equal(fastqToFasta("@r\nAC\n-\nII\n"), null);
  assert.equal(fastqToFasta("@\nAC\n+\nII\n"), ">read_1\nAC\n");
});

test("readSequenceFile: size limit, gzip, binary, FASTQ, plain text", () => {
  const max = 100;
  assert.match(readSequenceFile("big.fa", 2_500_000, bytes(">a\n"), 2_100_000).error, /too large \(2\.5 MB\); the limit is 2\.1 MB/);
  assert.match(readSequenceFile("x.fa.gz", 20, new Uint8Array([0x1f, 0x8b, 8, 0]), max).error, /compressed/);
  assert.match(readSequenceFile("x.bin", 3, new Uint8Array([65, 0, 66]), max).error, /not look like a text file/);
  assert.deepEqual(readSequenceFile("r.fq", 14, bytes("@r\nAC\n+\nII\n"), max), { text: ">r\nAC\n", message: "Loaded r.fq. Converted from FASTQ." });
  assert.deepEqual(readSequenceFile("s.fa", 8, bytes(">s\nACGT\n"), max), { text: ">s\nACGT\n", message: "Loaded s.fa." });
  // malformed FASTQ is left as it is (the server reports the problem)
  assert.equal(readSequenceFile("bad.fq", 10, bytes("@r\nACGT\n+\nI\n"), max).text, "@r\nACGT\n+\nI\n");
  assert.ok(isGzip(new Uint8Array([0x1f, 0x8b])) && !isGzip(new Uint8Array([0x1f])));
  assert.equal(formatBytes(512), "512 bytes");
  assert.equal(formatBytes(34_000), "34 KB");
});

test("summarizeSequences describes the sequences and their type", () => {
  assert.deepEqual(summarizeSequences(""), { type: null, message: "" });
  assert.deepEqual(summarizeSequences(">a\nACGTACGT\n>b\nACGT"), {
    type: "nucleotide",
    message: "2 nucleotide sequences, 12 letters.",
  });
  assert.deepEqual(summarizeSequences("MKLVVLGAAG"), {
    type: "protein",
    message: "1 protein sequence, 10 letters.",
  });
  assert.equal(summarizeSequences(">a\nACGTACGT\n>b\nMKLWQEFP").message, "Mixed nucleotide and protein sequences.");
});
