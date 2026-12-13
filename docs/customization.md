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

Your project's template directory must come before app templates, which is the default
when it is listed in `TEMPLATES["DIRS"]`.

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
| `blastkit:download` | `job/<uuid>/download/<tsv\|xml\|txt\|json>/` |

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
