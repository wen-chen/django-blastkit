"""Searching several databases at once (spec v0.3 section 7)."""

import importlib
import json
from pathlib import Path

import pytest
from django.apps import apps

from blastkit import jobs, merging, runner, viewdata
from blastkit.forms import SearchForm
from blastkit.models import Job
from blastkit.results import Hit, Hsp, QueryResult, Report
from tests.test_api import submit as api_submit

pytestmark = pytest.mark.django_db
DATA = Path(__file__).parent / "data"
QUERIES = (DATA / "query_nucl.fa").read_text() + (DATA / "query_dup.fa").read_text()


def form_data(**values):
    data = {
        "sequence": QUERIES,
        "database": "nucl",
        "extra_databases": ["dup"],
        "evalue": "0.001",
        "max_target_seqs": "50",
        "preset": "normal",
        "low_complexity": "on",
    }
    data.update(values)
    return {k: v for k, v in data.items() if v is not None}


@pytest.fixture
def worker_backend(blastkit_settings, job_dir):
    blastkit_settings(JOB_BACKEND="worker")


def body(response):
    if hasattr(response, "streaming_content"):
        return b"".join(response.streaming_content).decode()
    return response.content.decode()


# -- the form -------------------------------------------------------------------------


def test_form_selects_databases():
    form = SearchForm(form_data(extra_databases=["dup", "nucl", "dup"]))
    assert form.is_valid(), form.errors
    assert [db.key for db in form.selected_databases] == ["nucl", "dup"]
    assert form.database.key == "nucl"
    form = SearchForm(form_data(extra_databases=None))
    assert form.is_valid()
    assert [db.key for db in form.selected_databases] == ["nucl"]


def test_form_errors(blastkit_settings):
    form = SearchForm(form_data(extra_databases=["prot"]))
    assert not form.is_valid()
    assert form.errors["extra_databases"] == [
        "Synthetic proteins: not a nucleotide database like Synthetic transcripts."
    ]
    form = SearchForm(form_data(extra_databases=["nope"]))
    assert not form.is_valid()
    assert "valid choice" in form.errors["extra_databases"][0]
    blastkit_settings(MAX_DATABASES_PER_SEARCH=1)
    form = SearchForm(form_data())
    assert not form.is_valid()
    assert form.errors["extra_databases"] == ["Search at most 1 databases at a time."]


def test_search_page(client):
    html = client.get("/blast/").content.decode()
    assert "Also search other databases" in html
    assert 'data-bk-extra-database="dup"' in html
    assert 'name="extra_databases" value="prot"' in html


# -- merging --------------------------------------------------------------------------


def make_hit(seqid, evalue, bits, db):
    hsp = Hsp.from_json({"num": 1, "evalue": evalue, "bit_score": bits, "align_len": 10})
    return Hit(
        num=0, id=seqid, raw_id=seqid, accession="", title="", length=100, hsps=[hsp], db_key=db
    )


def make_report(db, *queries):
    return Report(
        program="blastn",
        version="",
        reference="",
        params={},
        queries=[
            QueryResult(index=i + 1, id=f"q{i}", description="", length=50, hits=hits, message=m)
            for i, (hits, m) in enumerate(queries)
        ],
    )


def test_merge_reports():
    one = make_report(
        "a",
        ([make_hit("x", 1e-10, 50, "a"), make_hit("y", 1e-3, 20, "a")], ""),
        ([], "No hits found"),
        ([], "No hits found"),
    )
    two = make_report(
        "b",
        ([make_hit("x", 1e-10, 60, "b"), make_hit("z", 1e-20, 80, "b")], ""),
        ([make_hit("w", 1e-5, 30, "b")], ""),
        ([], "No hits found"),
    )
    merged = merging.merge_reports([one, two], limit=3)
    first = merged.queries[0].hits
    assert [(h.num, h.id, h.db_key) for h in first] == [(1, "z", "b"), (2, "x", "b"), (3, "x", "a")]
    assert [h.id for h in merged.queries[1].hits] == ["w"]
    assert merged.queries[1].message == ""
    assert merged.queries[2].message == "No hits found"


def test_merge_tables(tmp_path):
    columns = ("qseqid", "sseqid", "evalue", "bitscore")
    a = tmp_path / "a.tsv"
    b = tmp_path / "b.tsv"
    a.write_text("h\nq2\ts1\t1e-5\t40\nq1\ts1\t1e-10\t50\nq1\ts1\t1e-2\t20\nshort\n")
    b.write_text("h\nq1\ts9\t1e-30\t90\nq1\ts1\t1e-4\t30\nqx\ts5\t1\t5\n")
    out = tmp_path / "out.tsv"
    merging.merge_tables(
        [("a", a), ("b", b)], out, columns=columns, header=True, limit=2, query_ids=["q1", "q2"]
    )
    assert out.read_text().splitlines() == [
        "h\tdatabase",
        "q1\ts9\t1e-30\t90\tb",
        "q1\ts1\t1e-10\t50\ta",
        "q1\ts1\t1e-2\t20\ta",
        "q2\ts1\t1e-5\t40\ta",
        "qx\ts5\t1\t5\tb",  # a query BLAST named differently comes last
    ]
    merging.merge_tables([("a", a)], out, columns=columns, header=False, limit=1, query_ids=[])
    # No header: the short first line is skipped like any incomplete row.
    assert out.read_text().splitlines() == [
        "q2\ts1\t1e-5\t40\ta",
        "q1\ts1\t1e-10\t50\ta",
        "q1\ts1\t1e-2\t20\ta",
    ]


# -- jobs -----------------------------------------------------------------------------


def test_job_keys():
    job = Job(database_key="nucl")
    assert job.keys == ["nucl"] and not job.is_multi_database  # jobs from before 0.3
    job = Job(database_key="nucl", database_keys=["nucl", "dup"])
    assert job.is_multi_database
    assert job.database_directory(2) == job.directory / "db-2"
    assert Job().keys == []


def test_migration_fills_keys(worker_backend, client):
    client.post("/blast/", form_data(extra_databases=None))
    Job.objects.update(database_keys=[])
    module = importlib.import_module("blastkit.migrations.0004_job_database_keys")
    module.fill_database_keys(apps, None)
    assert Job.objects.get().database_keys == ["nucl"]


def test_queued(client, worker_backend):
    response = client.post("/blast/", form_data())
    assert response.status_code == 302
    job = Job.objects.get()
    assert job.database_key == "nucl"
    assert job.database_keys == ["nucl", "dup"]
    html = client.get(f"/blast/job/{job.pk}/").content.decode()
    assert "Synthetic transcripts, Duplicate IDs (no -parse_seqids)" in html
    edit = client.get("/blast/", {"job": str(job.pk)}).content.decode()
    assert 'value="dup" class="form-check-input" id="id_extra_databases_2" checked' in edit


def test_one_database_missing(client, worker_backend, blastkit_settings, settings):
    client.post("/blast/", form_data())
    job = Job.objects.get()
    blastkit_settings(DATABASES=[settings.BLASTKIT["DATABASES"][0]])
    Job.objects.filter(pk=job.pk).update(status=Job.Status.RUNNING)
    job = jobs.execute(job.pk)
    assert job.status == Job.Status.FAILED
    assert job.error_message.startswith("Searching dup failed: The selected database")
    assert job.error_detail.startswith("[dup] ")


@pytest.mark.blast
def test_search(client):
    response = client.post("/blast/", form_data())
    assert response.status_code == 302
    job = Job.objects.get()
    assert job.status == Job.Status.DONE, job.error_detail
    assert set(job.database_fingerprints) == {"nucl", "dup"}
    assert (job.directory / "db-2" / "result.asn").is_file()
    assert not job.archive_path.exists()

    report = jobs.load_report(job)
    first = report.queries[0].hits
    # dup is smaller, so its e-values are lower: its hit comes first.
    assert [(h.num, h.id, h.db_key) for h in first] == [(1, "geneA", "dup"), (2, "seq03", "nucl")]
    assert first[1].url == "/transcript/seq03/"
    assert first[0].url == "/detail/geneA-Danio-rerio"
    assert [h.db_key for h in report.queries[2].hits] == ["nucl"]
    view = json.loads(viewdata.report_path(job).read_text())
    assert view["databases"] == [
        {"key": "nucl", "title": "Synthetic transcripts"},
        {"key": "dup", "title": "Duplicate IDs (no -parse_seqids)"},
    ]
    assert view["queries"][0]["hits"][0]["db"] == "dup"

    page = client.get(f"/blast/job/{job.pk}/").content.decode()
    assert "E-values are computed for each database separately." in page
    assert '<th scope="col">Database</th>' in page
    assert '<td class="bk-db" title="Synthetic transcripts">Synthetic transcripts</td>' in page
    assert "Databases:</span> Synthetic transcripts, Duplicate IDs" in page
    assert f"/blast/job/{job.pk}/download/xml/?db=dup" in page
    data = json.loads(page.split('id="bk-result-data" type="application/json">')[1].split("<")[0])
    assert [db["key"] for db in data["databases"]] == ["nucl", "dup"]
    assert data["sequences"]["mode"] == "direct"

    tsv = body(client.get(f"/blast/job/{job.pk}/download/tsv/")).splitlines()
    assert tsv[0].startswith("q_exact\tgeneA\t") and tsv[0].endswith("\tdup")
    assert tsv[1].startswith("q_exact\tseq03\t") and tsv[1].endswith("\tnucl")
    full = body(client.get(f"/blast/job/{job.pk}/download/tsv-full/")).splitlines()
    assert full[0].endswith("\tpositive\tdatabase")
    assert len(full) == len(tsv) + 1

    response = client.get(f"/blast/job/{job.pk}/download/xml/", {"db": "dup"})
    assert response.status_code == 200
    assert response["Content-Disposition"].endswith(f'blast-blastn-{str(job.pk)[:8]}-dup.xml"')
    assert "geneA" in body(response)
    assert "Choose one of the databases" in body(client.get(f"/blast/job/{job.pk}/download/txt/"))
    assert client.get(f"/blast/job/{job.pk}/download/json/", {"db": "x"}).status_code == 409
    assert "seq03" in body(client.get(f"/blast/job/{job.pk}/download/json/", {"db": "nucl"}))

    # Full sequences: by ID from nucl, by scanning dup.
    fasta = body(
        client.get(f"/blast/job/{job.pk}/sequences/full/", {"scope": "query", "query": "0"})
    )
    assert fasta.count(">") == 2
    assert fasta.startswith(">geneA geneA-Danio-rerio\n")
    assert ">seq03 " in fasta
    single = body(client.get(f"/blast/job/{job.pk}/sequence/0/2/"))
    assert single.startswith(">seq03 ")


@pytest.mark.blast
def test_sequences_unavailable_in_one_database(client, blastkit_settings, settings):
    databases = [dict(db) for db in settings.BLASTKIT["DATABASES"]]
    databases[2]["sequences"] = False
    blastkit_settings(DATABASES=databases)
    client.post("/blast/", form_data())
    job = Job.objects.get()
    response = client.get(f"/blast/job/{job.pk}/sequences/full/", {"scope": "all"})
    assert response.status_code == 409
    assert "not available for Duplicate IDs" in body(response)
    nucl_only = body(client.get(f"/blast/job/{job.pk}/sequence/0/2/"))
    assert nucl_only.startswith(">seq03 ")
    # The page offers full sequences only for the hits of the database that has them
    page = client.get(f"/blast/job/{job.pk}/").content.decode()
    data = json.loads(page.split('id="bk-result-data" type="application/json">')[1].split("<")[0])
    assert data["sequences"]["mode"] == "direct"
    assert data["sequences"]["modes"] == {"nucl": "direct", "dup": "none"}
    report = jobs.load_report(job)
    for query in report.queries:
        for hit in query.hits:
            fasta = f"/blast/job/{job.pk}/sequence/{query.index - 1}/{hit.num}/?download=1"
            assert (fasta in page) == (hit.db_key == "nucl"), (hit.db_key, hit.num)
    databases[0]["sequences"] = False
    blastkit_settings(DATABASES=databases)
    page = client.get(f"/blast/job/{job.pk}/").content.decode()
    assert "This site does not offer full sequences of this database." in page


@pytest.mark.blast
def test_api(client):
    response = api_submit(client, {"sequence": QUERIES, "databases": ["nucl", "dup"]})
    assert response.status_code == 200, response.json()
    data = response.json()
    assert data["databases"] == ["nucl", "dup"]
    assert data["database"] == "nucl"
    downloads = data["urls"]["downloads"]
    assert downloads["tsv"].endswith("/download/tsv/")
    assert downloads["xml"]["dup"].endswith("/download/xml/?db=dup")
    assert client.get(downloads["xml"]["dup"]).status_code == 200


def test_api_errors(client, worker_backend):
    both = {"sequence": QUERIES, "database": "nucl", "databases": ["dup"]}
    assert "Give only one" in api_submit(client, both).json()["error"]
    for wrong in ([], "nucl", [1]):
        response = api_submit(client, {"sequence": QUERIES, "databases": wrong})
        assert "databases" in response.json()["error"]
    mixed = api_submit(client, {"sequence": QUERIES, "databases": ["nucl", "prot"]}).json()
    assert "not a nucleotide database" in mixed["fields"]["extra_databases"][0]
    single = api_submit(client, {"sequence": QUERIES, "databases": ["dup"]}).json()
    assert single["databases"] == ["dup"]


def run_queued(client, **values):
    client.post("/blast/", form_data(**values))
    job = Job.objects.get()
    Job.objects.filter(pk=job.pk).update(status=Job.Status.RUNNING)
    return job


@pytest.mark.parametrize("problem", ["parameters", "unexpected", "prepare", "prepare-unexpected"])
def test_execute_errors(client, worker_backend, monkeypatch, problem):
    job = run_queued(client)
    if problem == "parameters":
        Job.objects.filter(pk=job.pk).update(parameters={"program": "nope"})
    elif problem == "unexpected":
        monkeypatch.setattr(runner, "run_search", lambda *a, **k: 1 / 0)
    else:
        fake_runs(monkeypatch)

        def broken(job, report=None):
            if problem == "prepare":
                raise viewdata.PrepareError("broken")
            raise RuntimeError("broken")  # for example from a hit_annotator module

        monkeypatch.setattr(viewdata, "prepare", broken)
    job = jobs.execute(job.pk)
    assert job.status == Job.Status.FAILED
    assert job.error_detail


def fake_runs(monkeypatch, stderr=""):
    def run_search(program, arguments, *, query, archive, database=None, subject=None):
        archive.write_text("archive")
        return runner.RunResult(command=[], returncode=0, stdout="", stderr=stderr)

    def format_archive(archive, fmt, output, database=None, timeout=None):
        output.write_text((DATA / "json" / "blastn.json").read_text())
        return runner.RunResult(command=[], returncode=0, stdout="", stderr="")

    monkeypatch.setattr(runner, "run_search", run_search)
    monkeypatch.setattr(runner, "format_archive", format_archive)


def test_warnings_kept(client, worker_backend, monkeypatch):
    job = run_queued(client)
    fake_runs(monkeypatch, stderr="Warning: something\n")
    job = jobs.execute(job.pk)
    assert job.status == Job.Status.DONE, job.error_detail
    assert job.stderr_path.read_text() == (
        "[nucl]\nWarning: something\n[dup]\nWarning: something\n"
    )


@pytest.mark.blast
def test_download_problems(client, monkeypatch):
    client.post("/blast/", form_data())
    job = Job.objects.get()
    first = client.get(f"/blast/job/{job.pk}/download/tsv/")
    again = client.get(f"/blast/job/{job.pk}/download/tsv/")  # the merged file is kept
    assert body(first) == body(again)
    assert client.get(f"/blast/job/{job.pk}/download/txt/", {"db": "dup"}).status_code == 200
    assert client.get(f"/blast/job/{job.pk}/download/txt/", {"db": "dup"}).status_code == 200

    def failing(*args, **kwargs):
        raise runner.BlastFailedError("no", 1)

    monkeypatch.setattr(runner, "format_archive", failing)
    response = client.get(f"/blast/job/{job.pk}/download/xml/", {"db": "nucl"})
    assert response.status_code == 409
    assert "could not be produced" in body(response)
    Job.objects.filter(pk=job.pk).update(database_fingerprints={"nucl": "old", "dup": "old"})
    response = client.get(f"/blast/job/{job.pk}/download/xml/", {"db": "dup"})
    assert "The database has changed" in body(response)


def test_merge_tables_odd_numbers(tmp_path):
    table = tmp_path / "a.tsv"
    table.write_text("q1\ts1\tN/A\tN/A\nq1\ts2\t1e-3\t10\n")
    out = tmp_path / "out.tsv"
    columns = ("qseqid", "sseqid", "evalue", "bitscore")
    merging.merge_tables([("a", table)], out, columns=columns, header=False, limit=5, query_ids=[])
    assert [line.split("\t")[1] for line in out.read_text().splitlines()] == ["s2", "s1"]
