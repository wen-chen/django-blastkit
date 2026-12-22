# Tutorial: a BLAST web server for your lab

This tutorial sets up a web page where you, your group or your collaborators can BLAST
sequences against your own databases (a genome, a transcriptome, a set of proteins). You
will not write any Python code; you will copy a few commands and edit two files.

You need a Linux or macOS computer (a lab server or your own machine) and a terminal.
Allow about 30 minutes.

Only want to search your databases on your own computer, or share them in your lab for a
while? After steps 1 and 2, one command is enough:
`uvx django-blastkit serve FOLDER --build` (see
[A BLAST server with one command](serve.md)). This tutorial builds a site that you can
customize, link to your own pages and keep running as a service.

## 1. Install NCBI BLAST+

If `blastn -version` already works in your terminal, skip this step.

Download BLAST+ from NCBI and unpack it (Linux shown; for macOS choose the
`x64-macosx` or `aarch64-macosx` file from the same directory):

```bash
mkdir -p ~/programs && cd ~/programs
curl -LO https://ftp.ncbi.nlm.nih.gov/blast/executables/blast+/2.17.0/ncbi-blast-2.17.0+-x64-linux.tar.gz
tar -xzf ncbi-blast-2.17.0+-x64-linux.tar.gz
~/programs/ncbi-blast-2.17.0+/bin/blastn -version
```

The last command prints `blastn: 2.17.0+`. Remember the `bin` directory: here it is
`~/programs/ncbi-blast-2.17.0+/bin`. You will need its full path (run `echo ~` to see what
`~` stands for, e.g. `/home/alice`).

## 2. Install uv

[uv](https://docs.astral.sh/uv/) installs Python and the web framework for you:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Close and reopen the terminal, then check with `uv --version`.

## 3. Create the project

```bash
mkdir ~/labblast && cd ~/labblast
uv init --bare
uv add django django-blastkit
uv run django-admin startproject labblast .
```

You now have a `manage.py` file and a `labblast/` folder with the settings.

## 4. Build your BLAST databases

Put your FASTA files in a `data/` folder and build one database per file:

```bash
mkdir -p data blastdb
cp /path/to/transcripts.fa data/
uv run django-blastkit --blast-bin ~/programs/ncbi-blast-2.17.0+/bin \
    makedb data/transcripts.fa --out blastdb/transcripts --title "My transcripts"
```

`makedb` finds out whether the file holds nucleotide or protein sequences, accepts
gzip-compressed files (`transcripts.fa.gz`), and indexes the sequence IDs
(`makeblastdb -parse_seqids`) when they allow it. If they do not (for example duplicate
IDs), it builds the database without the index and tells you why; everything still works,
only full sequence downloads are slower for very large databases. At the end it prints
the lines to add to your settings in step 5.

To see every problem in a FASTA file (duplicate IDs, invalid characters, empty
sequences), check it:

```bash
uv run django-blastkit --blast-bin ~/programs/ncbi-blast-2.17.0+/bin \
    checkdb data/transcripts.fa
```

You can also run `makeblastdb` yourself; `checkdb` prints a suitable command. Given a
database path (`blastdb/transcripts`), `checkdb` checks that the database can be opened.

Optionally, save one or two example query sequences in `data/example.fa`; they will be
offered on the search page with a "Use example" button.

## 5. Configure

Open `labblast/settings.py` in a text editor.

Find `INSTALLED_APPS` and add `'blastkit',` as the last entry:

```python
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'blastkit',
]
```

Then add this at the end of the file, changing the BLAST+ path, titles and file names to
yours:

```python
BLASTKIT = {
    "BLAST_BIN_DIR": "/home/alice/programs/ncbi-blast-2.17.0+/bin",
    "JOB_BACKEND": "inline",
    "TIMEOUT": 25,
    "DATABASES": [
        {
            "key": "transcripts",
            "title": "Transcriptome assembly v1",
            "path": BASE_DIR / "blastdb" / "transcripts",
            "type": "nucleotide",
            "example": BASE_DIR / "data" / "example.fa",
        },
        # Add more databases by copying the block above. Each needs its own "key".
        # Protein databases use "type": "protein".
    ],
}
```

Remove the `"example"` line if you did not create an example file.

Now replace the whole content of `labblast/urls.py` with:

```python
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("blast/", include("blastkit.urls")),
    path("", RedirectView.as_view(url="/blast/", permanent=False)),
]
```

## 6. Start the server

```bash
uv run python manage.py migrate
uv run python manage.py check
uv run python manage.py runserver
```

`check` must say `System check identified no issues`. If it reports a problem, it tells
you what to fix (for example a wrong database path).

Open <http://127.0.0.1:8000/> in your browser, click "Use example" (or paste a sequence)
and press "Search". You can also drop a FASTA or FASTQ file onto the sequence box, or
choose one with "Load from file"; FASTQ reads are converted to FASTA. The file is read by
your browser and is not uploaded as a file. On the results page, "Edit search" opens the
form again with the same sequences and options, so you can change one and search again.

![A results page: each row of the graphic summary is one hit, coloured by e-value](images/results.png)

The results page shows where each hit matches your sequence, a table of hits you can
sort, filter and select, the alignments, and downloads of the hit sequences.
[Reading the results page](results.md) explains each part.

Stop the server with Ctrl+C.

## 7. Next steps

- **Let others use it.** `runserver` is meant for your own computer. To run the BLAST
  server for your lab, ask your IT administrator to set it up behind a web server, or
  follow [deployment.md](deployment.md). For longer searches, switch to the `worker`
  backend described there.
- **Link hits to your own pages**, use more options: [settings.md](settings.md) and
  [customization.md](customization.md).
- **See failed searches**: create an administrator account with
  `uv run python manage.py createsuperuser` and open <http://127.0.0.1:8000/admin/>.

## Troubleshooting

| Message | What to do |
|---|---|
| `blastkit.E004 BLAST+ programs not found` | Check `BLAST_BIN_DIR`: it must be the full path of the `bin` directory containing `blastn`. |
| `blastkit.E003 BLAST database ... not found` | Check `path`: it is the `-out` value given to `makeblastdb`, without file extension. Also check `type`. |
| "The search took longer than 25 seconds" | Use fewer or shorter queries, a stricter e-value, or the `worker` backend with a longer `TIMEOUT`. |
