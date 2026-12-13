// HSP diagram of one hit: query axis above, hit axis below, one shape per HSP
// (spec v0.2 section 7.2). hitmapLayout() is pure and tested in Node.js.

import { evalueClass } from "./colors.js";
import { HSP } from "./data.js";
import { hspLabel, hspTooltip, unit } from "./labels.js";
import { formatPosition, linearScale, ticks } from "./scale.js";
import { el, exportBaseName, exportButtons } from "./svg.js";

export const HEIGHT = 118;
const MIN_WIDTH = 320;
const LEFT = 60; // room for the "Query bp" / "Hit aa" labels
const RIGHT = 24; // room for half of the last tick label
const QUERY_Y = 34; // query axis line
const HIT_Y = 84; // hit axis line

function direction(from, to, frame) {
  if (frame !== null && frame !== undefined) return frame < 0 ? -1 : 1;
  return from > to ? -1 : 1;
}

export const MIN_END_WIDTH = 3; // px: short HSPs must stay visible beside their outline
export const THIN = 6; // px: below this at either end, a line is drawn along the shape too

/** Pure. Widen [a, b] (pixels, either order) to at least *min* around its middle, keeping its direction. */
export function widen(a, b, min = MIN_END_WIDTH) {
  if (Math.abs(b - a) >= min) return [a, b];
  const middle = (a + b) / 2;
  const half = (b < a ? -min : min) / 2;
  return [middle - half, middle + half];
}

/** Pure. [start, end] in alignment order: start is where the alignment begins. */
function aligned(from, to, frame) {
  const lo = Math.min(from, to);
  const hi = Math.max(from, to);
  return direction(from, to, frame) > 0 ? [lo, hi] : [hi, lo];
}

/**
 * Pure. Shapes for the HSPs of *hit* between a query axis (1..queryLength) and a hit axis
 * (1..hit.length), both scaled to the same width. A shape joins where the alignment
 * starts on both sequences and where it ends; when the two run in opposite directions
 * (minus strand, negative frame) the shape crosses. Weakest first, so the best is on top.
 */
export function hitmapLayout(hit, queryLength, width) {
  width = Math.max(MIN_WIDTH, width);
  const x0 = LEFT;
  const x1 = width - RIGHT;
  const q = linearScale([1, Math.max(2, queryLength)], [x0, x1]);
  const s = linearScale([1, Math.max(2, hit.length)], [x0, x1]);
  const count = Math.max(2, Math.floor((x1 - x0) / 90));
  const shapes = hit.hsps
    .map((hsp, index) => {
      const [qa, qb] = aligned(hsp[HSP.queryFrom], hsp[HSP.queryTo], hsp[HSP.queryFrame]);
      const [sa, sb] = aligned(hsp[HSP.hitFrom], hsp[HSP.hitTo], hsp[HSP.hitFrame]);
      const crossed = Math.sign(qb - qa || 1) !== Math.sign(sb - sa || 1);
      const top = QUERY_Y + 2;
      const bottom = HIT_Y - 2;
      const [qx0, qx1] = widen(q(qa), q(qb));
      const [sx0, sx1] = widen(s(sa), s(sb));
      const points = [
        [qx0, top],
        [qx1, top],
        [sx1, bottom],
        [sx0, bottom],
      ];
      return {
        index,
        label: hspLabel(index),
        labelX: (qx0 + qx1) / 2,
        // A narrow shape (and a crossed one narrows to a point) is drawn as a line as well.
        link:
          Math.min(Math.abs(qx1 - qx0), Math.abs(sx1 - sx0)) < THIN
            ? [(qx0 + qx1) / 2, top, (sx0 + sx1) / 2, bottom]
            : null,
        points,
        crossed,
        evalueClass: evalueClass(hsp[HSP.evalue]),
        evalue: hsp[HSP.evalue],
      };
    })
    .sort((a, b) => b.evalue - a.evalue || b.index - a.index);
  return {
    width,
    height: HEIGHT,
    x0,
    x1,
    queryY: QUERY_Y,
    hitY: HIT_Y,
    queryTicks: ticks(1, queryLength, count, { integer: true }).map((v) => ({ value: v, x: q(v) })),
    hitTicks: ticks(1, hit.length, count, { integer: true }).map((v) => ({ value: v, x: s(v) })),
    shapes,
  };
}

// -- DOM ---------------------------------------------------------------------------

function axis(layout, y, tickList, label, below) {
  const dir = below ? 1 : -1;
  return el(
    "g",
    { class: "bk-axis" },
    el("line", { class: "bk-axis-line", x1: layout.x0, x2: layout.x1, y1: y, y2: y }),
    tickList.map((t) =>
      el(
        "g",
        { transform: `translate(${t.x},${y})` },
        el("line", { class: "bk-axis-line", y1: 0, y2: 4 * dir }),
        el(
          "text",
          { class: "bk-axis-text", y: below ? 15 : -7, "text-anchor": "middle" },
          formatPosition(t.value)
        )
      )
    ),
    el("text", { class: "bk-axis-text bk-axis-name", x: 0, y: y + 4 }, label)
  );
}

/** Draw the HSP diagram of *hit* into *box* (the card's [data-bk-hitmap] element). */
export function drawHitmap(box, { hit, query, qIndex, program, jobId, tooltip, onReveal }) {
  const width = box.clientWidth;
  if (!width) return;
  if (box.dataset.width === String(width)) return;
  box.dataset.width = width;
  const layout = hitmapLayout(hit, query.length, width);
  const shapes = layout.shapes.map((shape) =>
    el(
      "g",
      { class: "bk-hsp-shape", "data-hsp": shape.index },
      el("polygon", {
        class: `bk-ev-${shape.evalueClass}`,
        points: shape.points.map((p) => p.map((n) => n.toFixed(1)).join(",")).join(" "),
      }),
      shape.link &&
        el("line", {
          class: `bk-hsp-link bk-ev-${shape.evalueClass}`,
          x1: shape.link[0],
          y1: shape.link[1],
          x2: shape.link[2],
          y2: shape.link[3],
        }),
      el(
        "text",
        { class: "bk-axis-text bk-hsp-label", x: shape.labelX, y: layout.queryY - 18, "text-anchor": "middle" },
        shape.label
      )
    )
  );
  const svg = el(
    "svg",
    {
      class: "bk-hitmap",
      width: layout.width,
      height: layout.height,
      viewBox: `0 0 ${layout.width} ${layout.height}`,
      role: "img",
      "aria-label": `HSPs of hit ${hit.id} on query ${query.id}: ${hit.hsps.length}`,
    },
    axis(layout, layout.queryY, layout.queryTicks, `Query ${unit(program, "query")}`, false),
    axis(layout, layout.hitY, layout.hitTicks, `Hit ${unit(program, "hit")}`, true),
    shapes
  );
  svg.addEventListener("pointermove", (event) => {
    const g = event.target.closest(".bk-hsp-shape");
    svg.querySelectorAll(".bk-active").forEach((n) => n.classList.remove("bk-active"));
    if (!g) {
      tooltip.hide();
      return;
    }
    g.classList.add("bk-active");
    tooltip.show(hspTooltip(hit, Number(g.dataset.hsp), program), { x: event.clientX, y: event.clientY });
  });
  svg.addEventListener("pointerleave", () => {
    tooltip.hide();
    svg.querySelectorAll(".bk-active").forEach((n) => n.classList.remove("bk-active"));
  });
  svg.addEventListener("click", (event) => {
    const g = event.target.closest(".bk-hsp-shape");
    if (!g || !onReveal) return;
    tooltip.hide();
    onReveal(qIndex, hit.num, `#${query.anchor}-hit-${hit.num}-${hspLabel(Number(g.dataset.hsp))}`);
  });
  let toolbar = box.previousElementSibling;
  if (!toolbar || !toolbar.classList.contains("bk-graphic-toolbar")) {
    toolbar = document.createElement("div");
    toolbar.className = "d-flex justify-content-end gap-2 bk-graphic-toolbar";
    const name = exportBaseName(jobId, qIndex, `hit${hit.num}-hsps`);
    exportButtons(toolbar, () => box.querySelector("svg"), name);
    box.before(toolbar);
  }
  box.replaceChildren(svg);
}
