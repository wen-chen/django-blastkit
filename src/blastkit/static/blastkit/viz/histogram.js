// A bar chart of binned counts, optionally stacked by e-value class, with a data table
// (spec v0.2 sections 7.3 and 7.4). histogramLayout() is pure and tested in Node.js.

import { EVALUE_LABELS } from "./colors.js";
import { linearScale, ticks } from "./scale.js";
import { el, exportButtons } from "./svg.js";

export const HEIGHT = 190;
export const MIN_WIDTH = 320;
const LEFT = 46;
const RIGHT = 18;
const TOP = 10;
const MARKER_SPACE = 14; // room above the bars for the marker label (drawn at y = 12)
const BOTTOM = 42;
const CHAR_WIDTH = 6.5; // px per character of an 11 px axis label, roughly

/** Pure. The total count of a bin: its count, or the sum of its segments. */
export function binTotal(bin) {
  return bin.segments ? bin.segments.reduce((sum, s) => sum + s.count, 0) : bin.count;
}

/** Pure. Every k-th label so that labels of *chars* characters fit *space* px apart. */
export function thin(count, space, chars) {
  const need = chars * CHAR_WIDTH + 10;
  return Math.max(1, Math.ceil(need / Math.max(1, space)));
}

/**
 * Pure. Bar positions for *bins* ({label, start, end, count | segments: [{evalueClass,
 * count}], tick}). Labels go at bin centres (tick) or, with `edges`, at bin edges
 * (edges[i] for the edge before bin i, edges[n] after the last). *marker* ({value, label})
 * draws a vertical line at *value* on a continuous axis from bins[0].start to the end.
 */
export function histogramLayout(bins, width, { edges = null, marker = null } = {}) {
  width = Math.max(MIN_WIDTH, width);
  const x0 = LEFT;
  const x1 = width - RIGHT;
  const y0 = HEIGHT - BOTTOM;
  const n = Math.max(1, bins.length);
  const band = (x1 - x0) / n;
  const max = Math.max(1, ...bins.map(binTotal));
  const yTicks = ticks(0, max, 4, { integer: true });
  const top = Math.max(max, yTicks.at(-1));
  const y = linearScale([0, top], [y0, marker ? TOP + MARKER_SPACE : TOP]);
  const gap = band > 6 ? 1 : 0;
  const bars = bins.map((bin, i) => {
    const x = x0 + i * band + gap;
    const w = Math.max(1, band - 2 * gap);
    let base = 0;
    const parts = bin.segments || [{ evalueClass: null, count: bin.count }];
    const segments = parts
      .filter((s) => s.count > 0)
      .map((s) => {
        const segment = { evalueClass: s.evalueClass, count: s.count, y: y(base + s.count) };
        segment.height = y(base) - segment.y;
        base += s.count;
        return segment;
      });
    return { index: i, x, width: w, total: binTotal(bin), segments };
  });
  let xTicks;
  if (edges) {
    const k = thin(n, band, Math.max(...edges.map((e) => String(e).length)));
    xTicks = edges
      .map((label, i) => ({ x: x0 + i * band, label: String(label) }))
      .filter((_, i) => i % k === 0 || i === n);
    // keep the last edge unless it collides with the previous one
    if (xTicks.length > 1 && xTicks.at(-1).x - xTicks.at(-2).x < band * k * 0.75) {
      xTicks.splice(-2, 1);
    }
  } else {
    const k = thin(n, band, Math.max(...bins.map((b) => String(b.tick).length)));
    xTicks = bins
      .map((bin, i) => ({ x: x0 + (i + 0.5) * band, label: String(bin.tick) }))
      .filter((_, i) => i % k === 0);
  }
  let markerLine = null;
  if (marker && bins.length) {
    const start = bins[0].start;
    const end = bins.at(-1).end;
    if (end > start && marker.value >= start && marker.value <= end) {
      markerLine = { x: x0 + ((marker.value - start) / (end - start)) * (x1 - x0), label: marker.label };
    } else {
      // off the axis: a label at the edge on that side, without a line
      const right = marker.value > end;
      markerLine = { x: right ? x1 : x0, label: right ? `${marker.label} →` : `← ${marker.label}`, offscale: true };
    }
  }
  return {
    width,
    height: HEIGHT,
    x0,
    x1,
    y0,
    bars,
    xTicks,
    yTicks: yTicks.map((value) => ({ value, y: y(value) })),
    marker: markerLine,
  };
}

/** Pure. Rows of the data table: [label, total, ...counts per e-value class]. */
export function tableRows(bins) {
  return bins.map((bin) => {
    const row = [bin.label, binTotal(bin)];
    if (bin.segments) {
      for (let c = 1; c <= EVALUE_LABELS.length; c++) {
        const s = bin.segments.find((x) => x.evalueClass === c);
        row.push(s ? s.count : 0);
      }
    }
    return row;
  });
}

// -- DOM ---------------------------------------------------------------------------

/**
 * A histogram in *box*: toolbar (title, SVG/PNG export), chart, and a "Data" table.
 * Call update(spec) with {bins, edges, marker, xLabel, yLabel, unitLabel}; it redraws
 * on resize.
 */
export class Histogram {
  constructor(box, { title, exportName, tooltip }) {
    this.box = box;
    this.tooltip = tooltip;
    this.spec = null;
    const toolbar = document.createElement("div");
    toolbar.className = "d-flex flex-wrap align-items-center gap-2 mb-1 bk-graphic-toolbar";
    const heading = document.createElement(title ? "h4" : "span");
    heading.className = "h6 mb-0 me-auto";
    heading.textContent = title;
    toolbar.append(heading);
    exportButtons(toolbar, () => this.svg, exportName);
    this.graphic = document.createElement("div");
    this.graphic.className = "bk-graphic-scroll";
    this.data = document.createElement("details");
    this.data.className = "small mt-1 bk-histogram-data";
    const summary = document.createElement("summary");
    summary.textContent = "Data";
    this.table = document.createElement("table");
    this.table.className = "table table-sm w-auto mb-0";
    this.data.append(summary, this.table);
    box.append(toolbar, this.graphic, this.data);
    let timer = 0;
    window.addEventListener("resize", () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        if (this.spec && this.graphic.clientWidth && this.graphic.clientWidth !== this.drawnWidth) {
          this.draw();
        }
      }, 150);
    });
  }

  update(spec) {
    this.spec = spec;
    this.draw();
    this.fillTable();
  }

  draw() {
    const spec = this.spec;
    if (!this.graphic.clientWidth) return; // hidden: drawn when shown (call draw())
    this.drawnWidth = this.graphic.clientWidth;
    const layout = histogramLayout(spec.bins, this.drawnWidth, spec);
    const bars = layout.bars.map((bar) =>
      el(
        "g",
        { class: "bk-bar", "data-bin": bar.index },
        el("rect", {
          class: "bk-bar-bg",
          x: bar.x,
          y: 0,
          width: bar.width,
          height: layout.y0,
        }),
        bar.segments.map((s) =>
          el("rect", {
            class: s.evalueClass ? `bk-ev-${s.evalueClass}` : "bk-bar-fill",
            x: bar.x,
            y: s.y,
            width: bar.width,
            height: Math.max(0, s.height),
          })
        )
      )
    );
    const axis = el(
      "g",
      { class: "bk-axis" },
      el("line", { class: "bk-axis-line", x1: layout.x0, x2: layout.x1, y1: layout.y0, y2: layout.y0 }),
      layout.xTicks.map((t) =>
        el(
          "g",
          { transform: `translate(${t.x},${layout.y0})` },
          el("line", { class: "bk-axis-line", y1: 0, y2: 4 }),
          el("text", { class: "bk-axis-text", y: 15, "text-anchor": "middle" }, t.label)
        )
      ),
      el("text", { class: "bk-axis-text", x: (layout.x0 + layout.x1) / 2, y: layout.height - 6, "text-anchor": "middle" }, spec.xLabel),
      layout.yTicks.map((t) =>
        el(
          "text",
          { class: "bk-axis-text", x: layout.x0 - 6, y: t.y + 4, "text-anchor": "end" },
          String(t.value)
        )
      ),
      el(
        "text",
        { class: "bk-axis-text", transform: `translate(11,${layout.y0 / 2}) rotate(-90)`, "text-anchor": "middle" },
        spec.yLabel
      )
    );
    const grid = el(
      "g",
      { class: "bk-grid" },
      layout.yTicks.map((t) =>
        el("line", { class: "bk-grid-line", x1: layout.x0, x2: layout.x1, y1: t.y, y2: t.y })
      )
    );
    const marker = layout.marker
      ? el(
          "g",
          { class: "bk-marker" },
          layout.marker.offscale
            ? null
            : el("line", { x1: layout.marker.x, x2: layout.marker.x, y1: 2, y2: layout.y0 }),
          el(
            "text",
            {
              class: "bk-axis-text",
              x: layout.marker.x + (layout.marker.x > (layout.x0 + layout.x1) / 2 ? -4 : 4),
              y: 12,
              "text-anchor": layout.marker.x > (layout.x0 + layout.x1) / 2 ? "end" : "start",
            },
            layout.marker.label
          )
        )
      : null;
    const svg = el(
      "svg",
      {
        class: "bk-histogram",
        width: layout.width,
        height: layout.height,
        viewBox: `0 0 ${layout.width} ${layout.height}`,
        role: "img",
        "aria-label": spec.ariaLabel || spec.xLabel,
      },
      grid,
      bars,
      axis,
      marker
    );
    svg.addEventListener("pointermove", (event) => {
      const g = event.target.closest(".bk-bar");
      if (!g) {
        this.tooltip.hide();
        return;
      }
      const bin = spec.bins[Number(g.dataset.bin)];
      const lines = [bin.label, `${binTotal(bin)} ${spec.countName || "hits"}`];
      if (bin.segments) {
        for (const s of bin.segments) {
          if (s.count) lines.push(`E ${EVALUE_LABELS[s.evalueClass - 1]}: ${s.count}`);
        }
      }
      this.tooltip.show(lines, { x: event.clientX, y: event.clientY });
    });
    svg.addEventListener("pointerleave", () => this.tooltip.hide());
    this.graphic.replaceChildren(svg);
    this.svg = svg;
  }

  fillTable() {
    const spec = this.spec;
    const stacked = spec.bins.some((b) => b.segments);
    const head = [spec.binName || "Range", spec.countName || "Hits"];
    if (stacked) head.push(...EVALUE_LABELS.map((label) => `E ${label}`));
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
    thead.append(row(head, "th"));
    const tbody = document.createElement("tbody");
    for (const cells of tableRows(spec.bins)) tbody.append(row(cells, "td"));
    this.table.replaceChildren(thead, tbody);
  }
}
