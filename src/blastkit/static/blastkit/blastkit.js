// django-blastkit entry module: search form, job polling, result page loader.
// No dependencies; the result page modules live in viz/ (spec v0.2 section 14).

const NUCLEOTIDE_CORE = new Set("ACGTUN");

/** Same rule as blastkit.sequences.detect_type. */
export function detectType(sequence) {
  const letters = sequence.toUpperCase().replace(/[^A-Z]/g, "");
  if (!letters) return null;
  let core = 0;
  for (const c of letters) if (NUCLEOTIDE_CORE.has(c)) core += 1;
  return core / letters.length > 0.9 ? "nucleotide" : "protein";
}

/** Split FASTA or raw text into sequences (only what the page needs to know). */
export function parseQueries(text) {
  const lines = text.split(/\r?\n/);
  if (!lines.some((l) => l.trim().startsWith(">"))) {
    const raw = text.replace(/[\s\d]/g, "");
    return raw ? [raw] : [];
  }
  const seqs = [];
  let current = null;
  for (const line of lines) {
    const t = line.trim();
    if (t.startsWith(">")) {
      if (current !== null) seqs.push(current);
      current = "";
    } else if (current !== null) {
      current += t.replace(/\s/g, "");
    }
  }
  if (current !== null) seqs.push(current);
  return seqs;
}

function setupSearch(root) {
  const dataNode = document.getElementById("bk-page-data");
  if (!dataNode) return;
  const data = JSON.parse(dataNode.textContent);
  const form = root.querySelector("form");
  const field = (name) => form.elements.namedItem(name);
  const sequence = field("sequence");
  const database = field("database");
  const program = field("program");
  const task = field("task");
  const preset = field("preset");
  const wordSize = field("word_size");
  const matrix = field("matrix");
  const lowComplexity = field("low_complexity");
  const detected = root.querySelector("[data-bk-detected]");
  const dbDescription = root.querySelector("[data-bk-db-description]");
  const wrap = (name) => root.querySelector(`[data-bk-field="${name}"]`);

  let queryType = null;
  let lastProgram = program.value;

  const compatible = (name) => {
    const p = data.programs[name];
    const db = data.databases[database.value];
    return (!db || p.db_type === db.type) && (!queryType || p.query_type === queryType);
  };

  function updateDetected() {
    const seqs = parseQueries(sequence.value);
    const types = new Set(seqs.map(detectType).filter(Boolean));
    queryType = types.size === 1 ? [...types][0] : null;
    if (!seqs.length) {
      detected.textContent = "";
    } else if (types.size > 1) {
      detected.textContent = "Mixed nucleotide and protein sequences.";
    } else {
      const total = seqs.reduce((n, s) => n + s.length, 0);
      detected.textContent = `${seqs.length} ${queryType} sequence${seqs.length > 1 ? "s" : ""}, ${total} letters.`;
    }
  }

  function updatePrograms() {
    for (const option of program.options) {
      if (!option.value) continue;
      option.disabled = !compatible(option.value);
    }
    if (program.value && !compatible(program.value)) program.value = "";
    if (!program.value) {
      const first = [...program.options].find((o) => o.value && !o.disabled);
      if (first && (queryType || data.databases[database.value])) program.value = first.value;
    }
  }

  function currentProgram() {
    return data.programs[program.value] || null;
  }

  function updateOptions() {
    const p = currentProgram();
    // Tasks: only those of the selected program.
    const taskNames = p ? p.tasks.map((t) => t.name).filter(Boolean) : [];
    for (const option of task.options) {
      option.hidden = option.disabled = option.value !== "" && !taskNames.includes(option.value);
    }
    if (task.value && !taskNames.includes(task.value)) task.value = "";
    wrap("task").hidden = taskNames.length === 0;
    const t = p ? p.tasks.find((x) => x.name === (task.value || taskNames[0] || null)) || p.tasks[0] : null;

    // Word size
    const hasWord = Boolean(t && t.word_size_default);
    wrap("word_size").hidden = !hasWord;
    const fixedWord =
      p && data.presets[preset.value].fixes_word_size && program.value === "blastn" &&
      !(t && t.word_size_values.length);
    wordSize.disabled = !hasWord || fixedWord;
    if (hasWord) {
      wordSize.placeholder = fixedWord ? "set by sensitivity" : `default ${t.word_size_default} (${t.word_size_hint})`;
    }

    // Matrix
    const hasMatrix = Boolean(p && p.has_matrix);
    wrap("matrix").hidden = !hasMatrix;
    matrix.disabled = !hasMatrix || data.presets[preset.value].fixes_matrix;

    // Low-complexity filter follows BLAST+'s default when the program changes.
    if (p && program.value !== lastProgram) lowComplexity.checked = p.low_complexity_default;
    lastProgram = program.value;
  }

  function updateDatabase() {
    const db = data.databases[database.value];
    dbDescription.textContent = db ? db.description : "";
    root.querySelector("[data-bk-example]").disabled = !(db && db.example);
  }

  function refresh() {
    updateDetected();
    updatePrograms();
    updateOptions();
    updateDatabase();
  }

  sequence.addEventListener("input", refresh);
  database.addEventListener("change", refresh);
  program.addEventListener("change", updateOptions);
  task.addEventListener("change", updateOptions);
  preset.addEventListener("change", updateOptions);
  root.querySelector("[data-bk-example]").addEventListener("click", () => {
    const db = data.databases[database.value];
    if (db && db.example) {
      sequence.value = db.example;
      refresh();
    }
  });
  root.querySelector("[data-bk-clear]").addEventListener("click", () => {
    sequence.value = "";
    refresh();
    sequence.focus();
  });
  refresh();
}

function setupJob(root) {
  const status = root.dataset.status;
  if (status !== "queued" && status !== "running") return;
  const url = root.dataset.statusUrl;
  const elapsed = root.querySelector("[data-bk-elapsed]");
  let delay = 2000;
  const poll = async () => {
    try {
      const response = await fetch(url, { headers: { Accept: "application/json" }, cache: "no-store" });
      if (response.ok) {
        const data = await response.json();
        if (data.status !== status) {
          window.location.reload();
          return;
        }
        if (elapsed && data.elapsed != null) elapsed.textContent = `(${Math.round(data.elapsed)} s)`;
      }
    } catch (error) {
      delay = Math.min(delay * 2, 30000); // network trouble: back off
    }
    window.setTimeout(poll, delay);
  };
  window.setTimeout(poll, delay);
}

function setupResult(root) {
  // The result page modules are only loaded on result pages.
  import("./viz/page.js")
    .then((page) => page.initResult(root))
    .catch((error) => console.warn("blastkit: result page scripts failed:", error));
}

function init() {
  document.querySelectorAll(".bk-search").forEach(setupSearch);
  document.querySelectorAll("[data-bk-job]").forEach(setupJob);
  document.querySelectorAll("[data-bk-result]").forEach(setupResult);
}

if (typeof document !== "undefined") {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
}
