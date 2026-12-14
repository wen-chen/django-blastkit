// Result page set-up: remembered sections, copy link, report data (spec v0.2 sections 2-5).

import { QueryAlignments } from "./alignment.js";
import { setupChord } from "./chord.js";
import { loadReport } from "./data.js";
import { Selection } from "./selection.js";
import { setupDisplay, setupSelectionPanel, setupSidebar } from "./sidebar.js";
import { setupStatistics } from "./stats.js";
import { jsonStore, SECTIONS_KEY, sectionOpen, withSection } from "./storage.js";
import { setupDownloads } from "./downloads.js";
import { LengthDistribution } from "./lengths.js";
import { Overview } from "./overview.js";
import { Tooltip } from "./svg.js";
import { HitTable } from "./table.js";

const HIT_ANCHOR = /^query-(\d+)-hit-(\d+)(?:-[a-z]+)?$/;

/** Collapsible parts remember their state per type, on every result page. */
function setupSections(root, store) {
  const state = store.get(SECTIONS_KEY, {});
  for (const details of root.querySelectorAll("details[data-bk-section]")) {
    const open = sectionOpen(state, details.dataset.bkSection);
    if (open !== undefined) details.open = open;
    const summary = details.querySelector(":scope > summary");
    // Only user actions are remembered, not sections opened to show a link target.
    summary.addEventListener("click", () => {
      const next = !details.open;
      store.set(SECTIONS_KEY, withSection(store.get(SECTIONS_KEY, {}), details.dataset.bkSection, next));
    });
  }
}

/**
 * Printing: open the collapsed parts that have something to show (a table, alignments,
 * a drawn graphic), and close them again afterwards (spec v0.2 section 12.5).
 */
function setupPrint(root) {
  let opened = [];
  window.addEventListener("beforeprint", () => {
    opened = [...root.querySelectorAll("details.bk-part:not([open]):not([hidden])")].filter((part) =>
      part.querySelector("svg, table, .bk-hit")
    );
    for (const part of opened) part.open = true;
  });
  window.addEventListener("afterprint", () => {
    for (const part of opened) part.open = false;
    opened = [];
  });
}

/** Open the collapsed sections around the element the URL fragment points to. */
function revealTarget(root) {
  const id = decodeURIComponent(window.location.hash.slice(1));
  if (!id) return;
  const target = document.getElementById(id);
  if (!target || !root.contains(target)) return;
  let closed = false;
  for (let node = target.parentElement; node && node !== root; node = node.parentElement) {
    if (node.tagName === "DETAILS" && !node.open) {
      node.open = true;
      closed = true;
    }
  }
  if (closed) target.scrollIntoView();
}

function setupCopyLink(root) {
  const button = root.querySelector("[data-bk-copy-link]");
  if (!button) return;
  const url = button.dataset.bkUrl;
  const field = root.querySelector("[data-bk-copy-field]");
  const message = root.querySelector("[data-bk-copy-message]");
  const label = button.textContent;
  button.hidden = false;
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(url);
      button.textContent = "Copied";
      if (message) message.textContent = "Link copied to the clipboard.";
      setTimeout(() => {
        button.textContent = label;
      }, 2000);
    } catch {
      // No clipboard access (plain HTTP, permissions): let the user copy it.
      if (field) {
        field.hidden = false;
        field.value = url;
        field.focus();
        field.select();
      }
    }
  });
}

function pageData() {
  const node = document.getElementById("bk-result-data");
  if (!node) return null;
  try {
    return JSON.parse(node.textContent);
  } catch {
    return null;
  }
}

/**
 * Load report.json; on failure keep the server-rendered page and offer a retry.
 * Resolves to the report, or null when the interactive features are unavailable.
 */
function loadData(root, data) {
  const banner = root.querySelector("[data-bk-load-error]");
  const attempt = async () => {
    if (banner) banner.hidden = true;
    try {
      const report = await loadReport(data.report);
      root.dataset.bkReady = "true";
      return report;
    } catch (error) {
      console.warn("blastkit: interactive features could not be loaded:", error);
      if (banner) banner.hidden = false;
      return null;
    }
  };
  return new Promise((resolve) => {
    const retry = banner && banner.querySelector("button");
    if (retry) {
      retry.addEventListener("click", async () => {
        const report = await attempt();
        if (report) resolve(report);
      });
    }
    attempt().then((report) => {
      if (report) resolve(report);
    });
  });
}

/** Features added in later steps register here: fn(context). */
const features = [];

export function addFeature(fn) {
  features.push(fn);
}

/** Open the parts around *target* and scroll to it. */
function show(root, target) {
  for (let node = target.parentElement; node && node !== root; node = node.parentElement) {
    if (node.tagName === "DETAILS" && !node.open) node.open = true;
  }
  target.scrollIntoView();
}

/** Hit tables and alignment cards of every query, sharing one selection. */
function setupHits(context) {
  const { root, data, report } = context;
  const selection = new Selection(jsonStore("sessionStorage"), data.job);
  context.selection = selection;
  context.alignments = [];
  const reveal = async (qIndex, num, hash) => {
    const alignments = context.alignments[qIndex];
    let target = null;
    try {
      target = alignments ? await alignments.ensure(num) : null;
    } catch {
      // alignments not available: fall back to the server-rendered card, if any
    }
    target = target || document.getElementById(hash.slice(1));
    if (!target) return;
    history.pushState(null, "", hash);
    show(root, document.getElementById(hash.slice(1)) || target);
  };
  context.reveal = reveal;
  const tooltip = new Tooltip();
  context.tooltip = tooltip;
  root.querySelectorAll("[data-bk-query-section]").forEach((section) => {
    const qIndex = Number(section.dataset.bkQuerySection);
    const query = report.queries[qIndex];
    if (!query || !query.hits.length) return;
    const options = { section, query, qIndex, data, report, selection, tooltip, onReveal: reveal };
    new Overview(options); // these two before the table, which announces the hits to show
    new LengthDistribution(options);
    new HitTable(options);
    context.alignments[qIndex] = new QueryAlignments(options);
  });
  setupStatistics(root, { data, report, tooltip });
  setupChord(root, { data, report, tooltip });
  setupSelectionPanel(root, selection);
  setupDownloads(root, { data, report, selection, current: context.sidebar && context.sidebar.current() });
  setupDisplay(root, jsonStore("localStorage"));

  // Links to cards that are not rendered yet: #query-2-hit-40 (and -b for an HSP).
  const followHash = () => {
    const id = decodeURIComponent(window.location.hash.slice(1));
    const match = HIT_ANCHOR.exec(id);
    if (match && !document.getElementById(id)) reveal(Number(match[1]) - 1, Number(match[2]), `#${id}`);
  };
  window.addEventListener("hashchange", followHash);
  followHash();
}

export function initResult(root) {
  setupSections(root, jsonStore("localStorage"));
  revealTarget(root);
  window.addEventListener("hashchange", () => revealTarget(root));
  setupCopyLink(root);
  setupPrint(root);
  const sidebar = setupSidebar(root);
  const data = pageData();
  if (!data) return Promise.resolve(null);
  return loadData(root, data).then((report) => {
    const context = { root, data, report, sidebar };
    setupHits(context);
    for (const feature of features) feature(context);
    return report;
  });
}
