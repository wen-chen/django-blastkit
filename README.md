# django-blastkit

[![PyPI](https://img.shields.io/pypi/v/django-blastkit)](https://pypi.org/project/django-blastkit/)
[![Tests](https://github.com/wen-chen/django-blastkit/actions/workflows/test.yml/badge.svg)](https://github.com/wen-chen/django-blastkit/actions/workflows/test.yml)

**Live demo:** <https://www.biochen.org/django-blastkit/>

**A pluggable Django app that adds a modern NCBI BLAST+ search service to any Django site.**

django-blastkit is for two kinds of users:

- **Biological database developers** who run a Django site and want BLAST search that matches their site's look and links hits to their own record pages.
- **Biologists** with a set of sequences who want a simple BLAST web server for their lab, set up by following a tutorial and editing one configuration file.

![A django-blastkit results page: graphic summary of the hits, sidebar with queries and downloads](https://raw.githubusercontent.com/wen-chen/django-blastkit/main/docs/images/results.png)

## Features

**Search**

- blastn (megablast, dc-megablast, blastn, blastn-short), blastp, blastx, tblastn and tblastx against databases declared in settings
- FASTA or raw sequence input, pasted or loaded from a file (FASTQ is converted), with automatic nucleotide/protein detection and program suggestions
- Several databases in one search, or your own target sequences instead of a database (BLAST's `-subject`)
- "Edit search" to change one option and search again, and a History page of the searches made in the browser (no login)
- Background jobs with a stable, shareable result URL, via a built-in database-backed worker. No Celery, Redis or RabbitMQ needed.

**Results**

- A graphic summary of each query's hits, coloured by e-value, and an HSP diagram for each hit
- Hit tables that sort, filter and select; alignments wrapped to the window and coloured by residue
- Length distributions, report statistics (e-value, identity, HSPs per hit, query coverage) and a chord diagram linking the queries to their top hits
- Downloads of full hit sequences, aligned regions and alignments (FASTA) for one hit, the selected hits, a query or all queries; HSPs as GFF3 or BED for genome browsers; tables (TSV, including a 26-column full table), XML, pairwise text and JSON
- Fast with large results (hundreds of hits per query); usable without JavaScript; keyboard and screen reader friendly; dark mode and print styles; graphics export as SVG or PNG

**Without a Django project**

- `django-blastkit serve FOLDER` serves a folder of BLAST databases or FASTA files with one command
- `django-blastkit makedb` builds a BLAST database from a FASTA file, choosing the options for you; `django-blastkit checkdb` lists the problems in a FASTA file

**For site developers**

- Hits linked to your own pages through a simple `hit_url` setting, and your own hit columns (gene names, expression...) and genome browser links from a `hit_annotator` function
- A JSON API to submit searches and fetch results from programs; per-client rate limits
- Overridable templates that use your site's base template; Bootstrap 5 markup and CSS variables for the colours; no JavaScript libraries or build step
- Startup checks for the BLAST+ installation and database files, plus a database checking command
- **Depends only on Django.** Requires a local NCBI BLAST+ installation.

## Quick start

### Without a Django project

With [BLAST+](https://www.biochen.org/django-blastkit/docs/tutorial-biologists/) and
[uv](https://docs.astral.sh/uv/) installed, serve a folder of BLAST databases (or FASTA
files) with one command:

```bash
uvx django-blastkit serve ./dbs/ --build
```

See [A BLAST server with one command](https://www.biochen.org/django-blastkit/docs/serve/).

### In a Django site

```bash
uv add django-blastkit        # or: pip install django-blastkit
```

```python
INSTALLED_APPS = [..., "blastkit"]

BLASTKIT = {
    "DATABASES": [{
        "key": "transcripts",
        "title": "My transcripts",
        "path": BASE_DIR / "blastdb/transcripts",
        "type": "nucleotide",
        "hit_url": "/transcript/{id}/",
    }],
}
```

```python
urlpatterns = [path("blast/", include("blastkit.urls"))]
```

```bash
python manage.py migrate
python manage.py check              # verifies BLAST+ and the database files
python manage.py blastkit_worker    # runs queued searches (or set "JOB_BACKEND": "inline")
```

## Documentation

The documentation for the latest release is at <https://www.biochen.org/django-blastkit/docs/>:

- [Installation in an existing Django site](https://www.biochen.org/django-blastkit/docs/installation/)
- [A BLAST server with one command](https://www.biochen.org/django-blastkit/docs/serve/): `django-blastkit serve`, `django-blastkit makedb`
- [Tutorial: a BLAST web server for your lab](https://www.biochen.org/django-blastkit/docs/tutorial-biologists/) (no Python needed)
- [Reading the results page](https://www.biochen.org/django-blastkit/docs/results/): graphics, hit selection and downloads, with screenshots
- [JSON API](https://www.biochen.org/django-blastkit/docs/api/): submit searches and fetch results from programs
- [Settings reference](https://www.biochen.org/django-blastkit/docs/settings/)
- [Customization: templates, hit links, styles](https://www.biochen.org/django-blastkit/docs/customization/)
- [Deployment: worker service, cleanup](https://www.biochen.org/django-blastkit/docs/deployment/)
- [Example project](https://github.com/wen-chen/django-blastkit/tree/main/example)

## Development

```bash
uv sync
export BLASTKIT_TEST_BLAST_BIN_DIR=/path/to/ncbi-blast-2.17.0+/bin
uv run pytest                 # tests needing BLAST+ are skipped when it is not found
uvx nox                       # Python x Django test matrix
node --test "tests/js/**/*.test.mjs"   # JavaScript unit tests (Node.js 22 or later)
BLASTKIT_PERF_STRICT=1 uv run pytest tests/test_performance.py   # also check page render time
```

## Compatibility

- Django 5.2 LTS, 6.0, 6.1
- Python 3.10–3.14
- NCBI BLAST+ 2.12.0 or later; tested with 2.17.0

## License

MIT. The bundled Bootstrap CSS is also MIT-licensed (see `src/blastkit/static/blastkit/vendor/`).

BLAST® is a registered trademark of the National Library of Medicine. This project is not affiliated with NCBI or with SequenceServer.
