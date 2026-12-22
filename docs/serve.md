# A BLAST server with one command

`django-blastkit serve` runs a complete BLAST web server for a folder of BLAST
databases. It needs no Django project and no configuration: use it for your own
computer or to share databases with your lab.

For a public website, add blastkit to a Django project instead (see
[Installation](installation.md) and [Deployment](deployment.md)).

## What you need

- [uv](https://docs.astral.sh/uv/) (or `pip`), and
- NCBI BLAST+ 2.12 or newer (see [step 2 of the tutorial](tutorial-biologists.md)).

## Start the server

Put your BLAST databases, or just FASTA files, in one folder, then:

```bash
uvx django-blastkit serve ./dbs/ --build
```

`uvx` downloads django-blastkit and runs it without installing anything. With
`pip install django-blastkit`, run `django-blastkit serve ./dbs/ --build` instead.
If the BLAST+ programs are not on your `PATH`, add `--blast-bin`:

```bash
uvx django-blastkit --blast-bin ~/programs/ncbi-blast-2.17.0+/bin serve ./dbs/ --build
```

The output looks like this:

```text
django-blastkit 0.3.0 with BLAST+ 2.17.0+
Building 1 database(s) in /home/me/dbs/.blastkit/databases:
  built /home/me/dbs/.blastkit/databases/transcripts from /home/me/dbs/transcripts.fa (2,104 sequences)
Databases in /home/me/dbs:
  transcripts         nucleotide         2,104 sequences  transcripts
  proteins-swissprot  protein          573,230 sequences  swissprot
Results are kept in /home/me/dbs/.blastkit for 30 days.
Serving on http://localhost:8000/  (press Ctrl+C to stop)
```

Open the address in your web browser (`--open` does it for you). Press Ctrl+C in the
terminal to stop the server; a search that is running then stops too.

## How the databases are found

- Every BLAST database in the folder and its subfolders is offered on the search
  page. Its key comes from the path (`proteins/swissprot` becomes
  `proteins-swissprot`) and its title from the database title.
- FASTA files (`.fa`, `.fasta`, `.fna`, `.faa`, `.fas`, also gzip-compressed) without
  a database of the same name are listed at start-up. With `--build`, a database is
  built for each of them with the options `django-blastkit makedb` chooses (see below)
  and kept in `.blastkit/databases/`; your folder is not changed.
- Restart the server after adding databases.

## Options

| Option | Default | Meaning |
|---|---|---|
| `--host` | `127.0.0.1` | Address to listen on. The default allows connections from this computer only; `--host 0.0.0.0` lets other computers in your network connect. |
| `--port` | `8000` | Port. |
| `--data DIR` | `FOLDER/.blastkit` | Where results, the server's own database and built BLAST databases are kept. Use it when the database folder is read-only. |
| `--build` | off | Build databases for FASTA files that have none. |
| `--threads` | `1` | Threads per search (BLAST `-num_threads`). |
| `--timeout` | `600` | Seconds before a search is stopped. |
| `--title` | `BLAST · FOLDER` | Title shown on the pages. |
| `--open` | off | Open the site in your web browser. |
| `--verbose` | off | Print every request. |

Searches run one at a time, in the order they were submitted. Results are deleted
after 30 days.

## Sharing with your lab

```bash
django-blastkit serve /data/blast --host 0.0.0.0 --port 8000
```

Colleagues then open `http://<your computer's address>:8000/`. Anyone who can reach
your computer can use the server, so do this only in a trusted network. The server
has no user accounts, HTTPS or automatic restarts; for those, set up a Django site as
described in [Deployment](deployment.md).

## Building a database from a FASTA file

```bash
django-blastkit makedb transcripts.fa --title "My transcripts"
```

`makedb` finds out whether the file holds nucleotide or protein sequences, accepts
gzip-compressed files, and uses `makeblastdb -parse_seqids` (which indexes the
sequence IDs) when the IDs allow it; otherwise it says why and builds without it.
Options: `--out PATH` (default: next to the FASTA file), `--type nucleotide|protein`,
`--no-parse-seqids`, `--force` (replace an existing database). In a Django project,
`python manage.py blastkit_makedb` does the same.

`django-blastkit checkdb transcripts.fa` lists the problems in a FASTA file (duplicate
IDs, invalid characters, empty sequences) and suggests a `makeblastdb` command; given a
database path, it checks that the database can be opened. In a Django project,
`python manage.py blastkit_checkdb` does the same.

`django-blastkit version` shows the versions of django-blastkit, Django, Python and
the BLAST+ it finds.
