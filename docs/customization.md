# Customization

## Using your site's base template

blastkit pages extend `BLASTKIT["BASE_TEMPLATE"]` and put their content into the block
named by `BLASTKIT["CONTENT_BLOCK"]`:

```python
BLASTKIT = {
    # ...
    "BASE_TEMPLATE": "base.html",
    "CONTENT_BLOCK": "main_content",
}
```

The CSS and JavaScript blastkit needs are added inside that block, so your base template
needs no changes. The markup uses Bootstrap 5 class names. With your own base template,
blastkit assumes your site already loads Bootstrap 5; if it does not, set
`"LOAD_BOOTSTRAP": True` to load the copy bundled with blastkit.

blastkit's own styles are in `blastkit/blastkit.css`; all its class names start with
`bk-`.

## Linking hits to your pages

Set `hit_url` on a database to turn hit IDs into links.

### Format string

```python
"hit_url": "/transcript/{id}/",
```

Available fields (values are URL-encoded):

| Field | Meaning |
|---|---|
| `{id}` | The sequence ID (see below). |
| `{title}` | The full title (FASTA definition line as stored in the database). |
| `{title_words[N]}` | The N-th word of the title (0-based). |
| `{accession}` | The accession reported by BLAST+. |
| `{db_key}` | The database key. |

`{id}` is the original sequence ID however the database was built:

- built with `makeblastdb -parse_seqids`: the ID BLAST+ reports; NCBI-style IDs with an
  empty last field are shortened to the accession (`ref|XM_087251236.1|` becomes
  `XM_087251236.1`), while IDs that end in a name stay whole (`sp|P04637|P53_HUMAN`);
- built without it: BLAST+ reports internal IDs such as `gnl|BL_ORD_ID|157`, so blastkit
  uses the first word of the title instead.

If a format string fails for a hit (for example `{title_words[1]}` on a one-word title),
that hit is shown without a link and a warning is logged.

### Function

For anything more complex, give the dotted path of a function:

```python
"hit_url": "mysite.blast.hit_url",
```

```python
# mysite/blast.py
def hit_url(hit, database):
    words = hit.title.split()
    return f"/detail/{words[1]}/" if len(words) > 1 else None
```

The function receives a `blastkit.results.Hit` and the `blastkit.databases.Database`, and
returns a URL or `None`. Useful hit attributes: `id`, `title`, `title_words`,
`description`, `accession`, `length`, `evalue`, `bit_score`, `hsps`. Exceptions are
logged and the hit is shown without a link. Only relative URLs and `http(s)` URLs are
used.

## Adding columns and links to hits

A database can name a `hit_annotator`: a function that adds your own information to its
hits, such as a gene name, an expression value, a link to your page, or links to a genome
browser for each HSP.

![An alignment card with three columns from a hit_annotator (Gene, RefSeq, Aligned %) and an "NCBI viewer" link after the HSP](images/hit-extras.png)

```python
"hit_annotator": "mysite.blast.annotate",  # or the function itself
```

The function is called once per search and database, with all its hits, when the result
is prepared (in the worker). It can look everything up in one database query:

```python
# mysite/blast.py
from blastkit.annotate import Annotations

from .models import Transcript


def annotate(hits, database):
    ids = {hit.id for hit in hits}
    transcripts = Transcript.objects.filter(transcript_id__in=ids)
    return Annotations(
        columns=[
            {"key": "gene", "label": "Gene", "type": "text"},
            {"key": "tpm", "label": "Max TPM", "type": "number"},
            {"key": "page", "label": "Details", "type": "link"},
        ],
        hits={
            t.transcript_id: {
                "gene": t.gene_name,
                "tpm": t.max_tpm,
                "page": {"text": "Transcript page", "url": f"/transcript/{t.transcript_id}/"},
            }
            for t in transcripts
        },
    )
```

**What the function receives**: a list of `blastkit.annotate.HitInfo`, one per hit of
each query (the same sequence can be a hit of several queries), and the
`blastkit.databases.Database`.

| `HitInfo` | Meaning |
|---|---|
| `ref` | `"<query index>.<hit number>"`, unique within the search, e.g. `"0.3"` |
| `query_id` | ID of the query |
| `id`, `accession`, `title`, `length` | The hit sequence, as for `hit_url` |
| `hsps` | The HSPs, a tuple of `HspInfo` |

| `HspInfo` | Meaning |
|---|---|
| `hit_start`, `hit_end` | Region on the hit sequence, `hit_start <= hit_end` (1-based, inclusive) |
| `hit_from`, `hit_to` | The same as BLAST reports it: on the minus strand `hit_from > hit_to` |
| `strand` | `"+"` or `"-"` on the hit (nucleotide databases), `""` for protein databases |
| `query_from`, `query_to`, `evalue`, `bit_score` | As in the alignment |

**What it returns**: `blastkit.annotate.Annotations`, or a dict with the same keys:

- `columns`: the extra columns, at most `MAX_EXTRA_COLUMNS` (5). `key` may contain letters,
  digits, `_` and `-`; `type` is `"text"` (the default), `"number"` (sortable, shown
  with up to six significant digits) or `"link"` (a value `{"text": ..., "url": ...}`).
- `hits`: the values of each hit, by hit `id`, or by `ref` for values that depend on the
  query (such as how much of the hit sequence is aligned); `ref` comes first. Hits
  without values get empty cells.
- `hsp_links`: links shown next to each HSP's score, by hit `ref` (or `id`): one list
  per HSP, in the order of `hsps`, of at most 5 `{"text": ..., "url": ...}`.

The columns appear in the hit table (filtered by the text box like the description), in
the alignment cards and in the full table download (TSV, where links are written as
their URL). Text is always escaped; only relative and `http(s)` URLs are used, others
are dropped. If the function raises, or takes longer than `ANNOTATOR_TIMEOUT` (10)
seconds, the error is logged and the result is shown without extra columns. The function
runs in a thread of its own; database connections it opens are closed afterwards.

The values are stored with the result. Results of searches run before you change your
data keep the old values; `python manage.py blastkit_cleanup --refresh-views` prepares
all results again. Results are also prepared again, the next time they are viewed, when a
database gets a different `hit_annotator` (or `hit_url`).

### Genome browser links

For a database of genome sequences (chromosomes or scaffolds as the sequence IDs), link
each HSP to its region in a genome browser:

```python
from urllib.parse import urlencode

from blastkit.annotate import Annotations


def jbrowse(seqid, hsp):
    # JBrowse 2 web: your own installation, and the assembly name in its config
    query = {"assembly": "GRCz11", "loc": f"{seqid}:{hsp.hit_start}..{hsp.hit_end}"}
    return "https://jbrowse.example.org/?" + urlencode(query)


def ucsc(seqid, hsp):
    query = {"db": "danRer11", "position": f"{seqid}:{hsp.hit_start}-{hsp.hit_end}"}
    return "https://genome.ucsc.edu/cgi-bin/hgTracks?" + urlencode(query)


def igv(seqid, hsp):
    # igv.js web app; the IGV desktop application listens on http://localhost:60151/goto
    query = {"genome": "danRer11", "locus": f"{seqid}:{hsp.hit_start}-{hsp.hit_end}"}
    return "https://igv.org/app/?" + urlencode(query)


def genome_links(hits, database):
    return Annotations(
        hsp_links={
            hit.ref: [
                [
                    {"text": "JBrowse", "url": jbrowse(hit.id, hsp)},
                    {"text": "UCSC", "url": ucsc(hit.id, hsp)},
                    {"text": "IGV", "url": igv(hit.id, hsp)},
                ]
                for hsp in hit.hsps
            ]
            for hit in hits
        }
    )
```

The sequence IDs of the BLAST database must match the browser's names (for example
`chr1` for UCSC); map them in the function if they differ.

## Overriding templates

Copy any of these into a `templates/blastkit/` directory of your project and edit it:

| Template | Content |
|---|---|
| `blastkit/base.html` | The default page shell (only used when `BASE_TEMPLATE` is not changed). |
| `blastkit/search.html` | The search form. |
| `blastkit/job.html` | Queued, running and failed jobs. |
| `blastkit/result.html` | The results page: summary, sidebar and one section per query. |
| `blastkit/message.html` | Short messages, such as a download that is no longer possible. |
| `blastkit/includes/sidebar.html` | The result page sidebar: query links and downloads. |
| `blastkit/includes/query_nav.html` | Links to each query, in the sidebar. |
| `blastkit/includes/query_section.html` | One query: heading and its collapsible parts. |
| `blastkit/includes/hit_table.html` | The hit table of one query. |
| `blastkit/includes/alignment.html` | The alignments of one query. |
| `blastkit/includes/download_menu.html` | The download menu (shown when a result is too large to display). |
| `blastkit/includes/field.html` | One form field. |

The page templates contain only the page content: they do not use `{% extends %}`.

The result page scripts find their elements through `data-bk-*` attributes (for example
`data-bk-result`, `data-bk-sidebar`, `data-bk-section`, `data-bk-overview`,
`data-bk-lengths`, `data-bk-statistics`). Keep these attributes when you
override a template.

### Result page layout

On wide screens (992 px and more) the sidebar stays in view while the page scrolls. If
your site has a fixed navigation bar, set how far from the top the sidebar stops:

```css
.bk { --bk-sticky-top: 4.5rem; }
```

The collapsible parts of each query remember whether the user opened or closed them
(in the browser's local storage), on all result pages.

When the page is printed, the sidebar, buttons and filters are left out, and the
collapsed parts that have content are opened. Only alignments that have been loaded on
the page are printed.

Your project's template directory must come before app templates, which is the default
when it is listed in `TEMPLATES["DIRS"]`.

## Colours and dark mode

blastkit follows Bootstrap 5.3's colour modes: put `data-bs-theme="dark"` on `<html>`
(or on an element around the blastkit content) and the pages, graphics and alignments
switch to their dark colours. The default page shell (`blastkit/base.html`) follows the
system's light or dark setting by itself; with your own base template, your site
decides.

blastkit's own colours are CSS variables on `.bk`, which you can override in your
stylesheet (for the dark mode, under `[data-bs-theme="dark"] .bk`):

| Variable | Light | Dark | Used for |
|---|---|---|---|
| `--bk-evalue-1` | `#00296f` | `#aaf8ff` | E-value class 1 (≤ 1e-100, including 0): bars and HSPs in the graphics |
| `--bk-evalue-2` | `#00438f` | `#87d6ff` | E-value class 2 (≤ 1e-50) |
| `--bk-evalue-3` | `#005fb0` | `#64b6ec` | E-value class 3 (≤ 1e-10) |
| `--bk-evalue-4` | `#007bd0` | `#4198cd` | E-value class 4 (≤ 1e-3) |
| `--bk-evalue-5` | `#0099f1` | `#0d7caf` | E-value class 5 (> 1e-3) |
| `--bk-align-identical` | `#cee6f9` | `#1f4561` | Background of identical residues in alignments |
| `--bk-align-similar` | `#d6eed8` | `#314832` | Background of similar residues (positive scores, proteins) |
| `--bk-align-mismatch` | `#ffd5a8` | `#5f391d` | Background of different residues |
| `--bk-chord-1` | `#0072b2` | `#56b4e9` | Chord diagram: hits and bands of the first query |
| `--bk-chord-2` | `#c25400` | `#e69f00` | Chord diagram: query 2 |
| `--bk-chord-3` | `#00876a` | `#2ec4a0` | Chord diagram: query 3 |
| `--bk-chord-4` | `#b4579a` | `#e08ac6` | Chord diagram: query 4 |
| `--bk-chord-5` | `#8c6d00` | `#d8c44a` | Chord diagram: query 5 |
| `--bk-chord-6` | `#5e6fd6` | `#9aa8ff` | Chord diagram: query 6 |
| `--bk-chord-7` | `#a33b3b` | `#ff8a80` | Chord diagram: query 7 |
| `--bk-chord-8` | `#3d7d1e` | `#8fd16a` | Chord diagram: query 8 (and 9, 10, ... in turn) |
| `--bk-chord-query` | `#6c757d` | `#adb5bd` | Chord diagram: the queries |
| `--bk-accent` | `var(--bs-primary, #0d6efd)` | (same) | Highlights (the active HSP or hit) |
| `--bk-sidebar-width` | `16rem` | (same) | Width of the result page sidebar |
| `--bk-sticky-top` | `1rem` | (same) | Distance of the sticky sidebar from the top (see above) |

The default e-value colours are shades of one blue, from dark (strongest) to light in the
light mode and the reverse in the dark mode, so the classes can be told apart without
colour vision and have a contrast of at least 3:1 with the page background; each
graphic also has a legend and tooltips with the values. If you change them, keep these
properties. Everything else (text, borders, backgrounds) uses Bootstrap's variables.
Downloaded SVG and PNG graphics contain the colours in use when they were downloaded.

## URLs

Include the URLs under any prefix:

```python
path("tools/blast/", include("blastkit.urls")),
```

| Name | Path |
|---|---|
| `blastkit:search` | `""` |
| `blastkit:job` | `job/<uuid>/` |
| `blastkit:job_status` | `job/<uuid>/status.json` |
| `blastkit:download` | `job/<uuid>/download/<tsv\|tsv-full\|xml\|txt\|json>/` |
| `blastkit:job_report` | `job/<uuid>/report.json` (data for the result page) |
| `blastkit:job_alignments` | `job/<uuid>/alignments/<query>.json` (alignments of one query) |
| `blastkit:sequences` | `job/<uuid>/sequences/<full\|aligned>/` (FASTA of hit sequences) |
| `blastkit:sequence` | `job/<uuid>/sequence/<query>/<hit>/` (one hit sequence) |
| `blastkit:alignment_fasta` | `job/<uuid>/alignment-fasta/` (alignments as FASTA) |

The search page accepts `?job=<uuid>` to fill the form with an earlier search ("Edit
search").

## Logging

blastkit logs to the `blastkit` logger. Failed searches are logged at `ERROR` with the
job ID, program, database and the end of BLAST+'s error output; the full command and
error output are stored on the job and visible in the Django admin.

```python
LOGGING = {
    "version": 1,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"blastkit": {"handlers": ["console"], "level": "INFO"}},
}
```
