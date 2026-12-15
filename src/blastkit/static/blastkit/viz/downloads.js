// Sequence and alignment downloads (spec v0.2 sections 6.2 and 9): the sidebar's
// "Selected" and "This query" rows, the buttons on each alignment card and the
// "Sequence" dialog. The pure functions at the top are tested in Node.js.

/** Pure. "0.1,0.5,1.3" from [query, num] pairs. */
export function hitsParam(items) {
  return items.map(([query, num]) => `${query}.${num}`).join(",");
}

/** Pure. A download URL for one query. */
export function queryUrl(base, index) {
  return `${base}?scope=query&query=${index}`;
}

/** Pure. A download URL for a short list of hits. */
export function hitsUrl(base, items) {
  return `${base}?hits=${hitsParam(items)}`;
}

/** Pure. The URL of one hit's full sequence. */
export function singleUrl(template, query, num, download = false) {
  const url = template.replace("{query}", query).replace("{hit}", num);
  return download ? `${url}?download=1` : url;
}

/**
 * Pure. Whether full sequences can be downloaded, and whether one fits the dialog. For a
 * search in several databases, `sequences.modes` has the mode of each database (*db*).
 */
export function sequenceState(sequences, length, maxView, db = "") {
  if (!sequences) return { available: false, viewable: false };
  const modes = sequences.modes || {};
  const mode = db in modes ? modes[db] : sequences.mode;
  const available = mode !== "none";
  return { available, viewable: available && length <= maxView };
}

/** Pure. Why the "Full sequences" button of the selection is disabled ("" when enabled). */
export function selectionProblem(count, max, unavailable) {
  if (unavailable) return unavailable;
  if (count > max) return `Select at most ${max} hits to download their sequences.`;
  return "";
}

// -- DOM ---------------------------------------------------------------------------

/** The sidebar: downloads of the selected hits and of the query in view. */
export function setupDownloads(root, { data, report, selection, current = 0 }) {
  const sequences = data.sequences;
  if (!sequences) return;
  const urls = {
    full: sequences.full,
    aligned: sequences.aligned,
    alignments: sequences.alignments,
    gff3: sequences.gff3,
    bed: sequences.bed,
  };
  const max = (data.limits && data.limits.max_download_sequences) || 5000;

  const panel = root.querySelector("[data-bk-selection]");
  const form = panel && panel.querySelector("[data-bk-download-form]");
  if (panel && form) {
    const buttons = [...panel.querySelectorAll("[data-bk-download]")];
    for (const button of buttons) {
      button.addEventListener("click", () => {
        if (!selection.size) return;
        form.action = urls[button.dataset.bkDownload];
        form.elements.hits.value = hitsParam(selection.items());
        form.submit();
      });
    }
    const update = () => {
      for (const button of buttons) {
        const problem =
          button.dataset.bkDownload === "full"
            ? selectionProblem(selection.size, max, button.dataset.bkUnavailable || "")
            : "";
        button.disabled = selection.size === 0 || Boolean(problem);
        button.title = selection.size ? problem : "";
      }
    };
    selection.subscribe(update);
    update();
  }

  const box = root.querySelector("[data-bk-query-downloads]");
  if (box) {
    const name = box.querySelector("[data-bk-query-name]");
    const links = [...box.querySelectorAll("[data-bk-scope-link]")];
    const show = (index) => {
      const query = report.queries[index];
      if (!query || !query.hits.length) {
        box.hidden = true;
        return;
      }
      box.hidden = false;
      name.textContent = query.id;
      for (const link of links) link.href = queryUrl(urls[link.dataset.bkScopeLink], index);
    };
    root.addEventListener("bk:query", (event) => show(event.detail.index));
    show(current >= 0 ? current : 0);
  }
}

/** The FASTA / Alignment links and the Sequence button of one alignment card. */
export function cardActions({ data, qIndex, hit }) {
  const sequences = data.sequences;
  const wrap = document.createElement("span");
  wrap.className = "d-inline-flex flex-wrap gap-3 bk-card-actions";
  if (!sequences) return wrap;
  const maxView = (data.limits && data.limits.sequence_view_max_length) || 10000;
  const state = sequenceState(sequences, hit.length, maxView, hit.db);
  if (state.viewable) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn-link btn-sm p-0 align-baseline";
    button.textContent = "Sequence";
    button.addEventListener("click", () => sequenceDialog().open(data, qIndex, hit));
    wrap.append(button);
  }
  if (state.available) {
    wrap.append(link(singleUrl(sequences.single, qIndex, hit.num, true), "FASTA"));
  }
  wrap.append(link(hitsUrl(sequences.alignments, [[qIndex, hit.num]]), "Alignment"));
  return wrap;
}

function link(href, text) {
  const a = document.createElement("a");
  a.href = href;
  a.textContent = text;
  return a;
}

let dialog = null;

/** The page's one "Sequence" dialog. */
export function sequenceDialog() {
  if (!dialog) dialog = new SequenceDialog();
  return dialog;
}

class SequenceDialog {
  constructor() {
    const node = document.createElement("dialog");
    node.className = "bk-dialog bg-body text-body border rounded shadow p-0";
    node.setAttribute("aria-labelledby", "bk-sequence-title");
    node.innerHTML = `
      <div class="d-flex align-items-center gap-2 border-bottom px-3 py-2">
        <h2 class="h6 mb-0 me-auto text-break" id="bk-sequence-title"></h2>
        <button type="button" class="btn btn-sm btn-outline-secondary" data-copy>Copy</button>
        <a class="btn btn-sm btn-outline-secondary" data-download>Download</a>
        <button type="button" class="btn-close" aria-label="Close" data-close></button>
      </div>
      <div class="px-3 py-2">
        <p class="small text-body-secondary mb-0" data-status role="status"></p>
        <pre class="bk-sequence mb-0" data-text hidden></pre>
      </div>`;
    this.node = node;
    this.title = node.querySelector("#bk-sequence-title");
    this.status = node.querySelector("[data-status]");
    this.text = node.querySelector("[data-text]");
    this.copy = node.querySelector("[data-copy]");
    this.download = node.querySelector("[data-download]");
    node.querySelector("[data-close]").addEventListener("click", () => node.close());
    node.addEventListener("click", (event) => {
      if (event.target === node) node.close(); // a click on the backdrop
    });
    this.copy.addEventListener("click", () => this.copyText());
    (document.querySelector(".bk") || document.body).append(node);
  }

  open(data, qIndex, hit) {
    const url = singleUrl(data.sequences.single, qIndex, hit.num);
    this.title.textContent = `${hit.num}. ${hit.id}`;
    this.download.href = singleUrl(data.sequences.single, qIndex, hit.num, true);
    this.text.hidden = true;
    this.text.textContent = "";
    this.copy.disabled = true;
    this.status.textContent = "Loading the sequence…";
    this.status.hidden = false;
    const request = (this.request = fetch(url, { credentials: "same-origin" })
      .then((response) => response.text().then((text) => ({ ok: response.ok, text })))
      .then(({ ok, text }) => {
        if (request !== this.request) return;
        if (!ok) {
          this.status.textContent = text || "The sequence could not be loaded.";
          return;
        }
        this.status.hidden = true;
        this.text.textContent = text;
        this.text.hidden = false;
        this.copy.disabled = false;
      })
      .catch(() => {
        if (request === this.request) this.status.textContent = "The sequence could not be loaded.";
      }));
    if (!this.node.open) this.node.showModal();
  }

  copyText() {
    const text = this.text.textContent;
    const done = () => {
      this.copy.textContent = "Copied";
      setTimeout(() => (this.copy.textContent = "Copy"), 1500);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, () => this.selectText());
    } else {
      this.selectText();
    }
  }

  selectText() {
    const range = document.createRange();
    range.selectNodeContents(this.text);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
  }
}
