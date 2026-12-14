# JSON API

Programs can submit searches and fetch the results over HTTP. The API lives under the
same URL prefix as the search page; with `path("blast/", include("blastkit.urls"))` it is
at `/blast/api/`.

| Method | URL | What it does |
|---|---|---|
| `GET` | `api/` | API version, URLs, the allowed option values and query limits |
| `GET` | `api/databases/` | The databases: `key`, `title`, `type`, `description`, `programs`, `sequences` (whether full hit sequences can be downloaded) |
| `POST` | `api/jobs/` | Submit a search (below) |
| `GET` | `api/jobs/<id>/` | A search's status, and the URLs of its results when it is done |

The API needs no login or token. Submissions count against the same
[rate limits](settings.md#rate-limits) as the search page, and are checked exactly like
the search form. Set `"API_ENABLED": False` to turn the API off (its URLs then return 404).

## Submitting a search

Send a JSON object with `Content-Type: application/json`:

```json
{
  "sequence": ">q1\nATGGCTAGCTAGGATCCGATCGATCGTAGCTAGCTAGCTGATCG",
  "database": "transcripts",
  "program": "blastn",
  "task": "megablast",
  "evalue": 0.001,
  "max_target_seqs": 50,
  "preset": "normal",
  "word_size": null,
  "matrix": null,
  "low_complexity": null
}
```

Only `sequence` (FASTA or a raw sequence, several queries allowed) and `database` (a
`key` from `api/databases/`) are required. To search several databases of the same
type, send their keys as `"databases": ["a", "b"]` in place of `database` (at most
`MAX_DATABASES_PER_SEARCH`). To align with sequences of your own instead of a database,
send them as `"subject"` (FASTA text) in place of `database`; the status then has
`"database": null` and their number in `subject_count`. Leave out a value, or send `null`, for the
default: the program is chosen from the sequence and database types like on the search
page, and `low_complexity: null` keeps the program's BLAST+ default. `evalue` and
`max_target_seqs` must be one of the values in `api/` (`options`).

The answer is the search's status (below) with HTTP status **202**, or **200** when the
site runs searches inline and the search has already finished. The `Location` header is
the status URL.

Errors are JSON objects with `error` (a message) and `code`:

| Status | `code` | Meaning |
|---|---|---|
| 400 | `invalid` | A value was refused. `fields` maps each field (or `__all__`) to its messages, the same ones the search page shows. |
| 400 | `bad_request` | The body is not a JSON object, the content type is wrong, a field is unknown or has the wrong type. |
| 413 | `too_large` | The body is larger than twice `MAX_TOTAL_LENGTH` plus 100 kB. |
| 429 | `rate_limited` | Too many searches; wait the number of seconds in the `Retry-After` header. |
| 404 | `not_found` | No such search (or it has expired), or the API is turned off. |

## Following a search

```json
{
  "id": "6f1c0e4e-0b7a-4d7e-9f1b-3c2a1d0e9b8a",
  "status": "done",
  "program": "blastn",
  "task": "megablast",
  "database": "transcripts",
  "databases": ["transcripts"],
  "subject_count": 0,
  "query_count": 1,
  "created": "2026-12-14T08:00:00.120000+00:00",
  "started": "2026-12-14T08:00:01.400000+00:00",
  "finished": "2026-12-14T08:00:03.900000+00:00",
  "expires": "2027-01-13T08:00:00.120000+00:00",
  "error": null,
  "queue_position": null,
  "urls": {
    "self": "https://example.org/blast/api/jobs/6f1c.../",
    "page": "https://example.org/blast/job/6f1c.../",
    "report": "https://example.org/blast/job/6f1c.../report.json",
    "downloads": {
      "json": ".../download/json/",
      "tsv": ".../download/tsv/",
      "xml": ".../download/xml/",
      "txt": ".../download/txt/",
      "tsv-full": ".../download/tsv-full/"
    },
    "sequences": {
      "full": ".../sequences/full/",
      "aligned": ".../sequences/aligned/",
      "alignments": ".../alignment-fasta/"
    },
    "hsps": {
      "gff3": ".../hsps/gff3/",
      "bed": ".../hsps/bed/"
    }
  }
}
```

`status` is `queued`, `running`, `done` or `failed`. While a search waits,
`queue_position` is its place in the queue (1: next). A failed search has a message in
`error`. `report`, `downloads`, `sequences` and `hsps` appear when the search is `done`:

- `downloads` are BLAST's own formats: BLAST JSON, tabular (`-outfmt 6`), BLAST XML,
  pairwise text and a tabular file with more columns and a header line. For a search in
  several databases, `tsv` and `tsv-full` combine them (with the database key in a last
  column), and `json`, `xml` and `txt` are objects with one URL per database key.
- `report` is the summary the result page uses: queries, hits and HSPs.
- `sequences` give FASTA files of the hits' full sequences, of the aligned regions, and
  of the alignments. Add `?scope=all` for all queries, `?scope=query&query=0` for one
  query (0-based), or `?hits=0.1,0.5` for hits by query index and hit number. Full
  sequences need a database that allows them (see `api/databases/`).
- `hsps` give the HSPs as GFF3 or BED, in the coordinates of the hit sequences, with the
  same parameters as `sequences`. They are only offered when the targets are nucleotide
  sequences (blastn, tblastn, tblastx).

Poll the status URL every few seconds (2 or more); results are kept for
`RESULT_RETENTION_DAYS` days.

## Examples

### curl

```bash
BLAST=https://example.org/blast

curl -s "$BLAST/api/databases/"

curl -s -X POST "$BLAST/api/jobs/" \
     -H "Content-Type: application/json" \
     -d '{"sequence": ">q1\nATGGCTAGCTAGGATCCGATCGATCGTAGCTAGCTAGCTGATCG", "database": "transcripts"}'
# {"id": "6f1c...", "status": "queued", ..., "urls": {"self": "https://example.org/blast/api/jobs/6f1c.../", ...}}

curl -s "$BLAST/api/jobs/6f1c0e4e-0b7a-4d7e-9f1b-3c2a1d0e9b8a/"
curl -s -o hits.tsv "$BLAST/job/6f1c0e4e-0b7a-4d7e-9f1b-3c2a1d0e9b8a/download/tsv/"
```

### Python

Only the standard library is needed:

```python
import json
import time
import urllib.request

BLAST = "https://example.org/blast"


def call(url, data=None):
    body = None if data is None else json.dumps(data).encode()
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request) as response:
        return json.load(response)


job = call(f"{BLAST}/api/jobs/", {"sequence": open("query.fa").read(), "database": "transcripts"})
while job["status"] in ("queued", "running"):
    time.sleep(3)
    job = call(job["urls"]["self"])

if job["status"] == "failed":
    raise SystemExit(job["error"])

with urllib.request.urlopen(job["urls"]["downloads"]["tsv"]) as response:
    for line in response.read().decode().splitlines():
        query, hit, identity, *rest = line.split("\t")
        print(query, hit, identity)
```

`urllib` raises `urllib.error.HTTPError` for the error statuses; its `.read()` holds the
JSON error object, and `.headers["Retry-After"]` the wait after a 429.

## Calling the API from other websites

Browsers only let pages on your own site call the API. To allow pages on other sites
(CORS), add the headers with your own middleware or a package such as
`django-cors-headers`, limited to the `api/` URLs.
