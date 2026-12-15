// Hit table: sorting, filtering, selection, windowing (spec v0.2 section 10).
// The functions marked "pure" do not touch the DOM and are tested in Node.js.

import { databaseTitles, extraCell, extraColumns } from "./data.js";
import { formatEvalue } from "./scale.js";

/** Rows beyond which only the rows near the viewport are rendered. */
export const WINDOW_THRESHOLD = 500;

/** Sortable columns: the summary field and the direction of "best first". */
export const SORT_COLUMNS = {
  num: { label: "#", best: "asc" },
  bitScore: { label: "Score", best: "desc" },
  evalue: { label: "E-value", best: "asc" },
  identity: { label: "Identity", best: "desc" },
  queryCover: { label: "Query cover", best: "desc" },
  length: { label: "Length", best: "desc" },
};

export const DEFAULT_SORT = { key: "num", dir: "asc" };

/** Prefix of the sort keys of number columns added by a hit_annotator. */
export const EXTRA_SORT = "x:";

function sortSpec(key) {
  return SORT_COLUMNS[key] || (key.startsWith(EXTRA_SORT) ? { best: "desc" } : null);
}

/** Pure. Sort after a click on *key*: best first, then reversed, then BLAST's order. */
export function nextSort(current, key) {
  if (key === "num" || !sortSpec(key)) return DEFAULT_SORT;
  const best = sortSpec(key).best;
  if (current.key !== key) return { key, dir: best };
  if (current.dir === best) return { key, dir: best === "asc" ? "desc" : "asc" };
  return DEFAULT_SORT;
}

function value(hit, key) {
  if (key === "num") return hit.num;
  if (key.startsWith(EXTRA_SORT)) {
    const v = hit.extra ? hit.extra[key.slice(EXTRA_SORT.length)] : undefined;
    return typeof v === "number" ? v : null;
  }
  return hit.summary[key];
}

/** Pure. A sorted copy of *hits*; ties keep BLAST's order, missing values go last. */
export function sortHits(hits, sort) {
  const sign = sort.dir === "desc" ? -1 : 1;
  return [...hits].sort((a, b) => {
    const va = value(a, sort.key);
    const vb = value(b, sort.key);
    if (va !== vb) {
      if (va === null) return 1;
      if (vb === null) return -1;
      return va < vb ? -sign : sign;
    }
    return a.num - b.num;
  });
}

/** Pure. The text the filter searches: ID, description and the extra column texts. */
export function searchText(hit, columns = []) {
  const extra = columns.map((column) => extraCell(column, hit).text).filter(Boolean);
  return [hit.id, hit.description, ...extra].join(" ").toLowerCase();
}

/**
 * Pure. Hits passing the filter {maxEvalue, minIdentity, minCover, text}; empty = any.
 * The text is searched in the ID, description and the extra *columns*.
 */
export function filterHits(hits, filter = {}, columns = []) {
  const words = (filter.text || "").toLowerCase().split(/\s+/).filter(Boolean);
  const number = (v) => (v === "" || v === null || v === undefined ? null : Number(v));
  const maxEvalue = number(filter.maxEvalue);
  const minIdentity = number(filter.minIdentity);
  const minCover = number(filter.minCover);
  return hits.filter((hit) => {
    const s = hit.summary;
    if (maxEvalue !== null && s.evalue > maxEvalue) return false;
    if (minIdentity !== null && s.identity < minIdentity) return false;
    if (minCover !== null && s.queryCover < minCover) return false;
    if (words.length) {
      const text = searchText(hit, columns);
      if (!words.every((w) => text.includes(w))) return false;
    }
    return true;
  });
}

/**
 * Pure. Rows [start, end) to render for a table body whose top is at *top* (viewport
 * pixels) with *total* rows of *rowHeight*, in a viewport of *height*.
 */
export function windowRange(top, height, rowHeight, total, overscan = 20) {
  if (!total || !(rowHeight > 0)) return [0, 0];
  const first = Math.floor(-top / rowHeight) - overscan;
  const last = Math.ceil((height - top) / rowHeight) + overscan;
  const start = Math.max(0, Math.min(total, first));
  const end = Math.max(start, Math.min(total, last));
  return [start, end];
}

/** Pure. Cell texts as the server formats them. */
export function cellTexts(hit) {
  const s = hit.summary;
  return {
    score: s.bitScore.toFixed(1),
    evalue: formatEvalue(s.evalue),
    identity: `${s.identity.toFixed(1)}%`,
    queryCover: `${s.queryCover.toFixed(0)}%`,
    length: String(s.length),
  };
}

/** Pure. "Showing 42 of 500 hits" */
export function countText(shown, total) {
  return shown === total
    ? `Showing all ${total} hit${total === 1 ? "" : "s"}`
    : `Showing ${shown} of ${total} hits`;
}

// -- DOM ---------------------------------------------------------------------------

function h(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, val] of Object.entries(attrs)) {
    if (val === null || val === undefined || val === false) continue;
    if (key === "class") node.className = val;
    else node.setAttribute(key, val === true ? "" : val);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child);
  }
  return node;
}

const COLUMNS = [
  { key: "num", sort: "num" },
  { key: "id", label: "ID" },
  { key: "description", label: "Description" },
  { key: "score", sort: "bitScore", end: true },
  { key: "evalue", sort: "evalue", end: true },
  { key: "identity", sort: "identity", end: true },
  { key: "queryCover", sort: "queryCover", end: true },
  { key: "length", sort: "length", end: true },
];

let uid = 0;

/** The interactive hit table of one query, replacing the server-rendered one. */
export class HitTable {
  constructor({ section, query, qIndex, data, report, selection, onReveal }) {
    this.section = section;
    this.query = query;
    this.qIndex = qIndex;
    this.selection = selection;
    this.onReveal = onReveal;
    this.sort = DEFAULT_SORT;
    this.filter = {};
    this.shown = query.hits;
    this.id = `bk-t${(uid += 1)}`;
    this.dbTitles = databaseTitles(data);
    this.extraColumns = extraColumns(report);
    const wrapper = section.querySelector("[data-bk-table]");
    if (!wrapper) return;
    section
      .querySelectorAll('details[data-bk-section="hits"] [data-bk-server-note]')
      .forEach((n) => {
        n.hidden = true;
      });
    this.controls = this.buildControls(data.evalue_choices || []);
    this.table = this.buildTable();
    this.body.addEventListener("change", (event) => {
      const box = event.target.closest(".bk-select");
      if (box) this.selection.set([[this.qIndex, Number(box.dataset.bkNum)]], box.checked);
    });
    const focus = (num) =>
      section.dispatchEvent(new CustomEvent("bk:hit-focus", { detail: { num } }));
    this.body.addEventListener("focusin", (event) => {
      const tr = event.target.closest("tr[data-bk-num]");
      if (tr) focus(Number(tr.dataset.bkNum));
    });
    this.body.addEventListener("focusout", () => focus(null));
    this.body.addEventListener("mouseover", (event) => {
      const tr = event.target.closest("tr[data-bk-num]");
      if (tr) focus(Number(tr.dataset.bkNum));
    });
    this.body.addEventListener("mouseleave", () => focus(null));
    wrapper.replaceChildren(this.table);
    wrapper.before(this.controls);
    this.windowed = query.hits.length > WINDOW_THRESHOLD;
    if (this.windowed) this.setupWindow();
    selection.subscribe(() => this.syncSelection());
    this.update();
  }

  buildControls(evalueChoices) {
    const field = (labelText, input) => {
      input.id = `${this.id}-${input.name}`;
      return h(
        "div",
        { class: "col-auto" },
        h("label", { class: "form-label small mb-0", for: input.id }, labelText),
        input
      );
    };
    const evalue = h(
      "select",
      { class: "form-select form-select-sm", name: "maxEvalue" },
      h("option", { value: "" }, "Any"),
      evalueChoices.map(([v, label]) => h("option", { value: String(v) }, `≤ ${label}`))
    );
    const number = (name) =>
      h("input", {
        type: "number",
        class: "form-control form-control-sm bk-filter-number",
        name,
        min: "0",
        max: "100",
        step: "1",
        inputmode: "numeric",
      });
    const text = h("input", {
      type: "search",
      class: "form-control form-control-sm",
      name: "text",
      placeholder: this.extraColumns.length ? "ID, description, ..." : "ID or description",
    });
    this.count = h("div", { class: "col-auto small text-body-secondary ms-auto", "aria-live": "polite" });
    const form = h(
      "form",
      { class: "row g-2 align-items-end mb-2 bk-hit-filter", role: "search", "aria-label": `Filter hits of ${this.query.id}` },
      field("Max e-value", evalue),
      field("Min identity %", number("minIdentity")),
      field("Min query cover %", number("minCover")),
      field("Text", text),
      this.count
    );
    form.addEventListener("submit", (e) => e.preventDefault());
    const apply = () => {
      const next = {
        maxEvalue: evalue.value,
        minIdentity: form.elements.minIdentity.value,
        minCover: form.elements.minCover.value,
        text: text.value,
      };
      if (JSON.stringify(next) === JSON.stringify(this.filter)) return;
      this.filter = next;
      this.update();
    };
    form.addEventListener("input", apply);
    form.addEventListener("change", apply);
    return form;
  }

  buildTable() {
    this.selectAll = h("input", {
      type: "checkbox",
      class: "form-check-input",
      "aria-label": "Select all shown hits",
    });
    this.selectAll.addEventListener("change", () => {
      this.selection.set(
        this.shown.map((hit) => [this.qIndex, hit.num]),
        this.selectAll.checked
      );
    });
    this.headers = new Map();
    const columns = [...COLUMNS];
    if (this.dbTitles) columns.splice(2, 0, { key: "db", label: "Database" });
    for (const column of this.extraColumns) {
      const number = column.type === "number";
      columns.push({ key: column.key, label: column.label, sort: number ? EXTRA_SORT + column.key : null, end: number });
    }
    this.columnCount = columns.length + 1;
    const ths = columns.map((col) => {
      const text = col.label || SORT_COLUMNS[col.sort].label;
      const th = h("th", { scope: "col", class: col.end ? "text-end" : null });
      if (col.sort) {
        const button = h("button", { type: "button", class: "bk-sort" }, text);
        button.addEventListener("click", () => {
          this.sort = nextSort(this.sort, col.sort);
          this.update();
        });
        th.append(button);
        this.headers.set(col.sort, th);
      } else {
        th.textContent = text;
      }
      return th;
    });
    this.body = h("tbody");
    return h(
      "table",
      { class: "table table-sm table-hover align-middle bk-hits" },
      h("thead", {}, h("tr", {}, h("th", { scope: "col", class: "bk-select-col" }, this.selectAll), ths)),
      this.body
    );
  }

  row(hit) {
    const t = cellTexts(hit);
    const checkbox = h("input", {
      type: "checkbox",
      class: "form-check-input bk-select",
      "aria-label": `Select hit ${hit.num} ${hit.id}`,
      "data-bk-num": hit.num,
    });
    const selected = this.selection.has(this.qIndex, hit.num);
    checkbox.checked = selected;
    const anchor = `#${this.query.anchor}-hit-${hit.num}`;
    const numLink = h("a", { href: anchor }, String(hit.num));
    numLink.addEventListener("click", (event) => {
      if (this.onReveal) {
        event.preventDefault();
        this.onReveal(this.qIndex, hit.num, anchor);
      }
    });
    const id = hit.url ? h("a", { href: hit.url, target: "_blank", rel: "noopener" }, hit.id) : hit.id;
    const db = this.dbTitles ? this.dbTitles.get(hit.db) || hit.db : null;
    return h(
      "tr",
      { class: selected ? "bk-selected" : null, "data-bk-num": hit.num },
      h("td", { class: "bk-select-col" }, checkbox),
      h("td", {}, numLink),
      h("td", { class: "font-monospace text-nowrap" }, id),
      db === null ? null : h("td", { class: "bk-db", title: db }, db),
      h("td", { class: "bk-description", title: hit.description }, hit.description),
      h("td", { class: "text-end" }, t.score),
      h("td", { class: "text-end text-nowrap" }, t.evalue),
      h("td", { class: "text-end" }, t.identity),
      h("td", { class: "text-end" }, t.queryCover),
      h("td", { class: "text-end" }, t.length),
      this.extraColumns.map((column) => {
        const cell = extraCell(column, hit);
        const content = cell.url ? h("a", { href: cell.url, target: "_blank", rel: "noopener" }, cell.text) : cell.text;
        return h("td", { class: column.type === "number" ? "bk-extra text-end" : "bk-extra", title: cell.text || null }, content);
      })
    );
  }

  update() {
    this.shown = sortHits(filterHits(this.query.hits, this.filter, this.extraColumns), this.sort);
    for (const [key, th] of this.headers) {
      if (this.sort.key === key && key !== "num") {
        th.setAttribute("aria-sort", this.sort.dir === "asc" ? "ascending" : "descending");
      } else if (key === "num" && this.sort.key === "num") {
        th.setAttribute("aria-sort", "ascending");
      } else {
        th.removeAttribute("aria-sort");
      }
    }
    this.count.textContent = countText(this.shown.length, this.query.hits.length);
    this.renderRows();
    this.syncSelectAll();
    this.section.dispatchEvent(
      new CustomEvent("bk:hits", { detail: { query: this.qIndex, hits: this.shown } })
    );
  }

  renderRows() {
    if (!this.windowed) {
      this.body.replaceChildren(...this.shown.map((hit) => this.row(hit)));
      return;
    }
    this.renderWindow(true);
  }

  // Windowing: fixed row height; spacer rows stand in for the rows not rendered.
  setupWindow() {
    this.table.classList.add("bk-hits-windowed");
    this.range = [-1, -1];
    let frame = 0;
    const schedule = () => {
      if (!frame) {
        frame = requestAnimationFrame(() => {
          frame = 0;
          this.renderWindow(false);
        });
      }
    };
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule, { passive: true });
    this.section.querySelector('details[data-bk-section="hits"]')?.addEventListener("toggle", schedule);
    // Print every shown row, not only those near the viewport.
    window.addEventListener("beforeprint", () => {
      this.printing = true;
      this.body.replaceChildren(...this.shown.map((hit) => this.row(hit)));
    });
    window.addEventListener("afterprint", () => {
      this.printing = false;
      this.renderWindow(true);
    });
  }

  renderWindow(force) {
    if (this.printing) return;
    if (!this.rowHeight) {
      const probe = this.row(this.query.hits[0]);
      this.body.replaceChildren(probe);
      this.rowHeight = probe.getBoundingClientRect().height || 33;
    }
    const top = this.body.getBoundingClientRect().top;
    const range = windowRange(top, window.innerHeight, this.rowHeight, this.shown.length);
    if (!force && range[0] === this.range[0] && range[1] === this.range[1]) return;
    this.range = range;
    const spacer = (rows) =>
      rows ? h("tr", { class: "bk-spacer", "aria-hidden": "true" }, h("td", { colspan: String(this.columnCount), style: `height: ${rows * this.rowHeight}px` })) : null;
    const rows = this.shown.slice(range[0], range[1]).map((hit) => this.row(hit));
    this.body.replaceChildren(
      ...[spacer(range[0]), ...rows, spacer(this.shown.length - range[1])].filter(Boolean)
    );
  }

  syncSelection() {
    for (const tr of this.body.querySelectorAll("tr[data-bk-num]")) {
      const selected = this.selection.has(this.qIndex, Number(tr.dataset.bkNum));
      tr.classList.toggle("bk-selected", selected);
      tr.querySelector(".bk-select").checked = selected;
    }
    this.syncSelectAll();
  }

  syncSelectAll() {
    const selected = this.shown.filter((hit) => this.selection.has(this.qIndex, hit.num)).length;
    this.selectAll.checked = selected > 0 && selected === this.shown.length;
    this.selectAll.indeterminate = selected > 0 && selected < this.shown.length;
    this.selectAll.disabled = this.shown.length === 0;
  }
}
