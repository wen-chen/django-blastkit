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

/** Pure. FASTQ: the first non-empty line starts with "@" and the third with "+". */
export function isFastq(text) {
  const lines = text.replace(/^\s+/, "").split(/\r?\n/, 3);
  return lines.length === 3 && lines[0].startsWith("@") && lines[2].startsWith("+");
}

/**
 * Pure. FASTQ (4-line records) to FASTA keeping only the ID and the sequence, or null
 * when the text is not well-formed FASTQ.
 */
export function fastqToFasta(text) {
  const lines = text.split(/\r?\n/).filter((l) => l.trim() !== "");
  if (!lines.length || lines.length % 4) return null;
  const out = [];
  for (let i = 0; i < lines.length; i += 4) {
    const [head, seq, plus, quality] = lines.slice(i, i + 4);
    if (!head.startsWith("@") || !plus.startsWith("+")) return null;
    const sequence = seq.trim();
    if (quality.trim().length !== sequence.length) return null;
    const id = head.slice(1).trim().split(/\s+/)[0] || `read_${i / 4 + 1}`;
    out.push(`>${id}`, sequence);
  }
  return out.join("\n") + "\n";
}

/** Pure. The first bytes of a gzip file. */
export function isGzip(bytes) {
  return bytes.length >= 2 && bytes[0] === 0x1f && bytes[1] === 0x8b;
}

/** Pure. Human-readable size: 1.2 MB, 340 KB. */
export function formatBytes(n) {
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)} MB`;
  if (n >= 1e3) return `${Math.round(n / 1e3)} KB`;
  return `${n} bytes`;
}

/**
 * Pure. What to put in the sequence box for a file's *bytes* (Uint8Array) of *size*
 * bytes: {text, message} or {error}.
 */
export function readSequenceFile(name, size, bytes, maxBytes) {
  if (size > maxBytes) {
    return { error: `${name} is too large (${formatBytes(size)}); the limit is ${formatBytes(maxBytes)}.` };
  }
  if (isGzip(bytes)) return { error: `${name} is compressed. Decompress it first.` };
  const text = new TextDecoder().decode(bytes);
  if (text.includes("\u0000")) return { error: `${name} does not look like a text file.` };
  if (isFastq(text)) {
    const fasta = fastqToFasta(text);
    if (fasta !== null) return { text: fasta, message: `Loaded ${name}. Converted from FASTQ.` };
  }
  return { text, message: `Loaded ${name}.` };
}

function setupFiles(box, sequence, maxBytes, refresh) {
  const status = box.querySelector("[data-bk-file-status]");
  const button = box.querySelector("[data-bk-load-file]");
  const input = box.querySelector("[data-bk-file-input]");
  const load = async (file) => {
    if (!file) return;
    // Read at most one byte over the limit: enough to refuse a large file.
    const bytes = new Uint8Array(await file.slice(0, maxBytes + 1).arrayBuffer());
    const result = readSequenceFile(file.name, file.size, bytes, maxBytes);
    status.classList.toggle("text-danger", Boolean(result.error));
    status.textContent = result.error || result.message;
    if (result.error) return;
    sequence.value = result.text;
    refresh();
  };
  if (button && input) {
    button.hidden = false;
    button.addEventListener("click", () => input.click());
    input.addEventListener("change", () => {
      load(input.files[0]);
      input.value = "";
    });
  }
  const hasFiles = (event) => event.dataTransfer && [...event.dataTransfer.types].includes("Files");
  sequence.addEventListener("dragover", (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    sequence.classList.add("bk-drop-target");
  });
  sequence.addEventListener("dragleave", () => sequence.classList.remove("bk-drop-target"));
  sequence.addEventListener("drop", (event) => {
    sequence.classList.remove("bk-drop-target");
    if (!hasFiles(event)) return; // dropped text: the browser inserts it
    event.preventDefault();
    load(event.dataTransfer.files[0]);
  });
  return () => {
    status.textContent = "";
    status.classList.remove("text-danger");
  };
}

/** Pure. The type of the sequences in *text* and a line describing them. */
export function summarizeSequences(text) {
  const seqs = parseQueries(text);
  const types = new Set(seqs.map(detectType).filter(Boolean));
  const type = types.size === 1 ? [...types][0] : null;
  if (!seqs.length) return { type, message: "" };
  if (types.size > 1) return { type, message: "Mixed nucleotide and protein sequences." };
  const total = seqs.reduce((n, s) => n + s.length, 0);
  const plural = seqs.length > 1 ? "s" : "";
  return { type, message: `${seqs.length} ${type} sequence${plural}, ${total} letters.` };
}

function setupSearch(root) {
  const dataNode = document.getElementById("bk-page-data");
  if (!dataNode) return;
  const data = JSON.parse(dataNode.textContent);
  const form = root.querySelector("form");
  const field = (name) => form.elements.namedItem(name);
  const sequence = field("sequence");
  const subject = field("subject");
  const database = field("database");
  const program = field("program");
  const task = field("task");
  const preset = field("preset");
  const wordSize = field("word_size");
  const matrix = field("matrix");
  const lowComplexity = field("low_complexity");
  // Templates from before 0.3 have no boxes: the whole form is the query box.
  const queryBox = sequence.closest("[data-bk-sequence-box]") || root;
  const subjectBox = (subject && subject.closest("[data-bk-subject-box]")) || null;
  const detected = queryBox.querySelector("[data-bk-detected]");
  const dbDescription = root.querySelector("[data-bk-db-description]");
  const wrap = (name) => root.querySelector(`[data-bk-field="${name}"]`);

  let queryType = null;
  let subjectType = null;
  let lastProgram = program.value;

  const isSubject = () => Boolean(subjectBox) && database.value === data.subject_choice;
  // The type of what the queries are searched against: a database, or the target sequences.
  const targetType = () => {
    if (isSubject()) return subjectType;
    const db = data.databases[database.value];
    return db ? db.type : null;
  };

  const compatible = (name) => {
    const p = data.programs[name];
    const target = targetType();
    return (!target || p.db_type === target) && (!queryType || p.query_type === queryType);
  };

  function updateDetected() {
    const summary = summarizeSequences(sequence.value);
    queryType = summary.type;
    detected.textContent = summary.message;
    if (subjectBox) {
      const targets = summarizeSequences(subject.value);
      subjectType = targets.type;
      subjectBox.querySelector("[data-bk-detected]").textContent = targets.message;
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
      if (first && (queryType || targetType())) program.value = first.value;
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
    dbDescription.textContent = isSubject()
      ? "Align the queries with the target sequences below."
      : db ? db.description : "";
    root.querySelector("[data-bk-example]").disabled = !(db && db.example);
    if (subjectBox) subjectBox.hidden = !isSubject();
    updateExtraDatabases();
  }

  // "Also search": other databases of the same type as the chosen one (spec v0.3 7).
  const extras = root.querySelector("[data-bk-extra-databases]");
  function updateExtraDatabases() {
    if (!extras) return;
    const db = data.databases[database.value];
    let offered = 0;
    for (const item of extras.querySelectorAll("[data-bk-extra-database]")) {
      const key = item.dataset.bkExtraDatabase;
      const other = data.databases[key];
      const usable = Boolean(db && other && key !== database.value && other.type === db.type);
      const box = item.querySelector("input");
      item.hidden = !usable;
      box.disabled = !usable;
      if (!usable) box.checked = false;
      if (usable) offered += 1;
    }
    extras.hidden = offered === 0;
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
  const clearStatus = setupFiles(queryBox, sequence, data.max_file_bytes || 2_100_000, refresh);
  if (subjectBox) {
    // The box shows only for "Sequences I enter", so its hint is not needed.
    subjectBox.querySelector("[data-bk-subject-help]").hidden = true;
    const clearSubject = setupFiles(subjectBox, subject, data.max_subject_file_bytes || 2_100_000, refresh);
    subject.addEventListener("input", refresh);
    subjectBox.querySelector("[data-bk-clear]").addEventListener("click", () => {
      clearSubject();
      subject.value = "";
      refresh();
      subject.focus();
    });
  }
  root.querySelector("[data-bk-example]").addEventListener("click", () => {
    const db = data.databases[database.value];
    if (db && db.example) {
      clearStatus();
      sequence.value = db.example;
      refresh();
    }
  });
  queryBox.querySelector("[data-bk-clear]").addEventListener("click", () => {
    clearStatus();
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

/**
 * The default page shell (blastkit/base.html, marked data-bk-theme="auto") follows the
 * system's light or dark mode through Bootstrap's data-bs-theme. Host templates decide
 * for themselves.
 */
function followSystemTheme() {
  const html = document.documentElement;
  if (html.dataset.bkTheme !== "auto" || !window.matchMedia) return;
  const dark = window.matchMedia("(prefers-color-scheme: dark)");
  const apply = () => html.setAttribute("data-bs-theme", dark.matches ? "dark" : "light");
  apply();
  dark.addEventListener("change", apply);
}

function init() {
  followSystemTheme();
  document.querySelectorAll(".bk-search").forEach(setupSearch);
  document.querySelectorAll("[data-bk-job]").forEach(setupJob);
  document.querySelectorAll("[data-bk-result]").forEach(setupResult);
}

if (typeof document !== "undefined") {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
}
