"""Result preparation and the data endpoints of the result page (spec v0.2 sections 4-5)."""

import copy
import gzip
import json
import re
import shutil
from pathlib import Path

import pytest
from django.core.checks import run_checks

from blastkit import jobs, viewdata
from blastkit.models import Job
from tests.factories import submit

JSON_DIR = Path(__file__).parent / "data" / "json"
pytestmark = pytest.mark.django_db


@pytest.fixture
def worker_backend(blastkit_settings, job_dir):
    blastkit_settings(JOB_BACKEND="worker")


def finish(job: Job, result: dict | None = None) -> Job:
    """Make *job* look finished by BLAST with the sample blastn result (or *result*)."""
    job.directory.mkdir(parents=True, exist_ok=True)
    if result is None:
        shutil.copy(JSON_DIR / "blastn.json", job.json_path)
    else:
        job.json_path.write_text(json.dumps(result), encoding="utf-8")
    job.status = Job.Status.DONE
    job.blast_version = "2.17.0+"
    job.save()
    return job


def many_hits(count: int) -> dict:
    """The sample blastn result with *count* copies of the first query's hit."""
    data = json.loads((JSON_DIR / "blastn.json").read_text())
    search = data["BlastOutput2"][0]["report"]["results"]["search"]
    hit = search["hits"][0]
    search["hits"] = []
    for num in range(1, count + 1):
        copy_ = copy.deepcopy(hit)
        copy_["num"] = num
        search["hits"].append(copy_)
    return data


@pytest.fixture
def done_job(worker_backend):
    return finish(submit())


class TestPrepare:
    def test_files(self, done_job):
        viewdata.prepare(done_job)
        directory = viewdata.view_dir(done_job)
        names = sorted(p.name for p in directory.iterdir())
        assert names == [
            "alignments-0.json",
            "alignments-0.json.gz",
            "alignments-1.json",
            "alignments-1.json.gz",
            "alignments-2.json",
            "alignments-2.json.gz",
            "alignments-3.json",
            "alignments-3.json.gz",
            "meta.json",
            "report.json",
            "report.json.gz",
        ]
        for path in directory.glob("*.gz"):
            assert gzip.decompress(path.read_bytes()) == path.with_suffix("").read_bytes()
        assert viewdata.is_current(done_job)

    def test_report_format(self, done_job):
        viewdata.prepare(done_job)
        data = json.loads(viewdata.report_path(done_job).read_text())
        assert data["format"] == viewdata.FORMAT
        assert data["job"] == str(done_job.pk)
        assert data["program"] == "blastn"
        assert data["query_type"] == "nucleotide"
        assert data["database"] == {"key": "nucl", "type": "nucleotide"}
        assert data["databases"] == [{"key": "nucl", "title": "Synthetic transcripts"}]
        assert data["queries"][0]["hits"][0]["db"] == "nucl"
        assert data["columns"] == []
        assert set(data) == {
            "columns",
            "databases",
            "format",
            "job",
            "program",
            "task",
            "query_type",
            "database",
            "queries",
        }
        first = data["queries"][0]
        assert first["index"] == 0 and first["anchor"] == "query-1"
        assert first["id"] == done_job.queries[0][0]
        hit = first["hits"][0]
        assert set(hit) == {"num", "id", "description", "length", "url", "seqid", "db", "hsps"}
        assert hit["url"] == f"/transcript/{hit['id']}/"
        hsp = hit["hsps"][0]
        assert len(hsp) == 13
        assert hsp[12] > hsp[0]  # raw score, larger than the bit score for blastn
        bit_score, evalue, identity, positive, _gaps, align_len = hsp[:6]
        assert bit_score > 0 and evalue >= 0 and 0 < identity <= align_len
        assert positive is None  # not reported by blastn
        assert data["queries"][3]["hits"] == []  # q_none

    def test_alignment_format(self, done_job):
        viewdata.prepare(done_job)
        data = json.loads(viewdata.alignments_path(done_job, 0).read_text())
        assert data["query"] == 0
        qseq, midline, hseq = data["hits"][0]["hsps"][0]
        assert len(qseq) == len(midline) == len(hseq) > 0

    def test_minus_strand_coordinates_kept(self, done_job):
        viewdata.prepare(done_job)
        data = json.loads(viewdata.report_path(done_job).read_text())
        hsps = [h for q in data["queries"] for hit in q["hits"] for h in hit["hsps"]]
        assert any(h[8] > h[9] for h in hsps)  # q_rc: hit_from > hit_to on the minus strand

    def test_too_large(self, done_job, blastkit_settings):
        blastkit_settings(MAX_RESULT_BYTES=10)
        with pytest.raises(viewdata.ResultTooLarge):
            viewdata.prepare(done_job)
        assert viewdata.ensure(done_job) is False
        assert not viewdata.view_dir(done_job).exists()

    def test_parsed_report_reused(self, done_job, monkeypatch):
        report = jobs.load_report(done_job)
        monkeypatch.setattr(jobs, "load_report", lambda job: pytest.fail("parsed again"))
        viewdata.prepare(done_job, report)
        assert viewdata.is_current(done_job)

    def test_missing_result_is_not_too_large(self, done_job):
        done_job.json_path.unlink()
        assert viewdata.is_too_large(done_job) is False

    def test_invalid_result(self, done_job):
        done_job.json_path.write_text("{not json")
        with pytest.raises(viewdata.PrepareError):
            viewdata.prepare(done_job)

    def test_atomic_write_cleans_up(self, done_job, monkeypatch):
        directory = viewdata.view_dir(done_job)
        directory.mkdir()

        def boom(src, dst):
            raise OSError("disk full")

        monkeypatch.setattr(viewdata.os, "replace", boom)
        with pytest.raises(viewdata.PrepareError):
            viewdata.prepare(done_job)
        assert list(directory.iterdir()) == []


class TestEnsure:
    def test_old_job_prepared_on_demand(self, done_job):
        assert not viewdata.view_dir(done_job).exists()  # as left by blastkit 0.1
        assert viewdata.ensure(done_job) is True
        assert viewdata.is_current(done_job)

    def test_current_files_reused(self, done_job, monkeypatch):
        viewdata.ensure(done_job)
        monkeypatch.setattr(viewdata, "prepare", lambda job: pytest.fail("prepared again"))
        assert viewdata.ensure(done_job) is True

    def test_hit_url_change_rebuilds(self, done_job, blastkit_settings, settings):
        viewdata.ensure(done_job)
        databases = copy.deepcopy(settings.BLASTKIT["DATABASES"])
        databases[0]["hit_url"] = "/other/{id}"
        blastkit_settings(DATABASES=databases)
        assert not viewdata.is_current(done_job)
        viewdata.ensure(done_job)
        hit = json.loads(viewdata.report_path(done_job).read_text())["queries"][0]["hits"][0]
        assert hit["url"] == f"/other/{hit['id']}"

    def test_callable_hit_url_signature_is_stable(self, done_job, blastkit_settings, settings):
        from tests.hit_urls import detail

        databases = copy.deepcopy(settings.BLASTKIT["DATABASES"])
        databases[0]["hit_url"] = detail
        blastkit_settings(DATABASES=databases)
        assert viewdata.signature(done_job) == viewdata.signature(done_job)
        assert viewdata._hit_url_name(detail) == "tests.hit_urls.detail"

    def test_format_change_rebuilds(self, done_job):
        viewdata.ensure(done_job)
        meta = viewdata.view_dir(done_job) / viewdata.META
        meta.write_text(json.dumps({"format": 0, "signature": viewdata.signature(done_job)}))
        assert not viewdata.is_current(done_job)

    def test_unfinished_job(self, worker_backend):
        with pytest.raises(viewdata.PrepareError):
            viewdata.ensure(submit())


class TestExecute:
    @pytest.fixture(autouse=True)
    def fake_database(self, monkeypatch):
        """BLAST+ is replaced below, so the database files need not exist."""
        from blastkit.databases import Database

        monkeypatch.setattr(Database, "exists", lambda self: True)
        monkeypatch.setattr(Database, "fingerprint", lambda self: "fp")

    def test_prepare_failure_fails_job(self, worker_backend, monkeypatch):
        def failing_prepare(job, report=None):
            raise viewdata.PrepareError("broken")

        monkeypatch.setattr(viewdata, "prepare", failing_prepare)
        monkeypatch.setattr(jobs.runner, "run_search", lambda *a, **k: _result())
        monkeypatch.setattr(jobs.runner, "format_archive", _write_sample_json)
        job = submit()
        jobs.claim(job.pk, "test")
        job = jobs.execute(job.pk)
        assert job.status == Job.Status.FAILED
        assert "could not be processed" in job.error_message
        assert "broken" in job.error_detail

    def test_too_large_result_is_done(self, worker_backend, blastkit_settings, monkeypatch):
        blastkit_settings(MAX_RESULT_BYTES=10)
        monkeypatch.setattr(jobs.runner, "run_search", lambda *a, **k: _result())
        monkeypatch.setattr(jobs.runner, "format_archive", _write_sample_json)
        job = submit()
        jobs.claim(job.pk, "test")
        job = jobs.execute(job.pk)
        assert job.status == Job.Status.DONE
        assert not viewdata.view_dir(job).exists()

    def test_view_written_when_done(self, worker_backend, monkeypatch):
        monkeypatch.setattr(jobs.runner, "run_search", lambda *a, **k: _result())
        monkeypatch.setattr(jobs.runner, "format_archive", _write_sample_json)
        job = submit()
        jobs.claim(job.pk, "test")
        job = jobs.execute(job.pk)
        assert job.status == Job.Status.DONE
        assert viewdata.is_current(job)


def _result():
    return jobs.runner.RunResult(command=[], returncode=0, stdout="", stderr="")


def _write_sample_json(archive, fmt, output, **kwargs):
    shutil.copy(JSON_DIR / "blastn.json", output)
    return _result()


class TestEndpoints:
    def url(self, job, name="report.json"):
        return f"/blast/job/{job.pk}/{name}"

    def test_report_plain(self, client, done_job):
        response = client.get(self.url(done_job))
        assert response.status_code == 200
        assert response["Content-Type"] == "application/json"
        assert "Content-Encoding" not in response
        assert response["Cache-Control"] == "private, max-age=3600"
        assert "Accept-Encoding" in response["Vary"]
        assert json.loads(response.content)["format"] == viewdata.FORMAT

    def test_report_gzip(self, client, done_job):
        response = client.get(self.url(done_job), HTTP_ACCEPT_ENCODING="br, gzip, deflate")
        assert response["Content-Encoding"] == "gzip"
        assert json.loads(gzip.decompress(response.content))["job"] == str(done_job.pk)

    @pytest.mark.parametrize(
        ("header", "expected"),
        [("gzip", True), ("GZIP;q=0.5", True), ("*", True), ("gzip;q=0", False), ("br", False)],
    )
    def test_accepts_gzip(self, rf, header, expected):
        from blastkit.views import _accepts_gzip

        assert _accepts_gzip(rf.get("/", HTTP_ACCEPT_ENCODING=header)) is expected

    def test_missing_job(self, client, worker_backend):
        response = client.get("/blast/job/00000000-0000-4000-8000-000000000000/report.json")
        assert response.status_code == 404
        assert response.json()["code"] == "not_found"

    def test_not_ready(self, client, worker_backend):
        response = client.get(self.url(submit()))
        assert response.status_code == 409
        assert response.json()["code"] == "not_ready"

    def test_too_large(self, client, done_job, blastkit_settings):
        blastkit_settings(MAX_RESULT_BYTES=10)
        response = client.get(self.url(done_job))
        assert response.status_code == 409
        assert response.json()["code"] == "too_large"

    def test_broken_result(self, client, done_job):
        done_job.json_path.write_text("{not json")
        response = client.get(self.url(done_job))
        assert response.status_code == 500
        assert response.json()["code"] == "error"

    def test_post_not_allowed(self, client, done_job):
        assert client.post(self.url(done_job)).status_code == 405

    def test_alignments_whole_query(self, client, done_job):
        response = client.get(self.url(done_job, "alignments/0.json"))
        assert response.status_code == 200
        assert response.json()["query"] == 0

    def test_alignments_not_ready(self, client, worker_backend):
        response = client.get(self.url(submit(), "alignments/0.json"))
        assert response.status_code == 409

    def test_alignments_unknown_query(self, client, done_job):
        response = client.get(self.url(done_job, "alignments/4.json"))
        assert response.status_code == 404

    def test_alignments_range(self, client, worker_backend):
        job = finish(submit(), many_hits(300))
        data = client.get(self.url(job, "alignments/0.json") + "?from=101&to=150").json()
        assert [h["num"] for h in data["hits"]] == list(range(101, 151))
        data = client.get(self.url(job, "alignments/0.json") + "?from=250").json()
        assert data["hits"][0]["num"] == 250 and len(data["hits"]) == 51
        data = client.get(self.url(job, "alignments/0.json") + "?to=3").json()
        assert [h["num"] for h in data["hits"]] == [1, 2, 3]

    @pytest.mark.parametrize("query", ["?from=1&to=201", "?from=5&to=4", "?from=x", "?to=-1"])
    def test_alignments_bad_range(self, client, done_job, query):
        response = client.get(self.url(done_job, "alignments/0.json") + query)
        assert response.status_code == 400
        assert response.json()["code"] == "bad_request"


class TestResultPage:
    def test_page_data(self, client, done_job):
        html = client.get(f"/blast/job/{done_job.pk}/").content.decode()
        pattern = r'<script id="bk-result-data" type="application/json">(.*?)</script>'
        match = re.search(pattern, html)
        data = json.loads(match.group(1))
        assert data["report"] == f"/blast/job/{done_job.pk}/report.json"
        assert data["alignments"] == f"/blast/job/{done_job.pk}/alignments/{{query}}.json"
        assert data["database"] == {"key": "nucl", "title": "Synthetic transcripts"}
        assert data["limits"]["table_rows"] == 50 and data["limits"]["overview_hits"] == 100
        assert data["program"] == "blastn" and data["job"] == str(done_job.pk)
        assert [10, "10"] in data["evalue_choices"] and [0.001, "0.001"] in data["evalue_choices"]

    def test_server_rendering_limits(self, client, worker_backend, blastkit_settings):
        blastkit_settings(RESULT_TABLE_ROWS=20, RESULT_ALIGNMENTS=3)
        job = finish(submit(), many_hits(60))
        html = client.get(f"/blast/job/{job.pk}/").content.decode()
        assert html.count('href="#query-1-hit-') == 20
        assert html.count('id="query-1-hit-') == 3
        assert "Showing the first 20 of 60 hits." in html
        assert "Alignments of the first 3 of 60 hits are shown." in html

    def test_no_notes_when_everything_fits(self, client, done_job):
        html = client.get(f"/blast/job/{done_job.pk}/").content.decode()
        assert "bk-more-hits" not in html and "bk-more-alignments" not in html

    def test_too_large_page(self, client, done_job, blastkit_settings):
        blastkit_settings(MAX_RESULT_BYTES=10)
        html = client.get(f"/blast/job/{done_job.pk}/").content.decode()
        assert "This result is too large to display" in html
        assert f"/blast/job/{done_job.pk}/download/tsv/" in html
        assert "bk-result-data" not in html and "query-1" not in html

    def test_prepare_error_still_renders(self, client, done_job, monkeypatch):
        def broken(job):
            raise viewdata.PrepareError("disk full")

        monkeypatch.setattr(viewdata, "ensure", broken)
        response = client.get(f"/blast/job/{done_job.pk}/")
        assert response.status_code == 200
        html = response.content.decode()
        assert 'id="query-1"' in html and "bk-result-data" not in html


class TestLayout:
    """The 0.2 result page layout (spec v0.2 sections 2, 3 and 6)."""

    def test_sidebar_and_sections(self, client, done_job):
        html = client.get(f"/blast/job/{done_job.pk}/").content.decode()
        assert "data-bk-result" in html and "data-bk-sidebar" in html
        for index in range(4):
            assert f'data-bk-query="{index}"' in html
            assert f'data-bk-query-section="{index}"' in html
        sidebar = html.split("data-bk-sidebar")[1].split("</aside>")[0]
        for fmt in ("tsv", "xml", "txt", "json"):
            assert f"/blast/job/{done_job.pk}/download/{fmt}/" in sidebar
        # Three queries with hits have both parts; the fourth has none.
        assert html.count('data-bk-section="hits"') == 3
        assert html.count('data-bk-section="alignments"') == 3
        assert "bk-no-hits" in sidebar
        assert "· 1 hit</small>" in html and "· 0 hits</small>" in html

    def test_share_link_and_submitted(self, client, done_job):
        html = client.get(f"/blast/job/{done_job.pk}/").content.decode()
        assert f'data-bk-url="http://testserver/blast/job/{done_job.pk}/"' in html
        assert "Anyone with this link can view the results until" in html
        assert "Submitted:" in html
        assert "data-bk-load-error" in html

    def test_script_hooks(self, client, done_job):
        """Elements the M3 scripts attach to (spec v0.2 sections 6, 8, 10)."""
        html = client.get(f"/blast/job/{done_job.pk}/").content.decode()
        assert html.count("data-bk-table") == 3 and html.count("data-bk-alignments") == 3
        # The graphic summary is shown by the scripts only (hidden without JavaScript).
        assert html.count('data-bk-section="overview" hidden') == 3
        assert html.count("data-bk-overview") == 3
        # Length distributions (closed by default) and the report statistics.
        assert html.count('<details class="bk-part" data-bk-section="lengths" hidden>') == 3
        assert html.count('data-bk-section="statistics" hidden') == 1
        # The chord diagram (closed by default, 0.2.1).
        assert html.count('<details class="bk-part" data-bk-section="chord" hidden>') == 1
        assert "data-bk-chord" in html
        assert "data-bk-selection " in html and "data-bk-display " in html
        assert "Select hits in the table or the alignments to download them." in html
        assert "data-bk-color-toggle checked" in html

    def test_server_notes_mention_javascript(self, client, worker_backend, blastkit_settings):
        blastkit_settings(RESULT_TABLE_ROWS=20, RESULT_ALIGNMENTS=3)
        job = finish(submit(), many_hits(60))
        html = client.get(f"/blast/job/{job.pk}/").content.decode()
        assert html.count("data-bk-server-note") == 2
        assert "Download the hit table or enable JavaScript to see all of them." in html

    def test_query_filter_for_many_queries(self, client, worker_backend):
        text = "".join(f">q{i}\nACGTACGTACGTACGTACGT\n" for i in range(9))
        job = finish(submit(query=text), _empty_result([f"q{i}" for i in range(9)]))
        html = client.get(f"/blast/job/{job.pk}/").content.decode()
        assert "data-bk-query-filter" in html and "bk-query-list-long" in html


def _empty_result(ids):
    data = json.loads((JSON_DIR / "blastn.json").read_text())
    template = data["BlastOutput2"][3]  # the query without hits
    data["BlastOutput2"] = []
    for query_id in ids:
        report = copy.deepcopy(template)
        search = report["report"]["results"]["search"]
        search["query_title"] = query_id
        search["query_len"] = 20
        data["BlastOutput2"].append(report)
    return data


class TestChecks:
    @pytest.mark.parametrize("value", [0, -1, 1.5, "10", True, None])
    def test_invalid_numbers(self, blastkit_settings, value):
        blastkit_settings(RESULT_TABLE_ROWS=value)
        errors = [m for m in run_checks() if m.id == "blastkit.E008"]
        assert len(errors) == 1 and "RESULT_TABLE_ROWS" in errors[0].msg

    def test_defaults_valid(self):
        assert not [m for m in run_checks() if m.id == "blastkit.E008"]


def test_js_alignment_fixtures_are_current():
    """tests/js/fixtures/alignments.json matches the server's layout (regenerate if not)."""
    from tests import js_fixtures

    assert js_fixtures.FIXTURE.read_text() == js_fixtures.render(), (
        "Run: uv run python -m tests.js_fixtures"
    )
