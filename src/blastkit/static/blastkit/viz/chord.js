// Chord diagram of the whole report (spec v0.2 section 7.5): queries and their top hits
// around a circle, each HSP a ribbon from its query range to its hit range. The functions
// before the DOM part are pure and tested in Node.js.

import { evalueClass } from "./colors.js";
import { HSP } from "./data.js";
import { hspTooltip, unit } from "./labels.js";
import { formatEvalue, formatPosition } from "./scale.js";
import { el, exportBaseName, exportButtons } from "./svg.js";

/** Limits of spec 7.5. */
export const MAX_QUERIES = 10;
export const MAX_ARCS = 60;
/** Number of --bk-chord-* colours; more queries reuse them in turn. */
export const COLOR_COUNT = 8;

const TAU = 2 * Math.PI;
const DEG = Math.PI / 180;

/** Pure. Factor to nucleotides for the query or hit side of *program*. */
export function nucleotideFactor(program, side) {
  return unit(program, side) === "aa" && program !== "blastp" ? 3 : 1;
}

/** Pure. 1-based positions *from*..*to* as [start, end] offsets times *factor*; reversed stays reversed. */
export function span(from, to, factor = 1) {
  return from <= to ? [(from - 1) * factor, to * factor] : [from * factor, (to - 1) * factor];
}

/**
 * Pure. The sequences and ribbons of the diagram: every query with hits, then the first
 * *topHits* hits of each (a sequence hit by several queries appears once, in the group of
 * the first). Lengths and positions are in nucleotides for translated searches.
 * Returns {error} when over the limits.
 */
export function chordData(report, topHits) {
  const program = report.program;
  const qf = nucleotideFactor(program, "query");
  const hf = nucleotideFactor(program, "hit");
  const queries = report.queries.filter((q) => q.hits.length);
  if (queries.length > MAX_QUERIES) {
    return { error: `Too many sequences for a chord diagram (limit: ${MAX_QUERIES} queries with hits).` };
  }
  const arcs = queries.map((q, group) => ({
    kind: "query",
    key: `q${q.index}`,
    id: q.id,
    description: q.description || "",
    length: q.length,
    scaled: q.length * qf,
    group,
    query: q.index,
  }));
  const hitArcs = new Map();
  const ribbons = [];
  queries.forEach((q, group) => {
    for (const hit of q.hits.slice(0, topHits)) {
      // The same ID may be in two databases of one search.
      const key = `h${hit.db ? `${hit.db}|` : ""}${hit.seqid || hit.id}`;
      let arc = hitArcs.get(key);
      if (!arc) {
        arc = {
          kind: "hit",
          key,
          id: hit.id,
          description: hit.description || "",
          length: hit.length,
          scaled: hit.length * hf,
          group,
          hits: [],
        };
        hitArcs.set(key, arc);
      }
      arc.hits.push({ query: q.index, num: hit.num });
      hit.hsps.forEach((hsp, index) => {
        ribbons.push({
          group,
          query: q.index,
          queryKey: `q${q.index}`,
          hitKey: key,
          num: hit.num,
          hsp: index,
          evalueClass: evalueClass(hsp[HSP.evalue]),
          // [from, to] in arc units; to < from on the minus strand
          q: span(hsp[HSP.queryFrom], hsp[HSP.queryTo], qf),
          h: span(hsp[HSP.hitFrom], hsp[HSP.hitTo], hf),
        });
      });
    }
  });
  arcs.push(...hitArcs.values());
  if (arcs.length > MAX_ARCS) {
    return { error: `Too many sequences for a chord diagram (limit: ${MAX_ARCS} sequences).` };
  }
  return { arcs, ribbons };
}

/**
 * Pure. Start and end angles (radians, clockwise from 12 o'clock) of arcs with the given
 * lengths: proportional, but at least *minDeg* each (less when there are many), with
 * *gapDeg* between them.
 */
export function arcAngles(lengths, { gapDeg = 2, minDeg = 3 } = {}) {
  const n = lengths.length;
  if (!n) return [];
  const gap = (n > 1 ? gapDeg : 0) * DEG;
  const available = TAU - n * gap;
  const min = Math.min(minDeg * DEG, available / n);
  const fixed = new Array(n).fill(false);
  let sizes = [];
  for (;;) {
    const fixedCount = fixed.filter(Boolean).length;
    const free = lengths.reduce((sum, len, i) => sum + (fixed[i] ? 0 : Math.max(len, 0)), 0);
    const rest = available - fixedCount * min;
    sizes = lengths.map((len, i) => {
      if (fixed[i]) return min;
      return free > 0 ? (rest * Math.max(len, 0)) / free : rest / (n - fixedCount);
    });
    let changed = false;
    sizes.forEach((size, i) => {
      if (!fixed[i] && size < min) {
        fixed[i] = true;
        changed = true;
      }
    });
    if (!changed) break;
  }
  const out = [];
  let angle = gap / 2;
  for (const size of sizes) {
    out.push({ start: angle, end: angle + size });
    angle += size + gap;
  }
  return out;
}

/** Pure. Angle of *position* (arc units, 0 to length) on an arc. */
export function angleOf(arc, position) {
  const fraction = arc.scaled ? Math.min(1, Math.max(0, position / arc.scaled)) : 0;
  return arc.start + fraction * (arc.end - arc.start);
}

/** Pure. Point at *radius* and *angle* around the centre (0, 0). */
export function point(radius, angle) {
  return [radius * Math.sin(angle), -radius * Math.cos(angle)];
}

function num(value) {
  return (Math.abs(value) < 0.005 ? 0 : value).toFixed(2);
}

function fmt([x, y]) {
  return `${num(x)},${num(y)}`;
}

function arcTo(radius, from, to) {
  const large = Math.abs(to - from) > Math.PI ? 1 : 0;
  const sweep = to >= from ? 1 : 0;
  return `A${radius},${radius} 0 ${large} ${sweep} ${fmt(point(radius, to))}`;
}

/** Pure. SVG path of a ring segment between radii *inner* and *outer*. */
export function arcPath(inner, outer, start, end) {
  return [
    `M${fmt(point(outer, start))}`,
    arcTo(outer, start, end),
    `L${fmt(point(inner, end))}`,
    arcTo(inner, end, start),
    "Z",
  ].join(" ");
}

/**
 * Pure. SVG path of a ribbon from angles [a0, a1] to [b0, b1] on a circle of *radius*;
 * b1 < b0 (minus strand) gives a twisted ribbon.
 */
export function ribbonPath(radius, [a0, a1], [b0, b1]) {
  return [
    `M${fmt(point(radius, a0))}`,
    arcTo(radius, a0, a1),
    `Q0,0 ${fmt(point(radius, b0))}`,
    arcTo(radius, b0, b1),
    `Q0,0 ${fmt(point(radius, a0))}`,
    "Z",
  ].join(" ");
}

/** Pure. Position of a label at *angle* outside *radius*: read outwards, never upside down. */
export function labelPlacement(radius, angle) {
  const [x, y] = point(radius, angle);
  const flip = angle > Math.PI;
  let rotate = angle / DEG - 90 + (flip ? 180 : 0);
  if (rotate > 180) rotate -= 360;
  return { x, y, rotate: Number(rotate.toFixed(1)), anchor: flip ? "end" : "start" };
}

/** Pure. *text* cut to *max* characters with an ellipsis. */
export function shorten(text, max = 20) {
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

/** Pure. Geometry for a chart *size* pixels square: arcs with angles, ribbon paths, labels. */
export function chordLayout(chord, size) {
  const margin = Math.min(130, size * 0.24);
  const outer = Math.max(20, size / 2 - margin);
  const inner = outer - Math.max(6, Math.min(14, outer * 0.06));
  const angles = arcAngles(chord.arcs.map((a) => a.scaled));
  const arcs = chord.arcs.map((arc, i) => {
    const placed = { ...arc, ...angles[i] };
    const mid = (placed.start + placed.end) / 2;
    placed.path = arcPath(inner, outer, placed.start, placed.end);
    // A label needs about 11 px along the circle.
    placed.label = (placed.end - placed.start) * outer >= 11 ? labelPlacement(outer + 6, mid) : null;
    return placed;
  });
  const byKey = new Map(arcs.map((a) => [a.key, a]));
  const ribbons = chord.ribbons.map((ribbon) => {
    const qa = byKey.get(ribbon.queryKey);
    const ha = byKey.get(ribbon.hitKey);
    const a = ribbon.q.map((p) => angleOf(qa, p));
    const b = ribbon.h.map((p) => angleOf(ha, p));
    return { ...ribbon, path: ribbonPath(inner - 1, a, b) };
  });
  return { size, outer, inner, arcs, ribbons };
}

/** Pure. Rows of the "Data" table: query, hit, HSPs, best e-value. */
export function chordRows(report, topHits) {
  const rows = [];
  for (const query of report.queries) {
    for (const hit of query.hits.slice(0, topHits)) {
      const best = Math.min(...hit.hsps.map((h) => h[HSP.evalue]));
      rows.push([query.id, `${hit.num}. ${hit.id}`, hit.hsps.length, formatEvalue(best)]);
    }
  }
  return rows;
}

// -- DOM ---------------------------------------------------------------------------

/** The "Chord diagram" section of the result page: drawn when it is opened. */
export function setupChord(root, { data, report, tooltip }) {
  const part = root.querySelector('details[data-bk-section="chord"]');
  const box = part && part.querySelector("[data-bk-chord]");
  if (!part || !box || !report.queries.some((q) => q.hits.length)) return;
  part.hidden = false;
  const topHits = (data.limits && data.limits.chord_top_hits) || 5;
  let chart = null;
  const draw = () => {
    if (!part.open) return;
    if (!chart) chart = new ChordChart(box, { data, report, tooltip, topHits });
    chart.draw();
  };
  part.addEventListener("toggle", draw);
  draw();
}

class ChordChart {
  constructor(box, { data, report, tooltip, topHits }) {
    this.report = report;
    this.tooltip = tooltip;
    this.chord = chordData(report, topHits);
    const note = document.createElement("p");
    note.className = "small text-body-secondary mb-2";
    if (this.chord.error) {
      note.textContent = this.chord.error;
      box.append(note);
      return;
    }
    note.textContent =
      `Queries (grey) and their first ${topHits} hits, coloured by query; each band is an HSP, ` +
      "more opaque for lower e-values. Hover over a sequence to show its bands.";
    const toolbar = document.createElement("div");
    toolbar.className = "d-flex flex-wrap align-items-center gap-2 mb-1 bk-graphic-toolbar";
    const spacer = document.createElement("span");
    spacer.className = "me-auto";
    toolbar.append(spacer);
    exportButtons(toolbar, () => this.svg, exportBaseName(data.job, null, "chord"));
    this.graphic = document.createElement("div");
    this.graphic.className = "bk-graphic-scroll";
    box.append(note, toolbar, this.graphic, this.dataTable(topHits));
    let timer = 0;
    window.addEventListener("resize", () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        if (this.graphic.clientWidth && this.size() !== this.drawnSize) this.draw();
      }, 150);
    });
  }

  size() {
    return Math.max(320, Math.min(720, this.graphic.clientWidth));
  }

  dataTable(topHits) {
    const details = document.createElement("details");
    details.className = "small mt-1 bk-histogram-data";
    const summary = document.createElement("summary");
    summary.textContent = "Data";
    const table = document.createElement("table");
    table.className = "table table-sm w-auto mb-0";
    const row = (cells, tag) => {
      const tr = document.createElement("tr");
      for (const cell of cells) {
        const td = document.createElement(tag);
        td.textContent = String(cell);
        if (tag === "th") td.scope = "col";
        tr.append(td);
      }
      return tr;
    };
    const thead = document.createElement("thead");
    thead.append(row(["Query", "Hit", "HSPs", "Best e-value"], "th"));
    const tbody = document.createElement("tbody");
    for (const cells of chordRows(this.report, topHits)) tbody.append(row(cells, "td"));
    table.append(thead, tbody);
    details.append(summary, table);
    return details;
  }

  draw() {
    if (this.chord.error || !this.graphic.clientWidth) return;
    const size = this.size();
    this.drawnSize = size;
    const layout = chordLayout(this.chord, size);
    const color = (group) => `bk-chord-c${(group % COLOR_COUNT) + 1}`;
    const ribbons = layout.ribbons.map((r, i) =>
      el("path", {
        class: `bk-ribbon ${color(r.group)} bk-chord-ev-${r.evalueClass}`,
        d: r.path,
        "data-ribbon": i,
      })
    );
    const arcs = layout.arcs.map((arc, i) =>
      el(
        "g",
        { class: "bk-chord-arc", "data-arc": i },
        el("path", { class: arc.kind === "query" ? "bk-chord-query" : color(arc.group), d: arc.path }),
        arc.label
          ? el(
              "text",
              {
                class: "bk-axis-text",
                transform: `translate(${arc.label.x.toFixed(1)},${arc.label.y.toFixed(1)}) rotate(${arc.label.rotate})`,
                "text-anchor": arc.label.anchor,
                "dominant-baseline": "middle",
              },
              shorten(arc.id)
            )
          : null
      )
    );
    const half = size / 2;
    const queries = layout.arcs.filter((a) => a.kind === "query").length;
    const svg = el(
      "svg",
      {
        class: "bk-chord",
        width: size,
        height: size,
        viewBox: `${-half} ${-half} ${size} ${size}`,
        role: "img",
        "aria-label":
          `Chord diagram of ${queries} quer${queries === 1 ? "y" : "ies"}, ` +
          `${layout.arcs.length - queries} hit sequences and ${layout.ribbons.length} HSPs`,
      },
      el("g", { class: "bk-ribbons" }, ribbons),
      arcs
    );
    svg.addEventListener("pointermove", (event) => this.hover(event, layout));
    svg.addEventListener("pointerleave", () => this.clear());
    this.graphic.replaceChildren(svg);
    this.svg = svg;
  }

  clear() {
    this.tooltip.hide();
    if (!this.svg) return;
    this.svg.classList.remove("bk-focus");
    for (const node of this.svg.querySelectorAll(".bk-on")) node.classList.remove("bk-on");
  }

  hover(event, layout) {
    const pointer = { x: event.clientX, y: event.clientY };
    const arcNode = event.target.closest(".bk-chord-arc");
    const ribbonNode = event.target.closest(".bk-ribbon");
    this.clear();
    if (arcNode) {
      const arc = layout.arcs[Number(arcNode.dataset.arc)];
      this.svg.classList.add("bk-focus");
      layout.ribbons.forEach((r, i) => {
        if (r.queryKey === arc.key || r.hitKey === arc.key) {
          this.svg.querySelector(`[data-ribbon="${i}"]`).classList.add("bk-on");
        }
      });
      const side = arc.kind === "query" ? "query" : "hit";
      const lines = [`${arc.kind === "query" ? "Query" : "Hit"} ${arc.id}`];
      if (arc.description) lines.push(arc.description);
      lines.push(`${formatPosition(arc.length)} ${unit(this.report.program, side)}`);
      if (arc.hits) {
        lines.push(arc.hits.map((h) => `${this.report.queries[h.query].id}: hit ${h.num}`).join(" · "));
      }
      this.tooltip.show(lines, pointer);
    } else if (ribbonNode) {
      const r = layout.ribbons[Number(ribbonNode.dataset.ribbon)];
      const query = this.report.queries[r.query];
      const hit = query.hits.find((h) => h.num === r.num);
      this.svg.classList.add("bk-focus");
      ribbonNode.classList.add("bk-on");
      this.tooltip.show([`Query ${query.id}`, ...hspTooltip(hit, r.hsp, this.report.program)], pointer);
    }
  }
}
