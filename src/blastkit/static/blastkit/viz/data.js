// Reading report.json (spec v0.2 section 4.2). Pure functions except loadReport().

export const FORMAT = 4;

/** Positions in an HSP array of report.json. */
export const HSP = Object.freeze({
  bitScore: 0,
  evalue: 1,
  identity: 2,
  positive: 3,
  gaps: 4,
  alignLen: 5,
  queryFrom: 6,
  queryTo: 7,
  hitFrom: 8,
  hitTo: 9,
  queryFrame: 10,
  hitFrame: 11,
  score: 12,
});
const HSP_LENGTH = 13;

export class ReportError extends Error {}

function fail(message) {
  throw new ReportError(message);
}

/** Check the parts of report.json the page relies on. Throws ReportError. */
export function validateReport(data) {
  if (!data || typeof data !== "object") fail("report is not an object");
  if (data.format !== FORMAT) fail(`unsupported report format ${data.format}`);
  if (!Array.isArray(data.queries)) fail("queries missing");
  data.queries.forEach((query, qi) => {
    if (query.index !== qi) fail(`query ${qi}: wrong index`);
    if (typeof query.id !== "string" || !Number.isInteger(query.length)) {
      fail(`query ${qi}: id or length missing`);
    }
    if (!Array.isArray(query.hits)) fail(`query ${qi}: hits missing`);
    for (const hit of query.hits) {
      if (!Number.isInteger(hit.num) || typeof hit.id !== "string") {
        fail(`query ${qi}: hit without num or id`);
      }
      if (!Array.isArray(hit.hsps) || !hit.hsps.length) fail(`hit ${hit.id}: no HSPs`);
      for (const hsp of hit.hsps) {
        if (!Array.isArray(hsp) || hsp.length !== HSP_LENGTH) fail(`hit ${hit.id}: bad HSP`);
      }
    }
  });
  return data;
}

/** An HSP array as an object with named fields. */
export function hspObject(hsp) {
  const out = {};
  for (const [name, i] of Object.entries(HSP)) out[name] = hsp[i];
  return out;
}

function range(from, to) {
  return from <= to ? [from, to] : [to, from];
}

/** Query positions covered by an HSP, as [start, end] (start <= end). */
export function queryRange(hsp) {
  return range(hsp[HSP.queryFrom], hsp[HSP.queryTo]);
}

/** Hit (subject) positions covered by an HSP, as [start, end] (start <= end). */
export function hitRange(hsp) {
  return range(hsp[HSP.hitFrom], hsp[HSP.hitTo]);
}

/** True when the HSP runs on the reverse strand of the hit (or query). */
export function isReverse(hsp) {
  return (
    hsp[HSP.hitFrom] > hsp[HSP.hitTo] ||
    hsp[HSP.queryFrom] > hsp[HSP.queryTo] ||
    hsp[HSP.hitFrame] < 0 ||
    hsp[HSP.queryFrame] < 0
  );
}

/** The HSP with the highest bit score (the first one on ties). */
export function bestHsp(hit) {
  let best = hit.hsps[0];
  for (const hsp of hit.hsps) if (hsp[HSP.bitScore] > best[HSP.bitScore]) best = hsp;
  return best;
}

/** Union of intervals [[start, end], ...] in sequence positions; adjacent ones merge. */
export function coveredLength(intervals) {
  const sorted = [...intervals].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  let covered = 0;
  let current = null;
  for (const [start, end] of sorted) {
    if (current && start <= current[1] + 1) {
      current[1] = Math.max(current[1], end);
    } else {
      if (current) covered += current[1] - current[0] + 1;
      current = [start, end];
    }
  }
  if (current) covered += current[1] - current[0] + 1;
  return covered;
}

/**
 * The numbers shown for a hit, defined as on the server (blastkit.results.Hit):
 * best bit score, lowest e-value, identity of the best HSP, union query cover.
 */
export function hitSummary(hit, queryLength) {
  const best = bestHsp(hit);
  const cover = queryLength ? (100 * coveredLength(hit.hsps.map(queryRange))) / queryLength : 0;
  return {
    bitScore: best[HSP.bitScore],
    evalue: Math.min(...hit.hsps.map((h) => h[HSP.evalue])),
    identity: best[HSP.alignLen] ? (100 * best[HSP.identity]) / best[HSP.alignLen] : 0,
    queryCover: Math.min(100, cover),
    length: hit.length,
  };
}

/**
 * Pure. Database titles by key for a search in several databases (page data
 * `databases`), or null for one database: then no database is shown per hit.
 */
export function databaseTitles(data) {
  const list = (data && data.databases) || [];
  return list.length > 1 ? new Map(list.map((db) => [db.key, db.title])) : null;
}

/** Pure. The extra columns of a hit_annotator (report.json `columns`); may be empty. */
export function extraColumns(data) {
  return (data && Array.isArray(data.columns) && data.columns) || [];
}

/** Pure. A number as the server shows it: whole numbers as is, else 6 significant digits. */
export function formatNumber(value) {
  if (Number.isInteger(value) && Math.abs(value) < 1e15) return String(value);
  const exponent = Math.floor(Math.log10(Math.abs(value)));
  if (exponent < -4 || exponent >= 6) {
    return value
      .toExponential(5)
      .replace(/\.?0+e/, "e")
      .replace(/e([+-])(\d)$/, "e$10$2");
  }
  return String(Number(value.toPrecision(6)));
}

/** Pure. Text and link of a hit's value in an extra column: {text, url}. */
export function extraCell(column, hit) {
  const value = hit.extra ? hit.extra[column.key] : undefined;
  if (value === undefined || value === null) return { text: "", url: null };
  if (column.type === "link") return { text: String(value.text || value.url), url: value.url };
  if (column.type === "number") return { text: formatNumber(value), url: null };
  return { text: String(value), url: null };
}

/** Add `summary` to every hit and `hitCount` to every query; returns the report. */
export function indexReport(data) {
  for (const query of data.queries) {
    query.hitCount = query.hits.length;
    for (const hit of query.hits) hit.summary = hitSummary(hit, query.length);
  }
  return data;
}

/** Fetch, check and index report.json. Rejects with ReportError or a network error. */
export async function loadReport(url, fetchImpl = globalThis.fetch) {
  const response = await fetchImpl(url, { headers: { Accept: "application/json" } });
  if (!response.ok) {
    let message = `HTTP ${response.status}`;
    try {
      message = (await response.json()).error || message;
    } catch {
      // not JSON: keep the status
    }
    throw new ReportError(message);
  }
  return indexReport(validateReport(await response.json()));
}
