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
