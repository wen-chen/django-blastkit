// Labels shared by the alignment cards and the graphics. Pure functions, no DOM.
// A separate module so the drawing modules never depend on each other in a cycle,
// which Django's hashed static storage cannot handle (tests/test_static.py).

import { HSP, isReverse } from "./data.js";
import { formatEvalue } from "./scale.js";

const LETTERS = "abcdefghijklmnopqrstuvwxyz";

/** Pure. HSP label: a, b, ... z, aa, ab, ... (0-based index). */
export function hspLabel(index) {
  if (index < 26) return LETTERS[index];
  return LETTERS[Math.floor(index / 26) - 1] + LETTERS[index % 26];
}

/** Pure. "Plus/Minus" for blastn, "" otherwise (the server's Hsp.strand). */
export function strandLabel(program, hsp) {
  if (program !== "blastn") return "";
  const query = hsp[HSP.queryFrom] > hsp[HSP.queryTo] ? "Minus" : "Plus";
  const hit = hsp[HSP.hitFrom] > hsp[HSP.hitTo] ? "Minus" : "Plus";
  return `${query}/${hit}`;
}

/** Pure. "+1", "-2/+3" for translated searches (the server's Hsp.frame). */
export function frameLabel(hsp) {
  return [hsp[HSP.queryFrame], hsp[HSP.hitFrame]]
    .filter((f) => f !== null && f !== undefined)
    .map((f) => (f > 0 ? `+${f}` : String(f)))
    .join("/");
}

/** Pure. Unit of the query ("query") or hit ("hit") coordinates for a program. */
export function unit(program, side) {
  const protein =
    side === "query" ? ["blastp", "tblastn"].includes(program) : ["blastp", "blastx"].includes(program);
  return protein ? "aa" : "bp";
}

/** Pure. Tooltip lines for HSP *index* of *hit*. */
export function hspTooltip(hit, index, program) {
  const hsp = hit.hsps[index];
  const lines = [
    `${hit.num}. ${hit.id}${hit.hsps.length > 1 ? ` (HSP ${hspLabel(index)})` : ""}`,
  ];
  if (hit.description) lines.push(hit.description);
  const identity = hsp[HSP.alignLen] ? (100 * hsp[HSP.identity]) / hsp[HSP.alignLen] : 0;
  lines.push(
    `E-value ${formatEvalue(hsp[HSP.evalue])} · ${hsp[HSP.bitScore].toFixed(1)} bits · identity ${identity.toFixed(1)}%`
  );
  const q = [hsp[HSP.queryFrom], hsp[HSP.queryTo]];
  const s = [hsp[HSP.hitFrom], hsp[HSP.hitTo]];
  lines.push(
    `Query ${q[0]}–${q[1]} ${unit(program, "query")} · hit ${s[0]}–${s[1]} ${unit(program, "hit")}`
  );
  const frame = frameLabel(hsp);
  if (frame) lines.push(`Frame ${frame.replace(/-/g, "−")}`);
  else if (isReverse(hsp)) lines.push("Minus strand");
  return lines;
}
