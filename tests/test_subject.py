"""Aligning queries with target sequences entered by the user (spec v0.3 section 6)."""

import json
from pathlib import Path

import pytest

from blastkit import downloads, jobs, runner, viewdata
from blastkit.databases import get_database
from blastkit.forms import SUBJECT_CHOICE, SearchForm
from blastkit.models import Job
from blastkit.results import parse_report
from blastkit.sequences import SequenceError, parse_sequences
from tests.test_views import post

pytestmark = pytest.mark.django_db
DATA = Path(__file__).parent / "data"
QUERY = (DATA / "query_nucl.fa").read_text()
PROTEIN_QUERY = (DATA / "query_prot.fa").read_text()


def fasta_records(path):
    records, name = {}, None
    for line in path.read_text().splitlines():
        if line.startswith(">"):
            name = line[1:].split()[0]
            records[name] = [line]
        elif name:
            records[name].append(line)
    return records


NUCL = fasta_records(DATA / "nucl.fa")
TARGETS = "\n".join("\n".join(NUCL[name]) for name in ("seq03", "seq07", "seq12")) + "\n"


def form_data(**values):
    data = {
        "sequence": QUERY,
        "database": SUBJECT_CHOICE,
        "subject": TARGETS,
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


# -- parsing and validation -----------------------------------------------------------


def test_parse_targets(blastkit_settings):
    parsed = parse_sequences(">\nACGT\n>x\nAC", subject=True)  # short sequences are fine
    assert [s.id for s in parsed.queries] == ["Subject_1", "x"]
    parsed = parse_sequences(">a x\nACGT\n>a y\nACGG", subject=True)
    assert [s.id for s in parsed.queries] == ["a", "a_2"]
    with pytest.raises(SequenceError, match="Please enter the target sequences"):
        parse_sequences("", subject=True)
    with pytest.raises(SequenceError, match=r"Target sequence 2 \(b\) contains an invalid"):
        parse_sequences(">a\nACGT\n>b\nAC1!", subject=True)
    with pytest.raises(SequenceError, match="The target sequence is empty"):
        parse_sequences(">a\n", subject=True)
    blastkit_settings(MAX_SUBJECTS=2, MAX_SUBJECT_LENGTH=10)
    with pytest.raises(SequenceError, match=r"Too many sequences \(3\)\. The maximum is 2"):
        parse_sequences(">a\nA\n>b\nC\n>c\nG", subject=True)
    with pytest.raises(SequenceError, match="exceeds the limit of 10"):
        parse_sequences(">a\nACGTACGT\n>b\nACGT", subject=True)
    with pytest.raises(SequenceError, match="too long"):
        parse_sequences("A" * 11, subject=True)


def test_form_choice():
    form = SearchForm()
    assert form.fields["database"].choices[-1] == (
        SUBJECT_CHOICE,
        "Sequences I enter (no database)",
    )


def test_form_valid():
    form = SearchForm(form_data())
    assert form.is_valid(), form.errors
    assert form.is_subject_search
    assert form.database is None
    assert [s.id for s in form.subjects.queries] == ["seq03", "seq07", "seq12"]
    assert form.parameters.program == "blastn"


def test_form_chooses_program_from_both_types():
    form = SearchForm(form_data(sequence=PROTEIN_QUERY))
    assert form.is_valid(), form.errors
    assert form.parameters.program == "tblastn"
    protein_targets = "\n".join(fasta_records(DATA / "prot.fa")["seq03_p"])
    form = SearchForm(form_data(sequence=PROTEIN_QUERY, subject=protein_targets))
    assert form.is_valid(), form.errors
    assert form.parameters.program == "blastp"


def test_form_errors():
    form = SearchForm(form_data(subject=""))
    assert not form.is_valid()
    assert form.errors["subject"] == ["Please enter the target sequences."]
    form = SearchForm(form_data(program="blastp"))
    assert not form.is_valid()
    assert "aligns a protein query with protein targets" in form.errors["program"][0]
    # Target sequences are ignored when a database is chosen.
    form = SearchForm(form_data(database="nucl", subject="not checked 123"))
    assert form.is_valid(), form.errors
    assert not form.is_subject_search and form.subjects is None


# -- running --------------------------------------------------------------------------


def test_run_search_arguments(monkeypatch, tmp_path):
    seen = {}

    def fake_run(command, timeout, cwd=None):
        seen["command"] = command
        seen["cwd"] = cwd
        return runner.RunResult(command=command, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(runner, "_run", fake_run)
    runner.run_search(
        "blastn", [], query=tmp_path / "q.fa", subject=tmp_path / "s.fa", archive=tmp_path / "a"
    )
    command = seen["command"]
    assert command[command.index("-subject") + 1] == str(tmp_path / "s.fa")
    assert "-db" not in command and "-num_threads" not in command
    assert seen["cwd"] is None
    with pytest.raises(ValueError, match="either"):
        runner.run_search("blastn", [], query=tmp_path / "q.fa", archive=tmp_path / "a")


def test_submit_needs_one_target():
    parsed = parse_sequences(QUERY)
    form = SearchForm(form_data())
    assert form.is_valid()
    with pytest.raises(ValueError, match="either"):
        jobs.submit(parsed, form.parameters, None)
    with pytest.raises(ValueError, match="either"):
        jobs.submit(parsed, form.parameters, get_database("nucl"), subjects=form.subjects)


def test_queued_job(client, worker_backend):
    response = client.post("/blast/", form_data())
    assert response.status_code == 302
    job = Job.objects.get()
    assert job.database_key == ""
    assert job.subject_count == 3
    assert job.subject_length == sum(len("".join(NUCL[n][1:])) for n in ("seq03", "seq07", "seq12"))
    assert job.subject_path.read_text().startswith(">seq03 synthetic transcript seq03\n")
    html = client.get(f"/blast/job/{job.pk}/").content.decode()
    assert "Sequences entered by the user (3)" in html


@pytest.mark.blast
def test_search(client):
    response = client.post("/blast/", form_data())
    job = Job.objects.get()
    assert response.status_code == 302
    assert job.status == Job.Status.DONE, job.error_detail
    assert job.database_fingerprint == ""
    report = jobs.load_report(job)
    hits = {q.id: [h.id for h in q.hits] for q in report.queries}
    assert hits == {"q_exact": ["seq03"], "q_mut": ["seq07"], "q_rc": ["seq12"], "q_none": []}
    assert report.queries[3].message == "No hits found"

    page = client.get(f"/blast/job/{job.pk}/").content.decode()
    assert "Sequences entered by the user (3)" in page
    data = json.loads(page.split('id="bk-result-data" type="application/json">')[1].split("<")[0])
    assert data["sequences"]["mode"] == "subject"
    assert data["database"] == {"key": "", "title": "Sequences entered by the user (3)"}
    view = json.loads(viewdata.report_path(job).read_text())
    assert view["database"]["type"] == "nucleotide"

    # BLAST's own formats come from the archive alone.
    for fmt in ("tsv", "xml", "txt", "tsv-full"):
        download = client.get(f"/blast/job/{job.pk}/download/{fmt}/")
        assert download.status_code == 200, fmt
        assert b"seq07" in b"".join(download.streaming_content)

    # Full sequences come from the job's subject.fa.
    full = client.get(f"/blast/job/{job.pk}/sequences/full/", {"scope": "all"})
    text = b"".join(full.streaming_content).decode()
    assert text.count(">") == 3
    assert "".join(NUCL["seq12"][1:]) in text.replace("\n", "")
    single = client.get(f"/blast/job/{job.pk}/sequence/1/1/")
    assert single.status_code == 200, single.content
    single = b"".join(single.streaming_content).decode()
    assert single.startswith(">seq07 synthetic transcript seq07\n")


@pytest.mark.blast
def test_translated_search(client):
    response = client.post("/blast/", form_data(sequence=PROTEIN_QUERY))
    assert response.status_code == 302
    job = Job.objects.get()
    assert job.program == "tblastn"
    assert job.status == Job.Status.DONE, job.error_detail
    assert any(q.hits for q in jobs.load_report(job).queries)


@pytest.mark.blast
def test_unusual_ids(client):
    seq = "".join(NUCL["seq03"][1:])
    targets = "".join(
        f">{name} d\n{seq}\n" for name in ("sp|P1|X_HUMAN", "ref|NM_1.1|", "chr1:1-9", "a")
    )
    client.post("/blast/", form_data(subject=targets + f">a\n{seq}\n", max_target_seqs="10"))
    job = Job.objects.get()
    assert job.status == Job.Status.DONE, job.error_detail
    hits = jobs.load_report(job).queries[0].hits
    assert sorted(h.id for h in hits) == ["NM_1.1", "a", "a_2", "chr1:1-9", "sp|P1|X_HUMAN"]
    full = client.get(f"/blast/job/{job.pk}/sequences/full/", {"scope": "query", "query": "0"})
    text = b"".join(full.streaming_content).decode()
    assert text.count(">") == 5
    assert ">NM_1.1 d\n" in text


def test_missing_target_sequence(client, worker_backend):
    client.post("/blast/", form_data())
    job = Job.objects.get()
    hit = {"seqid": "nope", "id": "nope", "description": ""}
    with pytest.raises(downloads.DownloadError) as excinfo:
        downloads._subject_records(job, [hit])
    assert excinfo.value.status == 500
    job.subject_path.unlink()
    with pytest.raises(downloads.DownloadError):
        downloads._subject_records(job, [hit])


def test_edit_search(client, worker_backend):
    client.post("/blast/", form_data(subject=">t1\nACGTACGTAAAACCCC\n"))
    job = Job.objects.get()
    html = client.get("/blast/", {"job": str(job.pk)}).content.decode()
    assert f'<option value="{SUBJECT_CHOICE}" selected>' in html
    assert "&gt;t1\nACGTACGTAAAACCCC\n</textarea>" in html
    assert "no longer available" not in html


def test_search_page(client):
    html = client.get("/blast/").content.decode()
    assert 'name="subject"' in html
    assert "data-bk-subject-box" in html
    marker = 'id="bk-page-data" type="application/json">'
    page_data = json.loads(html.split(marker)[1].split("<")[0])
    assert page_data["subject_choice"] == SUBJECT_CHOICE
    assert page_data["max_subject_file_bytes"] == 2_100_000


def test_page_error_kept(client, worker_backend):
    response = client.post("/blast/", form_data(subject=">t\nAC1"))
    assert response.status_code == 200
    assert "The target sequence contains an invalid character" in response.content.decode()


def test_form_without_target_box(client, worker_backend):
    # Sites that override the template and never send "subject" still work.
    assert post(client).status_code == 302


# -- results --------------------------------------------------------------------------


def hit(num, seqid, evalue, bits):
    return {
        "num": num,
        "description": [{"id": seqid, "title": f"{seqid} t"}],
        "len": 100,
        "hsps": [{"num": 1, "evalue": evalue, "bit_score": bits}],
    }


def bl2seq(*entries):
    return {
        "BlastOutput2": [
            {"report": {"program": "blastn", "results": {"bl2seq": list(entries)}}},
        ]
    }


def test_parse_bl2seq_merges_entries():
    data = bl2seq(
        {"query_title": "q1 a", "query_len": 50, "hits": [hit(1, "s1", 1e-5, 40)]},
        {"query_title": "q1 a", "query_len": 50, "message": "No hits found"},
        {"query_title": "q1 a", "query_len": 50, "hits": [hit(1, "s3", 1e-20, 90)]},
    )
    query = parse_report(data).queries[0]
    assert query.id == "q1" and query.length == 50
    assert [(h.num, h.id) for h in query.hits] == [(1, "s3"), (2, "s1")]
    assert query.message == ""


def test_parse_bl2seq_without_hits():
    query = parse_report(bl2seq({"query_title": "q", "message": "No hits found"})).queries[0]
    assert query.hits == [] and query.message == "No hits found"
    assert parse_report(bl2seq()).queries[0].hits == []
