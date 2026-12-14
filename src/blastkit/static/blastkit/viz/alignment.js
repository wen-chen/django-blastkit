// Alignment cards: layout, colouring and on-demand rendering (spec v0.2 sections 5.3, 8).
// The layout functions are pure and follow blastkit.results.Hsp.blocks() exactly.

import { HSP, databaseTitles, extraCell, extraColumns } from "./data.js";
import { cardActions } from "./downloads.js";
import { drawHitmap } from "./hitmap.js";
import { frameLabel, hspLabel, strandLabel } from "./labels.js";
import { formatEvalue } from "./scale.js";

export { frameLabel, hspLabel, strandLabel } from "./labels.js";

export const BATCH = 25;
export const MIN_WIDTH = 30;
export const MAX_WIDTH = 150;
const TRANSLATED_QUERY = ["blastx", "tblastx"];
const TRANSLATED_HIT = ["tblastn", "tblastx"];

/** Pure. Residues per line: a multiple of 10 that fits *chars* minus the labels. */
export function lineWidth(chars, labelChars) {
  const fit = Math.floor((chars - labelChars) / 10) * 10;
  return Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, fit));
}

function direction(from, to, frame) {
  if (frame !== null && frame !== undefined) return frame < 0 ? -1 : 1;
  return from > to ? -1 : 1;
}

function residues(chunk) {
  let n = 0;
  for (const c of chunk) if (c !== "-") n += 1;
  return n;
}

/**
 * Pure. Split an HSP into lines of *width* columns with BLAST's coordinates.
 * *hsp* is a report.json HSP array, *strings* is [qseq, midline, hseq].
 */
export function layoutHsp(hsp, strings, program, width = 60) {
  const [qseq, midline, hseq] = strings;
  const qStep = TRANSLATED_QUERY.includes(program) ? 3 : 1;
  const hStep = TRANSLATED_HIT.includes(program) ? 3 : 1;
  const qFrom = hsp[HSP.queryFrom];
  const qTo = hsp[HSP.queryTo];
  const hFrom = hsp[HSP.hitFrom];
  const hTo = hsp[HSP.hitTo];
  const qDir = direction(qFrom, qTo, hsp[HSP.queryFrame]);
  const hDir = direction(hFrom, hTo, hsp[HSP.hitFrame]);
  let qPos = qDir > 0 ? Math.min(qFrom, qTo) : Math.max(qFrom, qTo);
  let hPos = hDir > 0 ? Math.min(hFrom, hTo) : Math.max(hFrom, hTo);
  const lines = [];
  for (let i = 0; i < qseq.length; i += width) {
    const q = qseq.slice(i, i + width);
    const h = hseq.slice(i, i + width);
    const qCount = residues(q) * qStep;
    const hCount = residues(h) * hStep;
    const qEnd = qCount ? qPos + qDir * (qCount - 1) : qPos;
    const hEnd = hCount ? hPos + hDir * (hCount - 1) : hPos;
    lines.push({
      q,
      m: midline.slice(i, i + width),
      h,
      qStart: qPos,
      qEnd,
      hStart: hPos,
      hEnd,
    });
    if (qCount) qPos = qEnd + qDir;
    if (hCount) hPos = hEnd + hDir;
  }
  const pad = Math.max(1, ...lines.flatMap((l) => [String(l.qStart).length, String(l.hStart).length]));
  return { pad, lines };
}

/** Pure. The layout as plain text, as the server writes it (Hsp.alignment_text). */
export function layoutText(layout) {
  const out = [];
  for (const l of layout.lines) {
    out.push(`Query  ${String(l.qStart).padEnd(layout.pad)}  ${l.q}  ${l.qEnd}`);
    out.push(`       ${"".padEnd(layout.pad)}  ${l.m}`);
    out.push(`Sbjct  ${String(l.hStart).padEnd(layout.pad)}  ${l.h}  ${l.hEnd}`);
    out.push("");
  }
  return out.join("\n").replace(/\n+$/, "");
}

/** Pure. Characters taken by the labels and coordinates of a layout's lines. */
export function labelChars(layout) {
  const ends = Math.max(1, ...layout.lines.flatMap((l) => [String(l.qEnd).length, String(l.hEnd).length]));
  return 7 + layout.pad + 2 + 2 + ends;
}

/** Pure. Column class: "g" gap, "i" identical, "s" similar (protein "+"), "m" mismatch. */
export function columnClass(q, m, h) {
  if (q === "-" || h === "-") return "g";
  if (q.toUpperCase() === h.toUpperCase()) return "i";
  if (m === "+") return "s";
  return "m";
}

/** Pure. Runs of equal class: [[cls, text], ...] for the residues of *seq*. */
export function runs(seq, q, m, h) {
  const out = [];
  for (let i = 0; i < seq.length; i += 1) {
    const cls = columnClass(q[i], m[i] || " ", h[i]);
    const last = out[out.length - 1];
    if (last && last[0] === cls) last[1] += seq[i];
    else out.push([cls, seq[i]]);
  }
  return out;
}

function percent(part, whole) {
  return `${whole ? Math.round((100 * part) / whole) : 0}%`;
}

/** Pure. The summary items shown above an HSP's alignment. */
export function hspSummary(hsp, program, label) {
  const len = hsp[HSP.alignLen];
  const items = [
    `${label}.`,
    `Score: ${hsp[HSP.bitScore].toFixed(1)} bits (${Math.round(hsp[HSP.score])})`,
    `E-value: ${formatEvalue(hsp[HSP.evalue])}`,
    `Identities: ${hsp[HSP.identity]}/${len} (${percent(hsp[HSP.identity], len)})`,
  ];
  if (hsp[HSP.positive] !== null && hsp[HSP.positive] !== undefined) {
    items.push(`Positives: ${hsp[HSP.positive]}/${len} (${percent(hsp[HSP.positive], len)})`);
  }
  items.push(`Gaps: ${hsp[HSP.gaps]}/${len} (${percent(hsp[HSP.gaps], len)})`);
  const strand = strandLabel(program, hsp);
  if (strand) items.push(`Strand: ${strand}`);
  const frame = frameLabel(hsp);
  if (frame) items.push(`Frame: ${frame}`);
  return items;
}

// -- DOM ---------------------------------------------------------------------------

function h(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child);
  }
  return node;
}

function label(text) {
  return h("span", { class: "bk-aln-label" }, text);
}

function sequenceRow(name, start, end, pad, seq, line) {
  const spans = runs(seq, line.q, line.m, line.h).map(([cls, text]) =>
    h("span", { class: `bk-c-${cls}` }, text)
  );
  return h(
    "div",
    {},
    label(`${name}  ${String(start).padEnd(pad)}  `),
    h("span", { class: "bk-aln-seq" }, spans),
    label(`  ${end}`)
  );
}

/** Render the lines of one HSP into *box* at *width* residues per line. */
function renderLines(box, layout) {
  const blocks = layout.lines.map((line) =>
    h(
      "div",
      { class: "bk-aln-block" },
      sequenceRow("Query", line.qStart, line.qEnd, layout.pad, line.q, line),
      h("div", {}, label(`       ${"".padEnd(layout.pad)}  `), h("span", { class: "bk-aln-mid" }, line.m)),
      sequenceRow("Sbjct", line.hStart, line.hEnd, layout.pad, line.h, line)
    )
  );
  box.replaceChildren(...blocks);
}

/** Characters of the alignment font that fit in *box*'s width. */
function charsThatFit(box) {
  const probe = h("span", { class: "bk-aln-probe", "aria-hidden": "true" }, "0".repeat(100));
  box.append(probe);
  const charWidth = probe.getBoundingClientRect().width / 100 || 8;
  probe.remove();
  return Math.floor(box.clientWidth / charWidth);
}

/**
 * Alignment cards of one query section. Loads alignments-<i>.json when the part comes
 * near the viewport and renders cards in batches of BATCH as the user scrolls.
 */
export class QueryAlignments {
  constructor({ section, query, qIndex, data, report, selection, tooltip, onReveal }) {
    this.tooltip = tooltip;
    this.onReveal = onReveal;
    this.jobId = data.job;
    this.data = data;
    this.dbTitles = databaseTitles(data);
    this.extraColumns = extraColumns(report);
    this.cardHits = new WeakMap(); // card -> hit
    this.section = section;
    this.query = query;
    this.qIndex = qIndex;
    this.program = report.program;
    this.url = data.alignments.replace("{query}", qIndex);
    this.selection = selection;
    this.part = section.querySelector('details[data-bk-section="alignments"]');
    this.box = section.querySelector("[data-bk-alignments]");
    this.rendered = 0;
    this.strings = null;
    this.loading = null;
    this.layouts = new Map(); // HSP element -> [hsp, strings]
    this.checkboxes = new Map(); // num -> checkbox
    if (!this.part || !this.box) return;
    this.watchVisibility();
    selection.subscribe(() => this.syncSelection());
  }

  watchVisibility() {
    const start = () => {
      if (this.part.open) this.load().catch(() => {});
    };
    if (typeof IntersectionObserver === "function") {
      const observer = new IntersectionObserver(
        (entries) => {
          if (entries.some((e) => e.isIntersecting)) {
            observer.disconnect();
            start();
          }
        },
        { rootMargin: "0px 0px 100% 0px" }
      );
      observer.observe(this.part);
    } else {
      start();
    }
    this.part.addEventListener("toggle", start);
  }

  /** Fetch the alignment strings once and render the first batch. */
  load() {
    if (!this.loading) {
      this.loading = fetch(this.url, { headers: { Accept: "application/json" } })
        .then((response) => {
          if (!response.ok) throw new Error(`HTTP ${response.status}`);
          return response.json();
        })
        .then((json) => {
          this.strings = new Map(json.hits.map((hit) => [hit.num, hit.hsps]));
          this.start();
        })
        .catch((error) => {
          console.warn("blastkit: alignments could not be loaded:", error);
          this.loading = null; // keep the server-rendered cards; retry on next request
          throw error;
        });
    }
    return this.loading;
  }

  start() {
    this.section.querySelectorAll('details[data-bk-section="alignments"] [data-bk-server-note]').forEach((n) => {
      n.hidden = true;
    });
    this.list = h("div", { class: "bk-hit-list" });
    this.sentinel = h("div", { class: "bk-aln-more small text-body-secondary", "aria-live": "polite" });
    this.box.replaceChildren(this.list, this.sentinel);
    this.renderUpTo(Math.min(BATCH, this.query.hits.length));
    if (typeof IntersectionObserver === "function") {
      this.more = new IntersectionObserver(
        (entries) => {
          if (entries.some((e) => e.isIntersecting)) this.renderUpTo(this.rendered + BATCH);
        },
        { rootMargin: "0px 0px 50% 0px" }
      );
      this.more.observe(this.sentinel);
    }
    this.watchResize();
  }

  renderUpTo(count) {
    const hits = this.query.hits;
    const end = Math.min(count, hits.length);
    const fragment = document.createDocumentFragment();
    const added = [];
    for (let i = this.rendered; i < end; i += 1) {
      const card = this.card(hits[i]);
      fragment.append(card);
      added.push(card);
    }
    this.list.append(fragment);
    this.rendered = end;
    for (const card of added) this.layoutCard(card);
    if (this.rendered >= hits.length) {
      if (this.more) this.more.disconnect();
      this.sentinel.textContent = "";
    } else {
      this.sentinel.textContent = `Showing alignments of ${this.rendered} of ${hits.length} hits.`;
    }
  }

  /** Make sure the card of hit *num* exists. Resolves to it (null if unknown). */
  async ensure(num) {
    await this.load();
    const index = this.query.hits.findIndex((hit) => hit.num === num);
    if (index < 0) return null;
    if (index >= this.rendered) this.renderUpTo(index + 1);
    return document.getElementById(`${this.query.anchor}-hit-${num}`);
  }

  card(hit) {
    const anchor = `${this.query.anchor}-hit-${hit.num}`;
    const checkbox = h("input", {
      type: "checkbox",
      class: "form-check-input mt-1 bk-select",
      "aria-label": `Select hit ${hit.num} ${hit.id}`,
    });
    checkbox.checked = this.selection.has(this.qIndex, hit.num);
    checkbox.addEventListener("change", () =>
      this.selection.set([[this.qIndex, hit.num]], checkbox.checked)
    );
    this.checkboxes.set(hit.num, checkbox);
    const id = hit.url
      ? h("a", { href: hit.url, target: "_blank", rel: "noopener" }, hit.id)
      : hit.id;
    const strings = this.strings.get(hit.num) || [];
    const link = (cell) => h("a", { href: cell.url, target: "_blank", rel: "noopener" }, cell.text);
    const extras = this.extraColumns
      .map((column) => [column, extraCell(column, hit)])
      .filter(([, cell]) => cell.text)
      .map(([column, cell]) =>
        h(
          "li",
          { class: "list-inline-item" },
          h("span", { class: "text-body-secondary" }, `${column.label}:`),
          " ",
          cell.url ? link(cell) : cell.text
        )
      );
    const hspLinks = hit.links || [];
    const hsps = hit.hsps.map((hsp, i) => {
      const name = hspLabel(i);
      const box = h("div", { class: "bk-alignment" });
      this.layouts.set(box, [hsp, strings[i] || ["", "", ""]]);
      return h(
        "div",
        { class: `bk-hsp${i ? " mt-3 pt-3 border-top" : ""}`, id: `${anchor}-${name}` },
        h(
          "ul",
          { class: "list-inline small mb-2" },
          hspSummary(hsp, this.program, name).map((text) => h("li", { class: "list-inline-item" }, text)),
          (hspLinks[i] || []).map((item) =>
            h("li", { class: "list-inline-item bk-hsp-link" }, link({ text: item.text || item.url, url: item.url }))
          )
        ),
        box
      );
    });
    const card = h(
      "article",
      {
        class: "bk-hit border rounded p-3 mb-3",
        id: anchor,
        "data-bk-hit": hit.num,
      },
      h(
        "div",
        { class: "d-flex gap-2 align-items-start" },
        checkbox,
        h(
          "h4",
          { class: "h6 mb-1" },
          h("span", { class: "text-body-secondary" }, `${hit.num}. `),
          h("span", { class: "font-monospace" }, id),
          hit.description ? [" ", h("span", { class: "fw-normal" }, hit.description)] : null
        )
      ),
      h(
        "div",
        { class: "small text-body-secondary mb-2 d-flex flex-wrap gap-3" },
        this.dbTitles ? h("span", {}, `Database: ${this.dbTitles.get(hit.db) || hit.db}`) : null,
        h("span", {}, `Length: ${hit.length}`),
        cardActions({ data: this.data, qIndex: this.qIndex, hit })
      ),
      extras.length ? h("ul", { class: "list-inline small mb-2 bk-hit-extra" }, extras) : null,
      h("div", { "data-bk-hitmap": "" }),
      hsps,
      h("a", { class: "small bk-back", href: `#${this.query.anchor}` }, "Back to the hit table")
    );
    card.classList.toggle("bk-selected", checkbox.checked);
    this.cardHits.set(card, hit);
    return card;
  }

  layoutCard(card) {
    const chars = this.chars || (this.chars = charsThatFit(card.querySelector(".bk-alignment") || card));
    for (const box of card.querySelectorAll(".bk-alignment")) {
      const [hsp, strings] = this.layouts.get(box);
      const probe = layoutHsp(hsp, strings, this.program, MAX_WIDTH);
      const width = lineWidth(chars, labelChars(probe));
      if (box.dataset.width === String(width)) continue;
      box.dataset.width = width;
      renderLines(box, layoutHsp(hsp, strings, this.program, width));
    }
    const map = card.querySelector("[data-bk-hitmap]");
    if (map && this.tooltip) {
      drawHitmap(map, {
        hit: this.cardHits.get(card),
        query: this.query,
        qIndex: this.qIndex,
        program: this.program,
        jobId: this.jobId,
        tooltip: this.tooltip,
        onReveal: this.onReveal,
      });
    }
  }

  /** Lay the rendered cards out again when the available width changed. */
  relayout() {
    const width = this.box.clientWidth;
    if (!width || width === this.lastWidth || !this.list) return; // closed, or unchanged
    this.lastWidth = width;
    this.chars = 0;
    for (const card of this.list.children) this.layoutCard(card);
  }

  watchResize() {
    let timer = 0;
    this.lastWidth = this.box.clientWidth;
    window.addEventListener("resize", () => {
      clearTimeout(timer);
      timer = setTimeout(() => this.relayout(), 150);
    });
    this.part.addEventListener("toggle", () => this.relayout());
  }

  syncSelection() {
    for (const [num, checkbox] of this.checkboxes) {
      const selected = this.selection.has(this.qIndex, num);
      checkbox.checked = selected;
      checkbox.closest(".bk-hit").classList.toggle("bk-selected", selected);
    }
  }
}
