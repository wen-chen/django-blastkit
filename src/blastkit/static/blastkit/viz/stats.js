// Binning for the length distribution (per query) and the report statistics
// (spec v0.2 sections 7.3 and 7.4), and the "Statistics" section. The functions before
// the DOM part are pure and tested in Node.js.

import { evalueClass } from "./colors.js";
import { HSP, queryRange } from "./data.js";
import { Histogram } from "./histogram.js";
import { unit } from "./labels.js";
import { formatPosition, niceStep } from "./scale.js";
import { exportBaseName } from "./svg.js";

const CLASSES = [1, 2, 3, 4, 5];

/** Pure. The query length in the units of the hit sequences (spec 7.3). */
export function queryLengthInHitUnits(program, length) {
  if (program === "blastx") return Math.round(length / 3);
  if (program === "tblastn") return length * 3;
  return length;
}

/** Pure. Bins of 10-30 nice widths covering *values* (and *include*, if given). */
export function niceBins(values, include = null) {
  const all = include === null ? values : [...values, include];
  if (!all.length) return [];
  const min = Math.min(...all);
  const max = Math.max(...all);
  const target = Math.min(30, Math.max(10, Math.round(Math.sqrt(values.length) * 2)));
  if (min === max) {
    const step = Math.max(1, niceStep(Math.max(1, min), 10));
    const start = Math.floor(min / step) * step;
    return [{ start, end: start + step }];
  }
  let step = niceStep(max - min, target);
  if (Number.isInteger(min) && Number.isInteger(max)) step = Math.max(1, Math.round(step));
  const start = Math.floor(min / step) * step;
  const count = Math.max(1, Math.floor((max - start) / step) + 1);
  return Array.from({ length: count }, (_, i) => ({ start: start + i * step, end: start + (i + 1) * step }));
}

function binIndex(bins, value) {
  const i = Math.floor((value - bins[0].start) / (bins[0].end - bins[0].start));
  return Math.min(bins.length - 1, Math.max(0, i));
}

function stacked(bins) {
  return bins.map((bin) => ({ ...bin, segments: CLASSES.map((c) => ({ evalueClass: c, count: 0 })) }));
}

/**
 * Pure. Histogram of hit lengths, stacked by each hit's best e-value class, with a
 * marker at the query length (in hit units).
 */
export function lengthHistogram(hits, program, queryLength) {
  const target = queryLengthInHitUnits(program, queryLength);
  const lengths = hits.map((h) => h.length);
  // Stretch the axis to the query length only when it is near the hit lengths.
  const near = target <= Math.max(...lengths) * 1.5 && target >= Math.min(...lengths) / 1.5;
  const bins = stacked(niceBins(lengths, near ? target : null));
  for (const hit of hits) {
    const best = Math.min(...hit.hsps.map((x) => x[HSP.evalue]));
    bins[binIndex(bins, hit.length)].segments[evalueClass(best) - 1].count += 1;
  }
  const u = unit(program, "hit");
  for (const bin of bins) bin.label = `${formatPosition(bin.start)}–${formatPosition(bin.end - 1)} ${u}`;
  return {
    bins,
    edges: [...bins.map((b) => formatPosition(b.start)), formatPosition(bins.at(-1).end)],
    marker: { value: target, label: `Query: ${formatPosition(target)} ${u}` },
    xLabel: `Hit length (${u})`,
    yLabel: "Hits",
    binName: "Length",
  };
}

function decadeLabel(exponent) {
  if (exponent === 0) return "1";
  if (exponent === 1) return "10";
  return `1e${exponent}`;
}

/** Pure. Histogram of e-values: one bin for 0, then decades (grouped to at most ~15 bins). */
export function evalueHistogram(values) {
  const zero = values.filter((v) => v === 0).length;
  const exponents = values.filter((v) => v > 0).map((v) => Math.floor(Math.log10(v)));
  const bins = [];
  if (zero || !exponents.length) bins.push({ label: "E = 0", tick: "0", count: zero });
  if (exponents.length) {
    const min = Math.min(...exponents);
    const max = Math.max(...exponents);
    const step = Math.max(1, Math.round(niceStep(Math.max(1, max - min + 1), 15)));
    const first = Math.floor(min / step) * step;
    for (let e = first; e <= max; e += step) {
      bins.push({
        label: `${decadeLabel(e)} ≤ E < ${decadeLabel(e + step)}`,
        tick: decadeLabel(e),
        count: exponents.filter((x) => x >= e && x < e + step).length,
      });
    }
  }
  return { bins, xLabel: "E-value (best per hit)", yLabel: "Hits", binName: "E-value" };
}

/** Pure. Histogram of percentages in 5% bins (100% counts in the last one). */
export function percentHistogram(values, xLabel, countName) {
  const bins = Array.from({ length: 20 }, (_, i) => ({
    label: i === 19 ? "95–100%" : `${i * 5}–${i * 5 + 5}%`,
    start: i * 5,
    end: i * 5 + 5,
    count: 0,
  }));
  for (const v of values) bins[Math.min(19, Math.max(0, Math.floor(v / 5)))].count += 1;
  return {
    bins,
    edges: Array.from({ length: 21 }, (_, i) => String(i * 5)),
    xLabel,
    yLabel: countName === "HSPs" ? "HSPs" : "Hits",
    countName,
    binName: "Range",
  };
}

/** Pure. Histogram of HSP counts: 1-9 and "≥ 10". */
export function hspCountHistogram(counts) {
  const bins = Array.from({ length: 10 }, (_, i) => ({
    label: i === 9 ? "10 or more HSPs" : `${i + 1} HSP${i ? "s" : ""}`,
    tick: i === 9 ? "≥10" : String(i + 1),
    count: 0,
  }));
  for (const n of counts) bins[Math.min(9, n - 1)].count += 1;
  return { bins, xLabel: "HSPs per hit", yLabel: "Hits", binName: "HSPs" };
}

/** Pure. The five report histograms (spec 7.4) for *queries* (indexed report queries). */
export function reportStatistics(queries) {
  const evalues = [];
  const identities = [];
  const hspCounts = [];
  const hspCover = [];
  const hitCover = [];
  for (const query of queries) {
    for (const hit of query.hits) {
      evalues.push(Math.min(...hit.hsps.map((x) => x[HSP.evalue])));
      hspCounts.push(hit.hsps.length);
      hitCover.push(hit.summary ? hit.summary.queryCover : 0);
      for (const hsp of hit.hsps) {
        identities.push(hsp[HSP.alignLen] ? (100 * hsp[HSP.identity]) / hsp[HSP.alignLen] : 0);
        const [from, to] = queryRange(hsp);
        hspCover.push(query.length ? Math.min(100, (100 * (to - from + 1)) / query.length) : 0);
      }
    }
  }
  return [
    { key: "evalue", title: "E-value", ...evalueHistogram(evalues) },
    { key: "identity", title: "Identity", ...percentHistogram(identities, "Identity (%) per HSP", "HSPs") },
    { key: "hsps", title: "HSPs per hit", ...hspCountHistogram(hspCounts) },
    {
      key: "hsp-cover",
      title: "Query coverage per HSP",
      ...percentHistogram(hspCover, "Query coverage (%) per HSP", "HSPs"),
    },
    {
      key: "hit-cover",
      title: "Query coverage per hit",
      ...percentHistogram(hitCover, "Query coverage (%) per hit", "Hits"),
    },
  ];
}

// -- DOM ---------------------------------------------------------------------------

/** The "Statistics" section of the result page: drawn when it is opened. */
export function setupStatistics(root, { data, report, tooltip }) {
  const part = root.querySelector('details[data-bk-section="statistics"]');
  const box = part && part.querySelector("[data-bk-statistics]");
  const withHits = report.queries.filter((q) => q.hits.length);
  if (!part || !box || !withHits.length) return;
  part.hidden = false;
  let charts = null;
  let select = null;
  const chosen = () => (select && select.value !== "all" ? [report.queries[Number(select.value)]] : report.queries);
  const draw = () => {
    if (!part.open) return;
    if (!charts) {
      if (withHits.length > 1) {
        const label = document.createElement("label");
        label.className = "small d-inline-flex align-items-center gap-2 mb-2";
        label.textContent = "Show";
        select = document.createElement("select");
        select.className = "form-select form-select-sm w-auto";
        select.add(new Option("All queries", "all"));
        for (const q of withHits) select.add(new Option(`Query ${q.index + 1}: ${q.id}`, String(q.index)));
        select.addEventListener("change", update);
        label.append(select);
        box.append(label);
      }
      const grid = document.createElement("div");
      grid.className = "bk-stat-grid";
      box.append(grid);
      charts = reportStatistics([]).map((spec) => {
        const cell = document.createElement("div");
        cell.className = "bk-stat-cell";
        grid.append(cell);
        return new Histogram(cell, { title: spec.title, exportName: exportBaseName(data.job, null, `statistics-${spec.key}`), tooltip });
      });
    }
    update();
  };
  function update() {
    const specs = reportStatistics(chosen());
    specs.forEach((spec, i) => charts[i].update({ ...spec, ariaLabel: `${spec.title} histogram` }));
  }
  part.addEventListener("toggle", draw);
  draw();
}
