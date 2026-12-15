# Settings reference

All settings live in one dictionary, `BLASTKIT`, in your Django settings. Every key is
optional except `DATABASES`.

```python
BLASTKIT = {
    "BLAST_BIN_DIR": "/opt/ncbi-blast-2.17.0+/bin",
    "DATABASES": [
        {
            "key": "transcripts",
            "title": "My transcripts",
            "path": BASE_DIR / "blastdb/transcripts",
            "type": "nucleotide",
        },
    ],
}
```

Run `python manage.py check` after changing these settings: blastkit checks that BLAST+
can be found, that every database exists, and that the configuration is valid.

## General

| Key | Default | Description |
|---|---|---|
| `BLAST_BIN_DIR` | `""` | Directory with the BLAST+ programs (`blastn`, `blast_formatter`, ...). Empty: look them up on `PATH`. |
| `DATABASES` | `[]` | The searchable databases; see below. |
| `JOB_BACKEND` | `"worker"` | `"worker"`: searches are queued and run by `manage.py blastkit_worker`. `"inline"`: searches run inside the web request (development, small databases). |
| `JOB_DIR` | `BASE_DIR / "blastkit_jobs"` | Where job files are kept. Must not be inside `STATIC_ROOT`, `MEDIA_ROOT` or `STATICFILES_DIRS`. |
| `TIMEOUT` | `600` | Maximum run time of one search, in seconds. With the inline backend keep it below your web server's timeout. |
| `THREADS` | `1` | `-num_threads` passed to BLAST+. |
| `RESULT_RETENTION_DAYS` | `30` | Results older than this are no longer shown, and are deleted by `blastkit_cleanup`. |
| `WORKER_POLL_INTERVAL` | `2` | Seconds the worker waits between queue checks when idle. |
| `API_ENABLED` | `True` | Offer the [JSON API](api.md) under `api/`. `False`: its URLs return 404. |
| `HISTORY_SIZE` | `20` | Searches listed on the "History" page of each browser (kept in a signed cookie, `blastkit_history`). `0` turns the history off. |

## Result page

| Key | Default | Description |
|---|---|---|
| `RESULT_TABLE_ROWS` | `50` | Hit table rows rendered by the server for each query. Larger results show a note and a link to the full hit table. |
| `RESULT_ALIGNMENTS` | `10` | Hits per query whose alignments are rendered by the server. |
| `OVERVIEW_HITS` | `100` | Hits drawn in a graphic summary before "Show all". |
| `CHORD_TOP_HITS` | `5` | Hits per query shown in the chord diagram (the first ones in BLAST's order). The diagram is drawn for up to 10 queries with hits and 60 sequences in all. |
| `MAX_RESULT_BYTES` | `100_000_000` | BLAST JSON results larger than this (in bytes) are not displayed; the page offers the downloads only. |
| `SEQUENCE_SCAN_MAX_BASES` | `50_000_000` | Hit sequence downloads from databases without `-parse_seqids` read the whole database; they are only offered for databases up to this many letters. |
| `MAX_DOWNLOAD_SEQUENCES` | `5000` | Most sequences in one download. |
| `SEQUENCE_TIMEOUT` | `30` | Maximum run time of `blastdbcmd`, in seconds. |
| `SEQUENCE_VIEW_MAX_LENGTH` | `10_000` | Longer hit sequences are offered as a download instead of being shown on the page. |
| `MAX_EXTRA_COLUMNS` | `5` | Most columns a database's `hit_annotator` may add; further columns are left out. |
| `ANNOTATOR_TIMEOUT` | `10` | Seconds a `hit_annotator` may take; after that the result is shown without its columns. |

All of these must be positive whole numbers (`blastkit.E008`).

## Query limits

| Key | Default | Description |
|---|---|---|
| `MAX_QUERIES` | `10` | Maximum number of sequences per search. |
| `MIN_QUERY_LENGTH` | `10` | Minimum length of each sequence. |
| `MAX_QUERY_LENGTH` | `100_000` | Maximum length of each sequence. |
| `MAX_TOTAL_LENGTH` | `1_000_000` | Maximum total length of all sequences. The search page also refuses to load files larger than twice this many bytes plus 100 kB. |
| `MAX_DATABASES_PER_SEARCH` | `5` | Maximum number of databases searched at once ("Also search other databases" on the search page, `databases` in the API). |
| `MAX_SUBJECTS` | `100` | Maximum number of target sequences when users align with their own sequences ("Sequences I enter (no database)"). |
| `MAX_SUBJECT_LENGTH` | `1_000_000` | Maximum total length of the target sequences. |

## Rate limits

Limits on how many searches one client (IP address) may submit. They apply to the search
page and the [JSON API](api.md), and protect a public server from being flooded; a refused search shows a message
and keeps the form filled in (HTTP status 429).

```python
BLASTKIT = {
    "RATE_LIMIT": {
        "SUBMISSIONS_PER_MINUTE": 10,
        "SUBMISSIONS_PER_DAY": 500,
        "QUEUED_PER_CLIENT": 3,
    },
}
```

| Key | Default | Description |
|---|---|---|
| `SUBMISSIONS_PER_MINUTE` | `10` | Searches one client may submit within a minute. |
| `SUBMISSIONS_PER_DAY` | `500` | Searches one client may submit within 24 hours. |
| `QUEUED_PER_CLIENT` | `3` | Searches of one client that may wait or run at the same time. |

A key you leave out keeps its default; `None` turns that limit off, and
`"RATE_LIMIT": None` turns all of them off. `django-blastkit serve` has no limits.

| Setting | Default | Description |
|---|---|---|
| `CLIENT_IP_HEADER` | `None` | The `request.META` key that holds the client's address when the site runs behind a reverse proxy, such as `"HTTP_X_REAL_IP"` or `"HTTP_X_FORWARDED_FOR"`. When the header lists several addresses, the last one is used: the one your proxy added (clients can put any addresses before it). Set it only if your proxy sets this header; otherwise clients could send it themselves to avoid the limits. With more than one proxy (for example a CDN in front of nginx), use a header that the outermost proxy sets to the client's address. `None`: use `REMOTE_ADDR`. |

blastkit does not store IP addresses: each job keeps a keyed hash of the address
(`Job.client`, made with your `SECRET_KEY`). An IPv6 address counts as its /64 network,
which usually belongs to one household or computer. The counts are taken from the jobs
table, so the limits hold for any number of web server processes and need no cache.

## Search options offered to users

| Key | Default |
|---|---|
| `EVALUE_CHOICES` | `[10, 1, 1e-3, 1e-5, 1e-10, 1e-20, 1e-50, 1e-100]` |
| `DEFAULT_EVALUE` | `1e-3` |
| `MAX_TARGET_SEQS_CHOICES` | `[10, 50, 100, 250, 500]` |
| `DEFAULT_MAX_TARGET_SEQS` | `50` |
| `DEFAULT_PRESET` | `"normal"` |
| `DEFAULT_WORD_SIZE` | `{}` |

`DEFAULT_PRESET` is the sensitivity selected on the search page: `"normal"`, `"near"`,
`"distant"` or `"custom"`.

`DEFAULT_WORD_SIZE` replaces BLAST+'s default word size for some tasks on your site. Keys
are task names (`megablast`, `dc-megablast`, `blastn`, `blastn-short`, `blastp`,
`blastp-short`, `blastp-fast`) or, for programs without tasks, program names (`blastx`,
`tblastn`):

```python
"DEFAULT_WORD_SIZE": {"megablast": 11},  # BLAST+ uses 28
```

The value is used when the user leaves the word size empty, and is recorded with the job.
Sensitivity presets that set a word size ("Near match", "Distant") still take precedence.
`manage.py check` reports unknown task names and values outside the allowed range
(`blastkit.E007`).

## Templates

| Key | Default | Description |
|---|---|---|
| `BASE_TEMPLATE` | `"blastkit/base.html"` | The template every blastkit page extends. Set it to your site's base template. |
| `CONTENT_BLOCK` | `"content"` | The block of `BASE_TEMPLATE` that receives the page content. |
| `LOAD_BOOTSTRAP` | `None` | Whether to load the bundled Bootstrap 5 CSS. `None`: only with the default base template (your site is assumed to load Bootstrap already). |

See [customization.md](customization.md).

## Databases

Each entry of `DATABASES` is a dictionary:

| Key | Required | Description |
|---|---|---|
| `key` | yes | Unique identifier: letters, digits, `-` and `_`. Appears in forms and job records. |
| `title` | yes | Name shown in the database menu. |
| `path` | yes | The `makeblastdb -out` path, without file extension (`str` or `Path`). |
| `type` | yes | `"nucleotide"` or `"protein"`. |
| `description` | no | Text shown under the database menu. |
| `hit_url` | no | Link for each hit: a format string or the dotted path of a function. See [customization.md](customization.md#linking-hits-to-your-pages). |
| `hit_annotator` | no | Extra columns and links for the hits: a function or its dotted path. See [customization.md](customization.md#adding-columns-and-links-to-hits). |
| `example` | no | Example query for the "Use example" button: a FASTA file path or the sequence text. |
| `default` | no | `True` to pre-select this database (at most one per type). |
| `sequences` | no | `"auto"` (the default) offers the full hit sequences for download when the database allows it; `False` never offers them, for example when the data may not be redistributed. Aligned regions and alignments are always offered. |

Users only ever choose a database `key`; paths never come from user input.

### Full sequence downloads

Users can download the complete sequences of hits (one at a time, selected, per query or
all) as FASTA. blastkit fetches them with `blastdbcmd`, in one of three ways depending on
how the database was built; `python manage.py blastkit_checkdb <database>` reports which:

| Mode | When | How |
|---|---|---|
| direct | Built with `makeblastdb -parse_seqids` | `blastdbcmd` fetches the hits by ID. Fast for any database size. |
| scan | Built without `-parse_seqids`, and at most `SEQUENCE_SCAN_MAX_BASES` letters | `blastdbcmd` reads the whole database and blastkit keeps the hits; the output is in database order. |
| none | Larger databases without `-parse_seqids`, or `"sequences": False` | No full sequences; the aligned regions can still be downloaded. Rebuild with `-parse_seqids` to offer them. |

The mode is cached (Django cache) per database and is detected again when the database
files change. A download of the full sequences after the database has changed is
refused with a message asking the user to run the search again.

## System checks

| ID | Meaning |
|---|---|
| `blastkit.E001` | `DATABASES` is empty. |
| `blastkit.E002` | A database entry is invalid (duplicate or invalid key, missing keys, wrong type, several defaults of one type, `sequences` other than `"auto"` or `False`, a database name with spaces). |
| `blastkit.E003` | Database files not found. |
| `blastkit.E004` | BLAST+ programs not found, or `blastn -version` fails. |
| `blastkit.E005` | `JOB_DIR` is inside a publicly served directory. |
| `blastkit.E006` | `JOB_BACKEND` is not `"worker"` or `"inline"`. |
| `blastkit.E007` | `DEFAULT_PRESET` or `DEFAULT_WORD_SIZE` is invalid. |
| `blastkit.E008` | A result page setting (`RESULT_TABLE_ROWS`, `MAX_RESULT_BYTES`, ...) is not a positive whole number, or `HISTORY_SIZE` is not a whole number of 0 or more. |
| `blastkit.E009` | `RATE_LIMIT` is not a dictionary or `None`, has unknown keys, or a value that is not a positive whole number or `None`. |
| `blastkit.E010` | `CLIENT_IP_HEADER` is not a `request.META` key such as `"HTTP_X_FORWARDED_FOR"`. |
| `blastkit.W001` | BLAST+ is older than 2.12.0. |
| `blastkit.W002` | Inline backend with `TIMEOUT` above 25 seconds. |
| `blastkit.W003` | A `hit_url` or `hit_annotator` function cannot be imported. |
| `blastkit.W004` | Unknown keys in `BLASTKIT` (probably a typo). |
