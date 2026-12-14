// Graphic summary of one query's hits (spec v0.2 section 7.1).
// overviewLayout() and the label helpers are pure and tested in Node.js.

import { EVALUE_LABELS, evalueClass } from "./colors.js";
import { HSP, databaseTitles, isReverse } from "./data.js";
import { hspLabel, hspTooltip, unit } from "./labels.js";
import { formatPosition, linearScale, ticks } from "./scale.js";
import { el, exportBaseName, exportButtons } from "./svg.js";

export { hspTooltip, unit } from "./labels.js";

export const ROW_HEIGHT = 10;
export const ROW_GAP = 4;
export const LABEL_WIDTH = 44;
export const AXIS_HEIGHT = 30;
export const LEGEND_ITEM_WIDTH = 92;
export const LEGEND_ROW_HEIGHT = 18;
export const MIN_WIDTH = 320;
const MARGIN_RIGHT = 24; // room for half of the last tick label

/**
 * Pure. Positions of everything in the graphic of *hits* (in display order) for a query
 * of *queryLength*. HSPs of a row are listed weakest first, so the best is drawn on top.
 */
export function overviewLayout(hits, queryLength, width) {
  width = Math.max(MIN_WIDTH, width);
  const x0 = LABEL_WIDTH;
  const x1 = width - MARGIN_RIGHT;
  const x = linearScale([1, Math.max(2, queryLength)], [x0, x1]);
  const axis = ticks(1, queryLength, Math.max(2, Math.floor((x1 - x0) / 80)), { integer: true }).map(
    (value) => ({ value, x: x(value) })
  );
  const rows = hits.map((hit, i) => {
    const y = AXIS_HEIGHT + i * (ROW_HEIGHT + ROW_GAP);
    const hsps = hit.hsps
      .map((hsp, index) => {
        const from = Math.min(hsp[HSP.queryFrom], hsp[HSP.queryTo]);
        const to = Math.max(hsp[HSP.queryFrom], hsp[HSP.queryTo]);
        const left = x(from);
        return {
          index,
          x: left,
          width: Math.max(1, x(to) - left),
          evalueClass: evalueClass(hsp[HSP.evalue]),
          reverse: isReverse(hsp),
          evalue: hsp[HSP.evalue],
        };
      })
      .sort((a, b) => b.evalue - a.evalue || b.index - a.index);
    const lefts = hsps.map((h) => h.x);
    const rights = hsps.map((h) => h.x + h.width);
    return {
      num: hit.num,
      y,
      line: hsps.length > 1 ? [Math.min(...lefts), Math.max(...rights)] : null,
      hsps,
    };
  });
  const chartBottom = AXIS_HEIGHT + hits.length * (ROW_HEIGHT + ROW_GAP);
  const legend = legendLayout(x0, chartBottom + 8, x1 - x0);
  return { width, x0, x1, axis, rows, legend, height: legend.bottom + 6 };
}

/** Pure. Positions of the five e-value legend items, wrapping when *width* is small. */
export function legendLayout(x, y, width) {
  const columns = Math.max(1, Math.min(EVALUE_LABELS.length, Math.floor(width / LEGEND_ITEM_WIDTH)));
  const items = EVALUE_LABELS.map((label, i) => ({
    label: `E ${label}`,
    evalueClass: i + 1,
    x: x + (i % columns) * LEGEND_ITEM_WIDTH,
    y: y + Math.floor(i / columns) * LEGEND_ROW_HEIGHT,
  }));
  return { items, bottom: y + Math.ceil(EVALUE_LABELS.length / columns) * LEGEND_ROW_HEIGHT };
}

/** Pure. Tooltip lines for a row label: the hit's ID and description. */
export function rowTooltip(hit, dbTitles = null) {
  const db = dbTitles ? `Database: ${dbTitles.get(hit.db) || hit.db}` : "";
  return [`${hit.num}. ${hit.id}`, hit.description, db].filter(Boolean);
}

// -- DOM ---------------------------------------------------------------------------

/** A small left-pointing triangle marking the reverse strand, inside a bar. */
export function reverseMark(x, y, width) {
  const size = Math.min(6, Math.max(3, width - 2));
  const cx = x + Math.min(width / 2, 3 + size);
  return el("path", {
    class: "bk-reverse",
    d: `M${cx - size / 2},${y + ROW_HEIGHT / 2} l${size},-${ROW_HEIGHT / 2 - 1} v${ROW_HEIGHT - 2} z`,
  });
}

export function legend(layout) {
  const items = layout.items.map((item) =>
    el(
      "g",
      { transform: `translate(${item.x},${item.y})` },
      el("rect", { class: `bk-ev-${item.evalueClass}`, width: 14, height: 10, y: 2 }),
      el("text", { x: 19, y: 11, class: "bk-axis-text" }, item.label)
    )
  );
  return el("g", { class: "bk-legend" }, items);
}

function axisGroup(layout, label) {
  const y = AXIS_HEIGHT - 6;
  return el(
    "g",
    { class: "bk-axis" },
    el("line", { x1: layout.x0, x2: layout.x1, y1: y, y2: y, class: "bk-axis-line" }),
    layout.axis.map((t) =>
      el(
        "g",
        { transform: `translate(${t.x},${y})` },
        el("line", { y1: 0, y2: -4, class: "bk-axis-line" }),
        el("text", { y: -7, "text-anchor": "middle", class: "bk-axis-text" }, formatPosition(t.value))
      )
    ),
    el("text", { x: 0, y: y - 7, class: "bk-axis-text" }, label)
  );
}

/** The graphic summary of one query section. Draws when it comes near the viewport. */
export class Overview {
  constructor({ section, query, qIndex, data, report, tooltip, onReveal }) {
    this.section = section;
    this.query = query;
    this.qIndex = qIndex;
    this.program = report.program;
    this.limit = (data.limits && data.limits.overview_hits) || 100;
    this.jobId = data.job;
    this.dbTitles = databaseTitles(data);
    this.tooltip = tooltip;
    this.onReveal = onReveal;
    this.hits = query.hits;
    this.showAll = false;
    this.visible = false;
    this.part = section.querySelector('details[data-bk-section="overview"]');
    this.box = section.querySelector("[data-bk-overview]");
    if (!this.part || !this.box) return;
    this.part.hidden = false;
    this.byNum = new Map(query.hits.map((hit) => [hit.num, hit]));
    this.buildToolbar();
    this.graphic = document.createElement("div");
    this.graphic.className = "bk-graphic-scroll";
    this.box.append(this.toolbar, this.graphic);
    section.addEventListener("bk:hits", (e) => {
      this.hits = e.detail.hits;
      this.draw();
    });
    section.addEventListener("bk:hit-focus", (e) => this.highlight(e.detail.num));
    this.watch();
  }

  buildToolbar() {
    this.toolbar = document.createElement("div");
    this.toolbar.className = "d-flex flex-wrap align-items-center gap-2 mb-1 bk-graphic-toolbar";
    this.note = document.createElement("span");
    this.note.className = "small text-body-secondary me-auto";
    this.note.setAttribute("aria-live", "polite");
    this.more = document.createElement("button");
    this.more.type = "button";
    this.more.className = "btn btn-sm btn-outline-secondary";
    this.more.hidden = true;
    this.more.addEventListener("click", () => {
      this.showAll = !this.showAll;
      this.draw();
    });
    this.toolbar.append(this.note, this.more);
    exportButtons(this.toolbar, () => this.svg, exportBaseName(this.jobId, this.qIndex, "overview"));
  }

  watch() {
    const start = () => {
      this.visible = true;
      this.draw();
    };
    const near = () => {
      const box = this.section.getBoundingClientRect();
      return box.top < window.innerHeight * 2 && box.bottom > -window.innerHeight;
    };
    if (near()) {
      start(); // already in view: draw now rather than after the observer's first report
    } else if (typeof IntersectionObserver === "function") {
      const observer = new IntersectionObserver(
        (entries) => {
          if (entries.some((e) => e.isIntersecting)) {
            observer.disconnect();
            start();
          }
        },
        { rootMargin: "100% 0px 100% 0px" }
      );
      observer.observe(this.section);
    } else {
      start();
    }
    let timer = 0;
    window.addEventListener("resize", () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        if (this.graphic.clientWidth && this.graphic.clientWidth !== this.drawnWidth) this.draw();
      }, 150);
    });
    this.part.addEventListener("toggle", () => {
      if (this.part.open && this.graphic.clientWidth !== this.drawnWidth) this.draw();
    });
  }

  draw() {
    if (!this.visible || !this.part.open) return;
    const total = this.hits.length;
    const shown = this.showAll ? this.hits : this.hits.slice(0, this.limit);
    this.more.hidden = total <= this.limit;
    this.more.textContent = this.showAll ? `Show the first ${this.limit}` : `Show all ${total} hits`;
    this.note.textContent =
      shown.length === total ? `${total} hit${total === 1 ? "" : "s"}` : `First ${shown.length} of ${total} hits`;
    this.drawnWidth = this.graphic.clientWidth;
    const layout = overviewLayout(shown, this.query.length, this.drawnWidth);
    const rows = layout.rows.map((row) => {
      const g = el("g", { class: "bk-row", "data-num": row.num });
      g.append(
        el("rect", { class: "bk-row-bg", x: 0, y: row.y - ROW_GAP / 2, width: layout.width, height: ROW_HEIGHT + ROW_GAP }),
        el("text", { class: "bk-row-label bk-axis-text", x: LABEL_WIDTH - 6, y: row.y + ROW_HEIGHT - 1, "text-anchor": "end" }, String(row.num))
      );
      if (row.line) {
        const y = row.y + ROW_HEIGHT / 2;
        g.append(el("line", { class: "bk-hit-line", x1: row.line[0], x2: row.line[1], y1: y, y2: y }));
      }
      for (const hsp of row.hsps) {
        g.append(
          el("rect", {
            class: `bk-hsp-bar bk-ev-${hsp.evalueClass}`,
            x: hsp.x,
            y: row.y,
            width: hsp.width,
            height: ROW_HEIGHT,
            "data-hsp": hsp.index,
          })
        );
        if (hsp.reverse) g.append(reverseMark(hsp.x, row.y, hsp.width));
      }
      return g;
    });
    const svg = el(
      "svg",
      {
        class: "bk-overview",
        width: layout.width,
        height: layout.height,
        viewBox: `0 0 ${layout.width} ${layout.height}`,
        role: "img",
        "aria-label": `Graphic summary of ${shown.length} hit${shown.length === 1 ? "" : "s"} for query ${this.query.id}`,
      },
      axisGroup(layout, unit(this.program, "query")),
      rows,
      legend(layout.legend)
    );
    this.bind(svg);
    this.graphic.replaceChildren(svg);
    this.svg = svg;
    if (this.focused) this.highlight(this.focused);
  }

  bind(svg) {
    const hitOf = (target) => {
      const row = target.closest(".bk-row");
      return row ? this.byNum.get(Number(row.dataset.num)) : null;
    };
    svg.addEventListener("pointermove", (event) => {
      const hit = hitOf(event.target);
      if (!hit) {
        this.tooltip.hide();
        return;
      }
      const index = event.target.dataset.hsp;
      const lines = index === undefined ? rowTooltip(hit, this.dbTitles) : hspTooltip(hit, Number(index), this.program);
      this.tooltip.show(lines, { x: event.clientX, y: event.clientY });
    });
    svg.addEventListener("pointerleave", () => this.tooltip.hide());
    svg.addEventListener("click", (event) => {
      const hit = hitOf(event.target);
      if (!hit || !this.onReveal) return;
      this.tooltip.hide();
      const index = event.target.dataset.hsp;
      const suffix = index === undefined ? "" : `-${hspLabel(Number(index))}`;
      this.onReveal(this.qIndex, hit.num, `#${this.query.anchor}-hit-${hit.num}${suffix}`);
    });
  }

  /** Highlight the row of hit *num* (keyboard focus in the table), or none. */
  highlight(num) {
    this.focused = num;
    if (!this.svg) return;
    for (const row of this.svg.querySelectorAll(".bk-row.bk-focus")) row.classList.remove("bk-focus");
    if (num === null || num === undefined) return;
    const row = this.svg.querySelector(`.bk-row[data-num="${num}"]`);
    if (row) row.classList.add("bk-focus");
  }
}
