# django-blastkit

> **Status: planning.** Nothing is released yet. The first release, 0.1.0, is in development. See [docs/planning/](docs/planning/) (in Chinese) for the design.

**A pluggable Django app that adds a modern NCBI BLAST+ search service to any Django site.**

django-blastkit is for two kinds of users:

- **Biological database developers** who run a Django site and want BLAST search that matches their site's look and links hits to their own record pages.
- **Biologists** with a set of sequences who want a simple BLAST web server for their lab, set up by following a tutorial and editing one configuration file.

## Planned features (0.1.0)

- blastn (megablast, dc-megablast, blastn, blastn-short), blastp, blastx, tblastn and tblastx against databases declared in settings
- FASTA or raw sequence input, with automatic nucleotide/protein detection and program suggestions
- Background jobs with a stable result URL, via a built-in database-backed worker. No Celery, Redis or RabbitMQ needed.
- Hit tables and alignments, with hits linked to your own pages through a simple `hit_url` setting
- Downloads in tabular, XML, text and JSON formats
- Overridable templates that use your site's base template; Bootstrap 5 markup, no jQuery
- Startup checks for the BLAST+ installation and database files, plus a database checking command
- **Depends only on Django.** Requires a local NCBI BLAST+ installation.

Later releases will add SequenceServer-style visualisations (0.2) and further BLAST-related tools (0.3).

## Planned usage

```bash
uv add django-blastkit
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
python manage.py blastkit_worker
```

## Compatibility (planned)

- Django 5.2 LTS, 6.0, 6.1
- Python 3.10–3.14
- NCBI BLAST+ 2.17.0 (minimum version to be confirmed)

## License

To be decided (MIT planned).

BLAST® is a registered trademark of the National Library of Medicine. This project is not affiliated with NCBI or with SequenceServer.
