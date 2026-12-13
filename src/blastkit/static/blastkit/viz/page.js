// Result page set-up: remembered sections, copy link, report data (spec v0.2 sections 2-5).

import { loadReport } from "./data.js";
import { setupSidebar } from "./sidebar.js";
import { jsonStore, SECTIONS_KEY, sectionOpen, withSection } from "./storage.js";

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

/** Features added in later steps register here: fn({root, data, report, sidebar}). */
const features = [];

export function addFeature(fn) {
  features.push(fn);
}

export function initResult(root) {
  setupSections(root, jsonStore("localStorage"));
  revealTarget(root);
  window.addEventListener("hashchange", () => revealTarget(root));
  setupCopyLink(root);
  const sidebar = setupSidebar(root);
  const data = pageData();
  if (!data) return Promise.resolve(null);
  return loadData(root, data).then((report) => {
    for (const feature of features) feature({ root, data, report, sidebar });
    return report;
  });
}
