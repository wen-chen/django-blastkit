# Installation (existing Django site)

If you do not have a Django site yet, follow the
[tutorial for biologists](tutorial-biologists.md) instead.

## Requirements

- Python 3.10 or later, Django 5.2 LTS, 6.0 or 6.1
- NCBI BLAST+ 2.12.0 or later (tested with 2.17.0), installed on the server

## 1. Install

```bash
uv add django-blastkit        # or: pip install django-blastkit
```

## 2. Build your BLAST databases

```bash
makeblastdb -in transcripts.fa -dbtype nucl -parse_seqids -out blastdb/transcripts
```

Or let django-blastkit choose the options: `django-blastkit makedb transcripts.fa --out
blastdb/transcripts` detects the sequence type, uses `-parse_seqids` when the IDs allow it,
and prints the settings entry for step 3 (add `--blast-bin DIR` if BLAST+ is not on your
`PATH`; `python manage.py blastkit_makedb` does the same inside a project).

Not sure whether your FASTA file is clean? Run `django-blastkit checkdb transcripts.fa`
(or `python manage.py blastkit_checkdb transcripts.fa` after step 3); it reports duplicate
IDs, invalid characters and other problems, and suggests a `makeblastdb` command.

## 3. Configure

```python
# settings.py
INSTALLED_APPS = [
    # ...
    "blastkit",
]

BLASTKIT = {
    "BLAST_BIN_DIR": "/opt/ncbi-blast-2.17.0+/bin",   # empty if BLAST+ is on PATH
    "DATABASES": [
        {
            "key": "transcripts",
            "title": "My transcripts",
            "path": BASE_DIR / "blastdb/transcripts",
            "type": "nucleotide",
            "hit_url": "/transcript/{id}/",
            "example": BASE_DIR / "blastdb/example.fa",
        },
    ],
    "BASE_TEMPLATE": "base.html",       # your site's base template
    "CONTENT_BLOCK": "content",         # the block that holds page content
}
```

```python
# urls.py
from django.urls import include, path

urlpatterns = [
    # ...
    path("blast/", include("blastkit.urls")),
]
```

All settings: [settings.md](settings.md). Templates, links and styles:
[customization.md](customization.md).

## 4. Create the tables and check

```bash
python manage.py migrate
python manage.py check
```

## 5. Run

For a quick try, set `"JOB_BACKEND": "inline"` and use `runserver`. With the default
`worker` backend, run the worker next to your web server:

```bash
python manage.py runserver
python manage.py blastkit_worker      # in a second terminal
```

For production, see [deployment.md](deployment.md).
