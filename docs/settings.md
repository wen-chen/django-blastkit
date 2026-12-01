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

## Query limits

| Key | Default | Description |
|---|---|---|
| `MAX_QUERIES` | `10` | Maximum number of sequences per search. |
| `MIN_QUERY_LENGTH` | `10` | Minimum length of each sequence. |
| `MAX_QUERY_LENGTH` | `100_000` | Maximum length of each sequence. |
| `MAX_TOTAL_LENGTH` | `1_000_000` | Maximum total length of all sequences. |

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
| `example` | no | Example query for the "Use example" button: a FASTA file path or the sequence text. |
| `default` | no | `True` to pre-select this database (at most one per type). |

Users only ever choose a database `key`; paths never come from user input.

## System checks

| ID | Meaning |
|---|---|
| `blastkit.E001` | `DATABASES` is empty. |
| `blastkit.E002` | A database entry is invalid (duplicate or invalid key, missing keys, wrong type, several defaults of one type). |
| `blastkit.E003` | Database files not found. |
| `blastkit.E004` | BLAST+ programs not found, or `blastn -version` fails. |
| `blastkit.E005` | `JOB_DIR` is inside a publicly served directory. |
| `blastkit.E006` | `JOB_BACKEND` is not `"worker"` or `"inline"`. |
| `blastkit.E007` | `DEFAULT_PRESET` or `DEFAULT_WORD_SIZE` is invalid. |
| `blastkit.W001` | BLAST+ is older than 2.12.0. |
| `blastkit.W002` | Inline backend with `TIMEOUT` above 25 seconds. |
| `blastkit.W003` | A `hit_url` function cannot be imported. |
| `blastkit.W004` | Unknown keys in `BLASTKIT` (probably a typo). |
