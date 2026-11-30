# Example site

A minimal Django project using django-blastkit, with two small synthetic databases.

```bash
cd example
# Build the example databases (makeblastdb from NCBI BLAST+)
makeblastdb -in data/transcripts.fa -dbtype nucl -parse_seqids -out blastdb/transcripts
makeblastdb -in data/proteins.fa -dbtype prot -parse_seqids -out blastdb/proteins

export BLAST_BIN_DIR=/path/to/ncbi-blast-2.17.0+/bin   # not needed if BLAST+ is on PATH
uv run python manage.py migrate
uv run python manage.py runserver
```

Open <http://127.0.0.1:8000/>. Searches run inside the web request (`inline` backend).
To try the worker backend:

```bash
BLASTKIT_JOB_BACKEND=worker uv run python manage.py runserver
BLASTKIT_JOB_BACKEND=worker uv run python manage.py blastkit_worker   # second terminal
```

The settings are in `example_site/settings.py`; only the `BLASTKIT` section is specific to
blastkit.
