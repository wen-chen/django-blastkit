// Result page sidebar: query navigation, query filter, narrow-screen collapse (spec v0.2 6).

/** Pure. Indexes of the *items* ({text}) matching *filter* (case-insensitive, all words). */
export function filterQueries(items, filter) {
  const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
  const matches = [];
  items.forEach((item, i) => {
    const text = item.text.toLowerCase();
    if (words.every((w) => text.includes(w))) matches.push(i);
  });
  return matches;
}

/**
 * Pure. The current query: the last section whose top is above *line* (pixels from the
 * viewport top), or the first section when none is. *tops* are viewport-relative.
 */
export function currentIndex(tops, line) {
  let current = 0;
  tops.forEach((top, i) => {
    if (top <= line) current = i;
  });
  return current;
}

const WIDE = "(min-width: 992px)";

function setupCollapse(box) {
  if (!box || typeof window.matchMedia !== "function") return;
  const media = window.matchMedia(WIDE);
  const apply = () => {
    box.open = media.matches; // wide: always open (summary hidden by CSS); narrow: closed
  };
  apply();
  media.addEventListener("change", apply);
}

function setupFilter(root, items) {
  const input = root.querySelector("[data-bk-query-filter]");
  if (!input) return;
  const none = root.querySelector("[data-bk-query-none]");
  const data = items.map((li) => ({ text: li.dataset.bkText || li.textContent }));
  input.hidden = false;
  input.addEventListener("input", () => {
    const shown = new Set(filterQueries(data, input.value));
    items.forEach((li, i) => {
      li.hidden = !shown.has(i);
    });
    if (none) none.hidden = shown.size > 0;
  });
}

function setupHighlight(root, links, sections) {
  if (!sections.length) return;
  let frame = 0;
  let current = -1;
  const update = () => {
    frame = 0;
    const line = window.innerHeight * 0.25;
    const index = currentIndex(
      sections.map((s) => s.getBoundingClientRect().top),
      line
    );
    if (index === current) return;
    current = index;
    links.forEach((link, i) => {
      if (i === index) link.setAttribute("aria-current", "true");
      else link.removeAttribute("aria-current");
    });
    root.dispatchEvent(new CustomEvent("bk:query", { detail: { index } }));
  };
  const schedule = () => {
    if (!frame) frame = requestAnimationFrame(update);
  };
  window.addEventListener("scroll", schedule, { passive: true });
  window.addEventListener("resize", schedule, { passive: true });
  update();
}

/** Set up the sidebar of the result page *root*. Returns {current()} for other modules. */
export function setupSidebar(root) {
  const sidebar = root.querySelector("[data-bk-sidebar]");
  if (!sidebar) return null;
  setupCollapse(sidebar);
  const items = [...sidebar.querySelectorAll("[data-bk-query]")];
  const links = items.map((li) => li.querySelector("a"));
  const sections = [...root.querySelectorAll("[data-bk-query-section]")];
  setupFilter(sidebar, items);
  setupHighlight(root, links, sections);
  return {
    current() {
      const i = links.findIndex((a) => a.getAttribute("aria-current") === "true");
      return i < 0 ? 0 : i;
    },
  };
}

/** Pure. "3 hits selected" */
export function selectionText(count) {
  if (!count) return "No hits selected";
  return `${count} hit${count === 1 ? "" : "s"} selected`;
}

/** The "Selected" part of the sidebar. */
export function setupSelectionPanel(root, selection) {
  const panel = root.querySelector("[data-bk-selection]");
  if (!panel) return;
  const count = panel.querySelector("[data-bk-selection-count]");
  const clear = panel.querySelector("[data-bk-selection-clear]");
  const help = panel.querySelector("[data-bk-selection-help]");
  const update = () => {
    count.textContent = selectionText(selection.size);
    clear.disabled = selection.size === 0;
    help.hidden = selection.size > 0;
  };
  clear.addEventListener("click", () => selection.clear());
  selection.subscribe(update);
  panel.hidden = false;
  update();
}

export const COLOR_KEY = "blastkit:color-alignments";

/** The "Color alignments" switch; the choice is remembered. */
export function setupDisplay(root, store) {
  const panel = root.querySelector("[data-bk-display]");
  if (!panel) return;
  const toggle = panel.querySelector("[data-bk-color-toggle]");
  const apply = () => root.classList.toggle("bk-plain", !toggle.checked);
  toggle.checked = store.get(COLOR_KEY, true) !== false;
  toggle.addEventListener("change", () => {
    store.set(COLOR_KEY, toggle.checked);
    apply();
  });
  panel.hidden = false;
  apply();
}
