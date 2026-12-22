# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/). While the version is 0.x, a minor
release may contain incompatible changes; they are listed under "Upgrade notes".

## [Unreleased]

## [0.3.1] - 2026-12-21

### Added

- `django-blastkit checkdb FILE`: check a FASTA file or a BLAST database without a Django
  project (the same as `manage.py blastkit_checkdb`).

### Fixed

- Search in several databases whose `hit_annotator`s use the same column key with
  different types: a link given for a column another database declared as text was shown
  as `{'text': ..., 'url': ...}` on the page and in the full table. It now shows the
  link's text (the first database's column type still wins).
- `django-blastkit makedb` pointed to `manage.py blastkit_checkdb` for details about
  invalid characters, which needs a Django project; it now points to
  `django-blastkit checkdb`.
- Length distribution: the "Query: N bp" label at the query length overlapped the
  tallest bars; the bars now leave room for it.

## [0.3.0] - 2026-12-14

### Added

- Search history: a "History" page lists the last `HISTORY_SIZE` (20) searches made in
  the browser, with links to open or edit them, "Remove" and "Clear history". The job
  IDs are kept in a signed cookie (`blastkit_history`, only sent to blastkit's URLs); no
  login or sessions app is needed. `"HISTORY_SIZE": 0` turns it off.
- HSPs as GFF3 and BED, for genome browsers: "HSPs (GFF3)" and "HSPs (BED)" in the
  sidebar (selected hits, this query, all queries) and `hsps` in the API job status.
  Coordinates are on the hit sequences; offered for blastn, tblastn and tblastx.
- Extra hit columns and links from the host site: a database's `hit_annotator` function
  receives all hits of a search at once and returns columns (text, numbers or links)
  and links for each HSP, for example to JBrowse 2, UCSC or IGV. They are shown in the
  hit table (numbers sortable, text searchable), in the alignment cards and in the full
  table download. Unsafe URLs are dropped; errors and slow functions
  (`ANNOTATOR_TIMEOUT`, 10 seconds) only leave the columns out. At most
  `MAX_EXTRA_COLUMNS` (5). `blastkit_cleanup --refresh-views` prepares existing results
  again.
- Search several databases of the same type at once ("Also search other databases" on the
  search page, `"databases"` in the API; at most `MAX_DATABASES_PER_SEARCH`, 5). BLAST
  runs once per database; for each query the best hits of all databases are shown, with
  a "Database" column. E-values are computed for each database separately. The hit
  tables are combined (with a database column); BLAST XML, text and JSON are offered per
  database. New fields `Job.database_keys` and `Job.database_fingerprints`.
- Align queries with sequences of your own instead of a database: choose "Sequences I
  enter (no database)" and paste the targets (BLAST's `-subject`). Up to `MAX_SUBJECTS`
  (100) sequences and `MAX_SUBJECT_LENGTH` (1,000,000) letters. Results, downloads, full
  sequences and "Edit search" work as for databases; the API takes `"subject"`.
- A JSON API under `api/`: list the databases, submit a search (checked like the search
  form, and subject to the same rate limits) and follow its status, which lists the URLs
  of the results. No token is needed; `"API_ENABLED": False` turns it off. See the new
  page "JSON API".
- `django-blastkit serve FOLDER` runs a BLAST web server for the BLAST databases in a
  folder, with no Django project: databases are found automatically, `--build` builds
  databases for FASTA files, and searches run in a background thread. It listens on
  127.0.0.1 unless `--host` is given. See the new page "A BLAST server with one command".
- Rate limits: one client (IP address) may submit at most 10 searches a minute and 500 a
  day, and have at most 3 searches waiting or running (`RATE_LIMIT`). Refused searches
  get a message on the search page (HTTP 429). Behind a reverse proxy, set
  `CLIENT_IP_HEADER`. Addresses are not stored: jobs keep a keyed hash in the new field
  `Job.client`.
- `django-blastkit makedb` and `manage.py blastkit_makedb` build a BLAST database from a
  FASTA file (also `.gz`): the sequence type is detected, and `-parse_seqids` is used when
  the IDs allow it (otherwise the reason is shown). They print the settings entry for the
  new database. `django-blastkit` is a new command installed with the package; it needs
  no Django project (`django-blastkit version` shows the versions found).
- A "Chord diagram" section on the result page (closed by default): the queries and the
  first `CHORD_TOP_HITS` hits of each around a circle, with a band for every HSP,
  coloured by query and shaded by e-value. Hovering over a sequence shows its bands; a
  "Data" table lists the hits. Drawn for up to 10 queries with hits and 60 sequences.
  Its colours are the new `--bk-chord-*` CSS variables.

### Fixed

- The BLAST XML, pairwise text and BLAST JSON downloads no longer show where the
  database is on the server: BLAST+ now runs in the database's folder and gets only its
  name. Results of earlier versions keep the full path in these downloads.
- Databases in folders whose path contains spaces (for example "My Data") can be
  searched, built and used for full sequence downloads. BLAST+ cannot use database
  names with spaces: `makedb` replaces them with `_`, and such a name in `DATABASES` is
  reported by `manage.py check` (`blastkit.E002`).
- A `hit_url` module that raises an error while it is imported no longer breaks the
  result page; like a missing module, it only leaves the links out.
- Two downloads of the same format requested at the same time no longer interfere with
  each other.

### Upgrade notes

- Run `python manage.py migrate` (new fields `Job.client`, `Job.subject_count`,
  `Job.subject_length`, `Job.database_keys`, `Job.database_fingerprints`).
- `report.json` is now format 4 (`databases` and `columns`, and `db`, `extra` and `links`
  on hits); the files of existing results are rebuilt when they are next viewed.
- Sites that override `blastkit/search.html` or `blastkit/result.html` can add the
  "History" link (`{% if show_history %}`, see the default templates).
- Sites that override `blastkit/includes/hit_table.html` or
  `blastkit/includes/alignment.html` show the `hit_annotator` columns only once the page
  script has loaded; see the default templates (`report_columns`, `hit.extra_cells`,
  `hsp.links`) to add them to the server-rendered part. Their cells, and those of the
  Database column, have the `bk-extra` and `bk-db` classes, which keep them on one line.
- Rate limits are on by default. Behind a reverse proxy, all users share the proxy's
  address until you set `CLIENT_IP_HEADER` (see the deployment guide); to keep the old
  behaviour, set `"RATE_LIMIT": None`.
- Sites that override `blastkit/search.html` can add the "Also search other databases"
  part (`extra_databases`, inside `<details data-bk-extra-databases>`); without it only
  one database can be chosen. They should also add the target sequences box (the
  `subject` field inside `<div data-bk-sequence-box data-bk-subject-box>`, see the
  default template) and the `data-bk-sequence-box` attribute on the query box. Without
  them the page still works, but the new choice has no box to paste into.
- Sites that override `blastkit/result.html` should add the new
  `<details class="bk-part" data-bk-section="chord" hidden>` part (with a
  `<div data-bk-chord>` inside) after the statistics part to show the chord diagram.

## [0.2.0] - 2026-12-14

### Added

- When a search finishes, its result is also prepared for the interactive result page:
  compact data under `<job dir>/view/`, served by two new endpoints,
  `job/<id>/report.json` and `job/<id>/alignments/<query>.json` (gzip-compressed for
  browsers that accept it). Results of earlier versions are prepared when first viewed.
- New settings `RESULT_TABLE_ROWS`, `RESULT_ALIGNMENTS`, `OVERVIEW_HITS`,
  `CHORD_TOP_HITS`, `MAX_RESULT_BYTES`, `SEQUENCE_SCAN_MAX_BASES`,
  `MAX_DOWNLOAD_SEQUENCES`, `SEQUENCE_TIMEOUT` and `SEQUENCE_VIEW_MAX_LENGTH`, and the
  system check `blastkit.E008`.

- New result page layout: a sidebar with the queries (the one in view is highlighted;
  a filter box appears for more than 8 queries) and the downloads, which stays in view on
  wide screens and folds away on narrow ones. Each query's hit table and alignments are
  collapsible, and the page remembers which parts the user closed. A "Copy link" button
  and the submission time were added to the summary.
- Interactive hit tables: sort by any column (best first, reversed, then BLAST's
  order), filter by e-value, identity, query cover and text, and select hits with
  checkboxes. Long tables render only the rows near the viewport.
- Alignments are loaded when they come into view and shown in batches of 25 hits, wrapped
  to the available width, with identical, similar and different residues coloured
  ("Color alignments" switch in the sidebar) and HSPs labelled a, b, c... Coordinates
  and labels are left out when copying an alignment.
- Selected hits are shared by the tables, the alignments and the sidebar, and kept when
  the page is reloaded.
- A graphic summary for each query: one row per hit, its HSPs placed on the query and
  coloured by e-value, in the order and with the filters of the hit table (the first 100
  hits, or all of them on request). Hovering shows the details; clicking opens the
  alignment.
- An HSP diagram on each hit's alignment card joins every HSP's query range to its hit
  range; minus-strand alignments cross over. Hovering shows the details; clicking jumps to
  the HSP.
- A length distribution for each query (closed by default): hit lengths stacked by
  e-value class, with the query length marked; it follows the hit table's filters.
- A "Statistics" section for the whole report (closed by default): histograms of the
  e-values, identities, HSPs per hit and query coverage per HSP and per hit, for all
  queries or one of them, each with a data table.
- Sequence downloads as FASTA: the full hit sequences (from the BLAST database with
  `blastdbcmd`), the aligned regions and the alignments, for one hit (buttons on each
  alignment card, and a "Sequence" window), the selected hits, the query in view or all
  queries (sidebar). Databases built without `-parse_seqids` are supported up to
  `SEQUENCE_SCAN_MAX_BASES`; a new database option `"sequences": False` turns full
  sequences off. `blastkit_checkdb` reports which way a database supports them.
- "Full table (TSV)" download: 26 columns with a header row, including titles, lengths,
  frames, strands, query cover and positives.
- E-value colour classes with light and dark theme colours (`--bk-*` CSS variables), and
  SVG/PNG export buttons on every graphic.

- Search page: sequences can be loaded from a file, by dropping it onto the sequence box
  or with "Load from file" (read in the browser; files larger than twice
  `MAX_TOTAL_LENGTH` plus 100 kB, compressed and binary files are refused). FASTQ is
  converted to FASTA.
- "Edit search" on the results and job pages opens the search form filled in with the
  job's sequences, database, program and options (`?job=<id>`).
- The search button stays at the bottom of the window while the form is longer than the
  window.
- A new guide, "Reading the results page" (`docs/results.md`), explains the graphics,
  hit selection and downloads with screenshots; the README and the tutorial show the
  results page.

### Changed

- The result page renders at most `RESULT_TABLE_ROWS` (50) hit table rows and the
  alignments of `RESULT_ALIGNMENTS` (10) hits per query, with links to the full
  downloads. A search with 500 hits per query now gives a page of about 0.5 MB instead
  of 5 MB.
- Results larger than `MAX_RESULT_BYTES` are offered as downloads only.
- A search is marked as done only after its result page data is prepared; if that fails
  the search fails with "The results could not be processed."
- Dark mode: all pages, graphics and alignments follow Bootstrap's
  `data-bs-theme="dark"`, and the default page shell (`blastkit/base.html`) follows the
  system's light or dark setting. The colours are CSS variables, listed in the
  customization guide.
- Printing a result page leaves out the sidebar, buttons and filters, opens the
  collapsed parts that have content, prints every row of long hit tables and keeps the
  e-value and alignment colours.

### Upgrade notes

- Hit IDs in the NCBI style with an empty last field, such as `ref|XM_087251236.1|`, are
  now shown as the accession (`XM_087251236.1`), and `{id}` in `hit_url` gives the same.
  IDs ending in a name (`sp|P04637|P53_HUMAN`) are unchanged. Use `{accession}` for the
  accession without version, as before.

- The result page scripts are ES modules that import each other. If browsers cache your
  static files, use hashed file names with `support_js_module_import_aggregation`; see
  "Browser caching" in the deployment guide.

- Sites that override `blastkit/result.html`, `includes/query_nav.html`,
  `includes/hit_table.html`, `includes/alignment.html`, `blastkit/search.html`,
  `blastkit/job.html` or `blastkit/base.html` should compare them with the new
  templates. The result page now uses `includes/sidebar.html` and
  `includes/query_section.html`; the download menu moved into the sidebar. Keep the
  `data-bk-*` attributes in overridden templates: the scripts rely on them.

## [0.1.0] - 2026-12-13

First release.

### Added

- BLAST searches with blastn (megablast, dc-megablast, blastn, blastn-short), blastp
  (blastp, blastp-short, blastp-fast), blastx, tblastn and tblastx against databases
  declared in `BLASTKIT["DATABASES"]`.
- FASTA or raw sequence input with cleaning, nucleotide/protein detection, limits and
  per-sequence error messages; duplicate query IDs are renamed.
- Parameters: e-value, maximum hits, word size, scoring matrix, sensitivity presets
  (Normal, Near match, Distant, Custom), low-complexity filter. Every value is checked
  against a whitelist.
- Site-wide search defaults: `DEFAULT_PRESET` and per-task `DEFAULT_WORD_SIZE`.
- Jobs stored in the database with stable result URLs; `inline` and `worker` backends;
  `blastkit_worker` command with graceful shutdown and recovery of interrupted jobs.
- Result page with hit table and alignments; hit links through `hit_url` (format string
  or function); downloads in TSV, XML, text and JSON.
- Templates that plug into the host site's base template and block; bundled Bootstrap 5
  CSS for the default template; vanilla JavaScript.
- `blastkit_cleanup` and `blastkit_checkdb` commands; Django admin for jobs.
- System checks for BLAST+, database files and settings.

[Unreleased]: https://github.com/wen-chen/django-blastkit/compare/v0.3.1...HEAD
[0.3.1]: https://github.com/wen-chen/django-blastkit/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/wen-chen/django-blastkit/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/wen-chen/django-blastkit/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/wen-chen/django-blastkit/releases/tag/v0.1.0
