"""Extra hit columns and links from a hit_annotator (spec v0.3 section 8)."""

import json
import logging
import math
import shutil
import time
from pathlib import Path

import pytest
from django.core.management import call_command

from blastkit import annotate, checks, jobs, viewdata
from blastkit.models import Job
from blastkit.results import Hit, Hsp, QueryResult, Report
from tests import annotators
from tests.factories import submit
from tests.test_multidb import form_data as multi_form_data

JSON_DIR = Path(__file__).parent / "data" / "json"
pytestmark = pytest.mark.django_db


@pytest.fixture
def use_annotator(blastkit_settings, settings, job_dir):
    """Set the hit_annotator of databases: use_annotator(nucl="tests.annotators.genes")."""

    def update(backend="worker", **annotators_by_key):
        databases = [
            {**db, "hit_annotator": annotators_by_key[db["key"]]}
            if db["key"] in annotators_by_key
            else db
            for db in settings.BLASTKIT["DATABASES"]
        ]
        blastkit_settings(DATABASES=databases, JOB_BACKEND=backend)

    return update


@pytest.fixture
def done_job(blastkit_settings, job_dir):
    blastkit_settings(JOB_BACKEND="worker")
    job = submit()
    job.directory.mkdir(parents=True, exist_ok=True)
    shutil.copy(JSON_DIR / "blastn.json", job.json_path)
    job.status = Job.Status.DONE
    job.blast_version = "2.17.0+"
    job.save()
    return job


def report_data(job):
    return json.loads(viewdata.report_path(job).read_text())


def hits_by_id(data):
    return {hit["id"]: hit for query in data["queries"] for hit in query["hits"]}


# -- the view data ---------------------------------------------------------------------


def test_report_data(done_job, use_annotator):
    use_annotator(nucl="tests.annotators.genes")
    annotators.CALLS.clear()
    viewdata.prepare(done_job)
    assert annotators.CALLS == [("nucl", ["0.1", "1.1", "2.1"])]
    data = report_data(done_job)
    assert data["columns"] == [
        {"key": "gene", "label": "Gene", "type": "text"},
        {"key": "expr", "label": "Expression", "type": "number"},
        {"key": "site", "label": "Site", "type": "link"},
    ]
    hits = hits_by_id(data)
    assert hits["seq03"]["extra"] == {
        "gene": "<b>seq03</b>",
        "expr": hits["seq03"]["length"] / 8,
        "site": {"text": "seq03 page", "url": "https://example.org/seq03"},
    }
    assert hits["seq03"]["links"] == [
        [{"text": "Browser", "url": "https://genome.example.org/?loc=seq03:31..330&strand=+"}]
    ]
    # Minus strand: start and end in sequence order
    assert hits["seq12"]["links"][0][0]["url"].endswith("loc=seq12:1..300&strand=-")
    stored = annotate.stored(viewdata.view_dir(done_job))
    assert stored["columns"] == data["columns"]
    assert stored["hits"]["0.1"]["extra"]["gene"] == "<b>seq03</b>"
    assert stored["table"]["q_exact\tnucl\tseq03"] == [
        "<b>seq03</b>",
        annotate.format_number(hits["seq03"]["length"] / 8),
        "https://example.org/seq03",
    ]


def test_without_annotator(done_job):
    viewdata.prepare(done_job)
    assert report_data(done_job)["columns"] == []
    assert "extra" not in hits_by_id(report_data(done_job))["seq03"]
    assert annotate.stored(viewdata.view_dir(done_job)) is None


def test_signature_and_stale_file(done_job, use_annotator):
    viewdata.prepare(done_job)
    use_annotator(nucl="tests.annotators.genes")
    assert not viewdata.is_current(done_job)  # a new annotator rebuilds old results
    assert viewdata.ensure(done_job)
    assert (viewdata.view_dir(done_job) / annotate.ANNOTATIONS).is_file()
    use_annotator(nucl="tests.annotators.nothing")
    assert viewdata.ensure(done_job)
    assert not (viewdata.view_dir(done_job) / annotate.ANNOTATIONS).exists()
    assert report_data(done_job)["columns"] == []


def test_dict_result_is_checked(done_job, use_annotator):
    use_annotator(nucl="tests.annotators.as_dict")
    viewdata.prepare(done_job)
    data = report_data(done_job)
    assert data["columns"] == [
        {"key": "gene", "label": "Gene", "type": "text"},
        {"key": "site", "label": "site", "type": "link"},
    ]
    hit = hits_by_id(data)["seq03"]
    assert hit["extra"] == {"gene": "SEQ03"}  # the javascript: link is dropped
    assert hit["links"] == [[{"text": "/local/", "url": "/local/"}]]


def test_values_by_ref(done_job, use_annotator):
    use_annotator(nucl="tests.annotators.by_ref")
    viewdata.prepare(done_job)
    hits = hits_by_id(report_data(done_job))
    assert hits["seq03"]["extra"] == {"where": "by ref"}  # query 0
    assert hits["seq07"]["extra"] == {"where": "by id"}


def test_links_only(done_job, use_annotator):
    use_annotator(nucl="tests.annotators.links_only")
    viewdata.prepare(done_job)
    hit = hits_by_id(report_data(done_job))["seq03"]
    assert "extra" not in hit
    assert hit["links"] == [[{"text": "L", "url": "/l"}]]
    assert annotate.stored(viewdata.view_dir(done_job))["table"] == {}


def test_no_hits(done_job, use_annotator):
    data = json.loads(done_job.json_path.read_text())
    for output in data["BlastOutput2"]:
        output["report"]["results"]["search"]["hits"] = []
    done_job.json_path.write_text(json.dumps(data))
    use_annotator(nucl="tests.annotators.genes")
    annotators.CALLS.clear()
    viewdata.prepare(done_job)
    assert annotators.CALLS == []


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("tests.annotators.broken", "RuntimeError('boom')"),
        ("tests.annotators.missing", "Cannot import hit_annotator"),
        ("tests.broken_import.annotate", "broken at import"),
        ("tests.annotators.nothing", None),
    ],
)
def test_failures_leave_no_columns(done_job, use_annotator, caplog, client, name, message):
    use_annotator(nucl=name)
    with caplog.at_level(logging.WARNING, logger="blastkit"):
        viewdata.prepare(done_job)
    assert report_data(done_job)["columns"] == []
    if message:
        assert message in caplog.text
    assert client.get(f"/blast/job/{done_job.pk}/").status_code == 200


def test_timeout(done_job, use_annotator, blastkit_settings, caplog):
    use_annotator(nucl="tests.annotators.slow")
    blastkit_settings(ANNOTATOR_TIMEOUT=1)
    started = time.monotonic()
    with caplog.at_level(logging.WARNING, logger="blastkit"):
        viewdata.prepare(done_job)
    assert time.monotonic() - started < 2.5
    assert report_data(done_job)["columns"] == []
    assert "no answer after 1 seconds" in caplog.text


def test_max_extra_columns(done_job, use_annotator, blastkit_settings, caplog):
    use_annotator(nucl="tests.annotators.genes")
    blastkit_settings(MAX_EXTRA_COLUMNS=2)
    with caplog.at_level(logging.WARNING, logger="blastkit"):
        viewdata.prepare(done_job)
    data = report_data(done_job)
    assert [c["key"] for c in data["columns"]] == ["gene", "expr"]
    assert set(hits_by_id(data)["seq03"]["extra"]) == {"gene", "expr"}
    assert "MAX_EXTRA_COLUMNS" in caplog.text


# -- the result page and downloads -----------------------------------------------------


def test_result_page(done_job, use_annotator, client):
    use_annotator(nucl="tests.annotators.genes")
    html = client.get(f"/blast/job/{done_job.pk}/").content.decode()
    assert '<th scope="col">Gene</th>' in html
    assert '<th scope="col" class="text-end">Expression</th>' in html
    # escaped, one line with the full text as a tooltip
    escaped = "&lt;b&gt;seq03&lt;/b&gt;"
    assert f'<td class="bk-extra" title="{escaped}">{escaped}</td>' in html
    assert (
        '<a href="https://example.org/seq03" target="_blank" rel="noopener">seq03 page</a>' in html
    )
    assert '<span class="text-body-secondary">Gene:</span> &lt;b&gt;seq03&lt;/b&gt;' in html
    assert (
        '<li class="list-inline-item bk-hsp-link"><a href="https://genome.example.org/'
        '?loc=seq03:31..330&amp;strand=+" target="_blank" rel="noopener">Browser</a></li>'
    ) in html


def test_result_page_without_columns(done_job, client):
    html = client.get(f"/blast/job/{done_job.pk}/").content.decode()
    assert "bk-hit-extra" not in html
    assert "bk-hsp-link" not in html


def test_full_table(done_job, use_annotator):
    use_annotator(nucl="tests.annotators.genes")
    viewdata.prepare(done_job)
    header = "\t".join(jobs.runner.FULL_TABLE_COLUMNS)
    width = len(jobs.runner.FULL_TABLE_COLUMNS)

    def row(query, subject):
        fields = ["x"] * width
        fields[0], fields[2] = query, subject
        return "\t".join(fields)

    source = done_job.output_path("full.tsv")
    rows = [row("q_exact", "seq03"), row("q_rc", "seq12"), row("q_rc", "other"), "short"]
    source.write_text("\n".join([header, *rows]) + "\n")
    # A database key (?db=) means nothing for one database and cannot change the table
    path = jobs.output_file(done_job, "tsv-full", "bogus")
    assert path.name == "result.full.annotated.tsv"
    lines = path.read_text().splitlines()
    assert lines[0] == header + "\tgene\texpr\tsite"
    assert lines[1].endswith(
        "\t<b>seq03</b>\t" + lines[1].split("\t")[-2] + "\thttps://example.org/seq03"
    )
    assert lines[2].split("\t")[-3:][0] == "<b>seq12</b>"
    assert lines[3] == row("q_rc", "other") + "\t\t\t"
    assert lines[4] == "short"
    # Cached until the annotations change
    assert jobs.output_file(done_job, "tsv-full") == path
    # The short table is not changed
    (done_job.output_path("tsv")).write_text("a\tb\n")
    assert jobs.output_file(done_job, "tsv").name == "result.tsv"


def test_full_table_without_columns(done_job):
    done_job.output_path("full.tsv").write_text("header\n")
    assert jobs.output_file(done_job, "tsv-full").name == "result.full.tsv"


@pytest.mark.blast
def test_search_and_download(client, use_annotator):
    use_annotator(backend="inline", nucl="tests.annotators.genes")
    response = client.post(
        "/blast/",
        {
            "sequence": (Path(__file__).parent / "data" / "query_nucl.fa").read_text(),
            "database": "nucl",
            "evalue": "0.001",
            "max_target_seqs": "50",
            "preset": "normal",
            "low_complexity": "on",
        },
    )
    assert response.status_code == 302
    job = Job.objects.get()
    assert job.status == Job.Status.DONE, job.error_detail
    response = client.get(f"/blast/job/{job.pk}/download/tsv-full/")
    text = b"".join(response.streaming_content).decode()
    lines = text.splitlines()
    assert lines[0].endswith("\tgene\texpr\tsite")
    seq03 = next(line for line in lines if "\tseq03\t" in line)
    assert seq03.endswith("\thttps://example.org/seq03")


@pytest.mark.blast
def test_several_databases(client, use_annotator):
    use_annotator(backend="inline", nucl="tests.annotators.genes", dup="tests.annotators.as_dict")
    annotators.CALLS.clear()
    response = client.post("/blast/", multi_form_data())
    assert response.status_code == 302
    job = Job.objects.get()
    assert job.status == Job.Status.DONE, job.error_detail
    assert [key for key, _refs in annotators.CALLS] == ["nucl"]  # dup goes to as_dict
    data = report_data(job)
    assert [c["key"] for c in data["columns"]] == ["gene", "expr", "site"]
    dup_hits = [hit for q in data["queries"] for hit in q["hits"] if hit["db"] == "dup"]
    nucl_hits = [hit for q in data["queries"] for hit in q["hits"] if hit["db"] == "nucl"]
    assert dup_hits and nucl_hits
    assert all(hit["extra"]["gene"] == hit["id"].upper() for hit in dup_hits)
    assert all(hit["extra"]["gene"] == f"<b>{hit['id']}</b>" for hit in nucl_hits)
    response = client.get(f"/blast/job/{job.pk}/download/tsv-full/")
    lines = b"".join(response.streaming_content).decode().splitlines()
    assert lines[0].endswith("\tdatabase\tgene\texpr\tsite")
    dup_rows = [line.split("\t") for line in lines[1:] if line.split("\t")[-4] == "dup"]
    assert dup_rows and all(row[-3] == row[2].upper() for row in dup_rows)
    # One database's full table gets the columns too
    response = client.get(f"/blast/job/{job.pk}/download/tsv-full/", {"db": "dup"})
    lines = b"".join(response.streaming_content).decode().splitlines()
    assert lines[0].endswith("\tpositive\tgene\texpr\tsite")
    assert all(line.split("\t")[-3] == line.split("\t")[2].upper() for line in lines[1:])


@pytest.mark.blast
def test_same_key_other_type(client, use_annotator):
    """The first database's column type wins; a link in a text column shows its text."""
    use_annotator(
        backend="inline", nucl="tests.annotators.genes", dup="tests.annotators.gene_links"
    )
    client.post("/blast/", multi_form_data())
    job = Job.objects.get()
    assert job.status == Job.Status.DONE, job.error_detail
    data = report_data(job)
    assert data["columns"][0] == {"key": "gene", "label": "Gene", "type": "text"}
    dup_hits = [hit for q in data["queries"] for hit in q["hits"] if hit["db"] == "dup"]
    assert dup_hits and all(hit["extra"]["gene"] == hit["id"].upper() for hit in dup_hits)
    response = client.get(f"/blast/job/{job.pk}/download/tsv-full/")
    text = b"".join(response.streaming_content).decode()
    assert "{" not in text


# -- the cleanup command and the system check ------------------------------------------


def test_refresh_views(done_job, use_annotator, capsys):
    viewdata.prepare(done_job)
    use_annotator(nucl="tests.annotators.genes")
    call_command("blastkit_cleanup", "--refresh-views", "--dry-run")
    assert "Would rebuild the result page data of 1 job(s)." in capsys.readouterr().out
    assert report_data(done_job)["columns"] == []
    call_command("blastkit_cleanup", "--refresh-views")
    assert "Rebuilt the result page data of 1 job(s)." in capsys.readouterr().out
    assert len(report_data(done_job)["columns"]) == 3


def test_refresh_views_failures(done_job, blastkit_settings, capsys):
    done_job.json_path.write_text("not json")
    call_command("blastkit_cleanup", "--refresh-views")
    captured = capsys.readouterr()
    assert "Rebuilt the result page data of 0 job(s); 1 failed." in captured.out
    assert f"Job {done_job.pk}:" in captured.err
    blastkit_settings(MAX_RESULT_BYTES=1)
    call_command("blastkit_cleanup", "--refresh-views")
    assert "of 0 job(s)." in capsys.readouterr().out


def test_check(blastkit_settings, tmp_path):
    (tmp_path / "x.nin").write_text("")
    base = {"key": "a", "title": "A", "path": tmp_path / "x", "type": "nucleotide"}
    blastkit_settings(DATABASES=[{**base, "hit_annotator": "tests.annotators.nope"}])
    messages = checks.check_databases()
    assert [m.id for m in messages] == ["blastkit.W003"]
    assert "hit_annotator of database 'a'" in messages[0].msg
    blastkit_settings(DATABASES=[{**base, "hit_annotator": "tests.broken_import.annotate"}])
    assert [m.id for m in checks.check_databases()] == ["blastkit.W003"]
    blastkit_settings(DATABASES=[{**base, "hit_annotator": 42}])
    assert [m.id for m in checks.check_databases()] == ["blastkit.W003"]
    blastkit_settings(DATABASES=[{**base, "hit_annotator": annotators.genes}])
    assert checks.check_databases() == []


# -- the pieces --------------------------------------------------------------------------


def make_hit(num=1, hsps=None, raw_id="seq01", title="seq01 something"):
    return Hit(
        num=num,
        id=raw_id,
        raw_id=raw_id,
        accession=raw_id,
        title=title,
        length=100,
        hsps=hsps or [],
    )


def make_hsp(hit_from=1, hit_to=50, **values):
    fields = dict(
        num=1,
        bit_score=50.0,
        score=40,
        evalue=1e-10,
        identity=50,
        align_len=50,
        gaps=0,
        query_from=1,
        query_to=50,
        hit_from=hit_from,
        hit_to=hit_to,
        qseq="",
        hseq="",
        midline="",
    )
    fields.update(values)
    return Hsp(**fields)


def test_hit_info_strands():
    hit = make_hit(
        hsps=[
            make_hsp(hit_strand="Plus"),
            make_hsp(60, 20, hit_strand="Minus"),
            make_hsp(hit_frame=-2),
            make_hsp(hit_frame=1),
            make_hsp(90, 80),
        ]
    )
    info = annotate.hit_info(hit, 2, "q1", nucleotide=True)
    assert info.ref == "2.1"
    assert info.query_id == "q1"
    assert [h.strand for h in info.hsps] == ["+", "-", "-", "+", "-"]
    assert (info.hsps[1].hit_start, info.hsps[1].hit_end) == (20, 60)
    protein = annotate.hit_info(hit, 0, "q1", nucleotide=False)
    assert {h.strand for h in protein.hsps} == {""}


def test_get_annotator():
    assert annotate.get_annotator(None) is None
    assert annotate.get_annotator(annotators.genes) is annotators.genes
    assert annotate.get_annotator("tests.annotators.genes") is annotators.genes
    with pytest.raises(ImportError):
        annotate.get_annotator(42)
    with pytest.raises(ImportError):
        annotate.get_annotator("tests.annotators.nope")
    assert annotate.annotator_name(None) == ""
    assert annotate.annotator_name(annotators.genes) == "tests.annotators.genes"
    assert annotate.annotator_name("a.b") == "a.b"


@pytest.mark.parametrize(
    ("kind", "value", "expected"),
    [
        ("number", 3, 3),
        ("number", 2.5, 2.5),
        ("number", True, None),
        ("number", math.nan, None),
        ("number", math.inf, None),
        ("number", "3", None),
        ("text", 3, "3"),
        ("text", "", None),
        ("text", "x" * 600, "x" * annotate.MAX_TEXT),
        ("text", None, None),
        # a link value in a text column (the key was declared as text by another database)
        ("text", {"text": "oip5-as1", "url": "https://x.org/g"}, "oip5-as1"),
        ("text", {"url": "https://x.org/g"}, "https://x.org/g"),
        ("text", {"text": "x", "url": "javascript:alert(1)"}, None),
        ("text", {"other": 1}, None),
        ("text", ["a", "b"], None),
        ("link", "https://x.org", None),
        ("link", {"url": "https://x.org"}, {"text": "https://x.org", "url": "https://x.org"}),
        ("link", {"url": " /a ", "text": 5}, {"text": "5", "url": "/a"}),
        ("link", {"url": "javascript:alert(1)", "text": "x"}, None),
        ("link", {"url": "data:text/html,x"}, None),
        ("link", {"url": "\x01javascript:alert(1)"}, None),
        ("link", {"url": "/a\tb"}, None),
        ("link", {"url": "http://[bad"}, None),
        ("link", {"url": ""}, None),
        ("link", {"text": "x"}, None),
    ],
)
def test_clean_value(kind, value, expected):
    assert annotate.clean_value(kind, value) == expected


def test_clean_columns(caplog):
    columns = [
        {"key": "a"},
        {"key": "a", "label": "Again"},
        {"key": "bad key"},
        {"key": "b", "type": "date"},
        "not a dict",
        {"key": 5},
        {"key": "c", "label": "C", "type": "number"},
    ]
    with caplog.at_level(logging.WARNING, logger="blastkit"):
        cleaned = annotate.clean_columns(columns, "db")
    assert cleaned == [
        {"key": "a", "label": "a", "type": "text"},
        {"key": "c", "label": "C", "type": "number"},
    ]
    assert "unknown column type 'date'" in caplog.text
    assert annotate.clean_columns("nope", "db") == []


def test_hsp_links_cleaned():
    link = {"text": "L", "url": "/x"}
    assert annotate._clean_hsp_links(None, 2) is None
    assert annotate._clean_hsp_links([[], []], 2) is None
    assert annotate._clean_hsp_links([[link] * 7], 2) == [[link] * annotate.MAX_HSP_LINKS, []]
    assert annotate._clean_hsp_links([[link], [link], [link]], 2) == [[link], [link]]
    assert annotate._clean_hsp_links(["nope", [{"url": "javascript:x"}, link]], 2) == [[], [link]]


def test_format_number():
    assert annotate.format_number(3) == "3"
    assert annotate.format_number(3.0) == "3"
    assert annotate.format_number(12.5) == "12.5"
    assert annotate.format_number(1 / 3) == "0.333333"
    assert annotate.format_number(1.2345e-5) == "1.2345e-05"
    assert annotate.format_number(1e20) == "1e+20"


def test_table_value_and_cell():
    text = {"key": "t", "label": "T", "type": "text"}
    number = {"key": "n", "label": "N", "type": "number"}
    link = {"key": "l", "label": "L", "type": "link"}
    assert annotate.table_value(text, "a\tb\nc") == "a b c"
    assert annotate.table_value(number, 2.5) == "2.5"
    assert annotate.table_value(link, {"text": "x", "url": "/u"}) == "/u"
    assert annotate.table_value(text, None) == ""
    assert annotate.cell(link, None) == {"type": "link", "label": "L", "text": "", "url": None}
    assert annotate.cell(number, 4)["text"] == "4"


def test_apply():
    hit = make_hit(hsps=[make_hsp(), make_hsp()])
    report = Report(program="blastn", version="", reference="", params={})
    report.queries.append(QueryResult(index=1, id="q", description="", length=50, hits=[hit]))
    assert annotate.apply(report, None) == []
    assert hit.extra_cells == []
    columns = [{"key": "gene", "label": "Gene", "type": "text"}]
    data = {
        "columns": columns,
        "hits": {"0.1": {"extra": {"gene": "g"}, "links": [[{"text": "L", "url": "/l"}]]}},
    }
    assert annotate.apply(report, data) == columns
    assert hit.extra_cells == [{"type": "text", "label": "Gene", "text": "g", "url": None}]
    assert hit.hsps[0].links == [{"text": "L", "url": "/l"}]
    assert hit.hsps[1].links == []


def test_table_seqid():
    assert annotate.table_seqid(make_hit(raw_id="ref|XM_1.1|")) == "ref|XM_1.1|"
    local = make_hit(raw_id="gnl|BL_ORD_ID|5", title="gene5 x")
    local.id = "gene5"
    assert annotate.table_seqid(local) == "gene5"


def test_subject_search_is_not_annotated(done_job, use_annotator):
    use_annotator(nucl="tests.annotators.genes")
    done_job.subject_count = 2
    report = jobs.load_report(done_job)
    assert not annotate.annotate_report(done_job, report)
