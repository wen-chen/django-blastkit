import html
import json
import re
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from blastkit import views
from blastkit.models import Job
from tests.factories import submit

DATA = Path(__file__).parent / "data"
pytestmark = pytest.mark.django_db

SEARCH = "/blast/"


def post(client, **data):
    payload = {
        "sequence": (DATA / "query_nucl.fa").read_text(),
        "database": "nucl",
        "program": "",
        "task": "",
        "evalue": "0.001",
        "max_target_seqs": "50",
        "preset": "normal",
        "word_size": "",
        "matrix": "",
        "low_complexity": "on",
    }
    payload.update(data)
    return client.post(SEARCH, {k: v for k, v in payload.items() if v is not None})


@pytest.fixture
def worker_backend(blastkit_settings, job_dir):
    blastkit_settings(JOB_BACKEND="worker")


class TestSearchPage:
    def test_get(self, client):
        response = client.get(SEARCH)
        assert response.status_code == 200
        html = response.content.decode()
        assert "<title>BLAST search</title>" in html
        assert "blastkit/vendor/bootstrap.min.css" in html
        assert html.count("blastkit/blastkit.js") == 1  # assets only once
        assert 'id="bk-page-data"' in html
        assert '<option value="nucl" selected>Synthetic transcripts</option>' in html
        data = json.loads(re.search(r'id="bk-page-data"[^>]*>(.*?)</script>', html, re.S).group(1))
        assert data["databases"]["nucl"]["example"].startswith(">q_exact")
        assert data["databases"]["dup"]["example"] == ""
        assert data["programs"]["blastn"]["tasks"][0]["name"] == "megablast"

    def test_default_shell_follows_system_theme(self, client):
        html = client.get(SEARCH).content.decode()
        assert 'data-bk-theme="auto">' in html
        assert '<meta name="color-scheme" content="light dark">' in html

    def test_url_names(self):
        assert reverse("blastkit:search") == SEARCH
        job_id = uuid.uuid4()
        assert reverse("blastkit:job_status", args=[job_id]) == f"/blast/job/{job_id}/status.json"
        assert reverse("blastkit:download", args=[job_id, "tsv"]).endswith("/download/tsv/")

    def test_method_not_allowed(self, client):
        assert client.put(SEARCH).status_code == 405

    def test_csrf_required(self, worker_backend):
        client = Client(enforce_csrf_checks=True)
        assert post(client).status_code == 403
        assert Job.objects.count() == 0


class TestEditSearch:
    def edit(self, client, job_id):
        return client.get(SEARCH, {"job": str(job_id)}).content.decode()

    def test_prefilled_from_job(self, client, worker_backend):
        post(
            client,
            sequence=">q1 first\nACGTACGTACGTACGTACGTAAAA\n",
            task="blastn",
            evalue="10",
            max_target_seqs="100",
            word_size="7",
            low_complexity=None,
        )
        job = Job.objects.get()
        html = self.edit(client, job.pk)
        assert "Editing the search from" in html
        assert "&gt;q1 first\nACGTACGTACGTACGTACGTAAAA" in html
        assert '<option value="blastn" selected>blastn</option>' in html
        for name, value in [("task", "blastn"), ("evalue", "10"), ("max_target_seqs", "100")]:
            selected = rf'<select name="{name}"[^>]*>.*?<option value="{value}" selected>'
            assert re.search(selected, html, re.S), name
        assert 'name="word_size" value="7"' in html
        assert not re.search(r'name="low_complexity"[^>]*checked', html)
        assert '<details class="bk-advanced mt-3 mb-3" open>' in html

    def test_program_default_low_complexity(self, client, worker_backend):
        post(client)
        job = Job.objects.get()
        job.parameters = {**job.parameters, "low_complexity": None}
        job.save()
        assert re.search(r'name="low_complexity"[^>]*checked', self.edit(client, job.pk))

    def test_resubmit_with_changed_evalue(self, client, worker_backend):
        post(client, evalue="10")
        job = Job.objects.get()
        page = self.edit(client, job.pk)
        textarea = r'<textarea name="sequence"[^>]*>\n?(.*?)</textarea>'
        sequence = re.search(textarea, page, re.S).group(1)
        response = post(client, sequence=html.unescape(sequence), evalue="0.001")
        assert response.status_code == 302
        new = Job.objects.exclude(pk=job.pk).get()
        assert new.parameters["evalue"] == 0.001
        assert new.query_path.read_text() == job.query_path.read_text()

    @pytest.mark.parametrize("value", ["not-a-uuid", str(uuid.uuid4())])
    def test_missing_job(self, client, value):
        html = client.get(SEARCH, {"job": value}).content.decode()
        assert "The search to edit does not exist or has expired." in html
        assert "Editing the search" not in html

    def test_expired_job(self, client, worker_backend):
        post(client)
        Job.objects.update(created_at=timezone.now() - timedelta(days=365))
        html = self.edit(client, Job.objects.get().pk)
        assert "does not exist or has expired" in html

    def test_database_removed(self, client, worker_backend):
        post(client)
        Job.objects.update(database_key="gone", database_keys=["gone"])
        html = self.edit(client, Job.objects.get().pk)
        assert "Its database is no longer available" in html

    def test_no_notice_without_parameter(self, client):
        html = client.get(SEARCH).content.decode()
        assert "Editing the search" not in html and "does not exist" not in html
        assert 'class="bk-submit-bar"' in html
        assert "data-bk-load-file hidden" in html  # shown by the script
        data = json.loads(re.search(r'id="bk-page-data"[^>]*>(.*?)</script>', html, re.S).group(1))
        assert data["max_file_bytes"] == 2 * 1_000_000 + 100_000

    def test_edit_links(self, client, worker_backend):
        post(client)
        job = Job.objects.get()
        html = client.get(f"/blast/job/{job.pk}/").content.decode()
        assert f'href="/blast/?job={job.pk}">Edit search</a>' in html


class TestSubmit:
    def test_redirects_to_job(self, client, worker_backend):
        response = post(client)
        job = Job.objects.get()
        assert response.status_code == 302
        assert response["Location"] == f"/blast/job/{job.pk}/"
        assert job.program == "blastn"  # chosen automatically
        assert job.status == Job.Status.QUEUED

    def test_sequence_error_shown(self, client, worker_backend):
        response = post(client, sequence=">a\nACGTACGTACGTEEEE1")
        assert response.status_code == 200
        assert "invalid character" in response.content.decode()
        assert Job.objects.count() == 0

    def test_empty_sequence(self, client, worker_backend):
        response = post(client, sequence="")
        assert "This field is required" in response.content.decode()

    def test_wrong_program_suggests_alternative(self, client, worker_backend):
        response = post(client, program="blastp")
        html = response.content.decode()
        assert "blastp searches a protein query against a protein database" in html
        assert "Use blastn or tblastx instead." in html

    def test_protein_query_on_nucleotide_db_uses_tblastn(self, client, worker_backend):
        post(client, sequence=(DATA / "query_prot.fa").read_text())
        assert Job.objects.get().program == "tblastn"

    def test_unknown_database(self, client, worker_backend):
        response = post(client, database="../../etc/passwd")
        assert "Select a valid choice" in response.content.decode()

    def test_invalid_evalue(self, client, worker_backend):
        response = post(client, evalue="0.5")
        assert "Select a valid choice" in response.content.decode()

    def test_word_size_error(self, client, worker_backend):
        response = post(client, program="blastn", task="blastn", word_size="5")
        assert "Word size for blastn must be 7-64" in response.content.decode()

    def test_irrelevant_values_ignored(self, client, worker_backend):
        post(
            client,
            program="tblastx",
            task="megablast",
            word_size="11",
            matrix="PAM30",
            preset="custom",
        )
        job = Job.objects.get()
        assert job.task == ""
        assert job.parameters["word_size"] is None
        assert job.parameters["matrix"] == "PAM30"

    def test_blastn_parameters_saved(self, client, worker_backend):
        post(
            client,
            program="blastn",
            task="blastn",
            word_size="11",
            low_complexity=None,
            evalue="1e-05",
            max_target_seqs="10",
        )
        p = Job.objects.get().parameters
        assert p == {
            "program": "blastn", "task": "blastn", "evalue": 1e-05, "max_target_seqs": 10,
            "word_size": 11, "matrix": None, "preset": "normal", "low_complexity": False,
        }  # fmt: skip

    def test_site_defaults(self, client, worker_backend, blastkit_settings):
        blastkit_settings(DEFAULT_PRESET="distant", DEFAULT_WORD_SIZE={"megablast": 11})
        html = client.get(SEARCH).content.decode()
        assert '<option value="distant" selected>' in html
        data = json.loads(re.search(r'id="bk-page-data"[^>]*>(.*?)</script>', html, re.S).group(1))
        assert data["programs"]["blastn"]["tasks"][0]["word_size_default"] == 11
        post(client, preset=None)
        p = Job.objects.get().parameters
        assert p["word_size"] == 11 and p["preset"] == "distant"

    def test_matrix_dropped_for_blastn(self, client, worker_backend):
        post(client, program="blastn", matrix="PAM30")
        assert Job.objects.get().parameters["matrix"] is None


class TestJobPages:
    def test_queued_page(self, client, worker_backend):
        job = submit()
        response = client.get(f"/blast/job/{job.pk}/")
        html = response.content.decode()
        assert response.status_code == 200
        assert "Waiting in the queue" in html
        assert f'data-status-url="/blast/job/{job.pk}/status.json"' in html
        assert "no-cache" in response["Cache-Control"]

    def test_running_page(self, client, worker_backend):
        job = submit()
        Job.objects.filter(pk=job.pk).update(status="running", started_at=timezone.now())
        assert "Running" in client.get(f"/blast/job/{job.pk}/").content.decode()

    def test_failed_page(self, client, worker_backend):
        job = submit()
        Job.objects.filter(pk=job.pk).update(
            status="failed", error_message="Short reason.", error_detail="/secret/path stderr"
        )
        html = client.get(f"/blast/job/{job.pk}/").content.decode()
        assert "Short reason." in html
        assert "/secret/path" not in html

    def test_status_json(self, client, worker_backend):
        job = submit()
        response = client.get(f"/blast/job/{job.pk}/status.json")
        assert response.json()["status"] == "queued"
        assert response.json()["elapsed"] >= 0
        assert "no-cache" in response["Cache-Control"]

    def test_missing_job(self, client):
        assert client.get(f"/blast/job/{uuid.uuid4()}/").status_code == 404
        assert client.get(f"/blast/job/{uuid.uuid4()}/status.json").status_code == 404
        assert client.get("/blast/job/not-a-uuid/").status_code == 404

    def test_expired_job(self, client, worker_backend):
        job = submit()
        Job.objects.filter(pk=job.pk).update(created_at=timezone.now() - timedelta(days=31))
        assert client.get(f"/blast/job/{job.pk}/").status_code == 404

    def test_unknown_download_format(self, client, worker_backend):
        job = submit()
        assert client.get(f"/blast/job/{job.pk}/download/exe/").status_code == 404

    def test_download_not_ready(self, client, worker_backend):
        job = submit()
        response = client.get(f"/blast/job/{job.pk}/download/tsv/")
        assert response.status_code == 409
        assert "no results" in response.content.decode()


@pytest.mark.blast
class TestResults:
    def test_inline_submit_and_result_page(self, client, job_dir):
        response = post(client, program="blastn", task="blastn", word_size="11")
        job = Job.objects.get()
        assert job.status == Job.Status.DONE
        html = client.get(response["Location"]).content.decode()
        assert "BLAST results" in html
        assert 'id="query-1"' in html and 'id="query-4"' in html
        assert 'href="/transcript/seq03/" target="_blank" rel="noopener">seq03</a>' in html
        assert "No hits found." in html  # q_none
        assert "Plus/Minus" in html  # q_rc
        assert "Query  1    " in html
        assert "2.17.0+" in html
        assert 'href="#query-1-hit-1"' in html and 'id="query-1-hit-1"' in html
        assert "bk-query-nav" in html
        assert f'href="/blast/?job={job.pk}">Edit search</a>' in html

    def test_single_query_listed_in_sidebar(self, client, job_dir):
        post(client, sequence=(DATA / "query_dup.fa").read_text(), database="dup")
        job = Job.objects.get()
        html = client.get(f"/blast/job/{job.pk}/").content.decode()
        assert html.count("data-bk-query=") == 1
        assert "data-bk-query-filter" not in html  # only for more than 8 queries
        assert 'href="/detail/geneA-Danio-rerio"' in html

    def test_renamed_queries_shown(self, client, job_dir):
        seq = (DATA / "query_dup.fa").read_text().split("\n", 1)[1]
        post(client, sequence=f">x\n{seq}>x\n{seq}", database="dup")
        html = client.get(f"/blast/job/{Job.objects.get().pk}/").content.decode()
        assert "<code>x</code> → <code>x_2</code>" in html

    def test_protein_result(self, client, job_dir):
        post(client, sequence=(DATA / "query_prot.fa").read_text(), database="prot")
        job = Job.objects.get()
        assert job.program == "blastp"
        html = client.get(f"/blast/job/{job.pk}/").content.decode()
        assert "Positives" in html and "(100 aa)" in html

    @pytest.mark.parametrize(
        ("fmt", "content_type", "start"),
        [
            ("tsv", "text/tab-separated-values", b"q_exact\tseq03"),
            ("xml", "application/xml", b"<?xml"),
            ("txt", "text/plain", b"BLASTN"),
            ("json", "application/json", b"{"),
        ],
    )
    def test_downloads(self, client, job_dir, fmt, content_type, start):
        post(client, program="blastn", task="blastn")
        job = Job.objects.get()
        response = client.get(f"/blast/job/{job.pk}/download/{fmt}/")
        assert response.status_code == 200
        assert response["Content-Type"] == content_type
        ext = {"tsv": "tsv", "xml": "xml", "txt": "txt", "json": "json"}[fmt]
        assert response["Content-Disposition"] == (
            f'attachment; filename="blast-blastn-{str(job.pk)[:8]}.{ext}"'
        )
        assert b"".join(response.streaming_content).lstrip().startswith(start)

    def test_download_after_database_change(self, client, job_dir):
        post(client)
        job = Job.objects.get()
        Job.objects.filter(pk=job.pk).update(database_fingerprint="old")
        response = client.get(f"/blast/job/{job.pk}/download/xml/")
        assert response.status_code == 409
        assert "run the search again" in response.content.decode()
        # JSON was saved when the job finished, so it is still available.
        assert client.get(f"/blast/job/{job.pk}/download/json/").status_code == 200


class TestEmbedding:
    """Pages are placed into the host site's base template and block (spec section 9)."""

    def test_host_base_template(self, client, blastkit_settings):
        blastkit_settings(BASE_TEMPLATE="site_base.html", CONTENT_BLOCK="main_content")
        html = client.get(SEARCH).content.decode()
        assert 'id="host-nav"' in html and 'id="host-footer"' in html
        main = html.split('<div id="host-main">')[1].split("<footer")[0]
        assert "bk-search" in main
        assert "blastkit/blastkit.css" in main
        assert "bootstrap.min.css" not in html  # host site is assumed to load Bootstrap

    def test_force_bootstrap(self, client, blastkit_settings):
        blastkit_settings(
            BASE_TEMPLATE="site_base.html", CONTENT_BLOCK="main_content", LOAD_BOOTSTRAP=True
        )
        assert "bootstrap.min.css" in client.get(SEARCH).content.decode()

    def test_invalid_block_name(self, client, blastkit_settings):
        blastkit_settings(CONTENT_BLOCK="x %}{% evil")
        views._wrapper.cache_clear()
        with pytest.raises(ValueError, match="not a valid block name"):
            client.get(SEARCH)

    def test_template_override(self, client, settings, tmp_path):
        override = tmp_path / "blastkit"
        override.mkdir()
        (override / "search.html").write_text("<p id='custom-search'>{{ form.database }}</p>")
        templates = [dict(settings.TEMPLATES[0])]
        templates[0]["DIRS"] = [tmp_path, *templates[0]["DIRS"]]
        settings.TEMPLATES = templates
        html = client.get(SEARCH).content.decode()
        assert "custom-search" in html and "<title>BLAST search</title>" in html

    def test_no_django_engine(self, settings, rf):
        settings.TEMPLATES = [{"BACKEND": "django.template.backends.jinja2.Jinja2", "DIRS": []}]
        with pytest.raises((RuntimeError, ImportError)):
            views.render_page(rf.get("/"), "blastkit/search.html", {})


def test_parameter_summary_shows_effective_scoring(worker_backend, client):
    job = submit(task="blastn", preset="near")
    html = client.get(f"/blast/job/{job.pk}/").content.decode()
    assert "word size 15, reward 1, penalty -3, gap open 5, gap extend 2" in html
    job = submit(
        program="blastp", db="prot", query="query_prot.fa", preset="custom", matrix="PAM30"
    )
    assert "Scoring:</span> matrix PAM30" in client.get(f"/blast/job/{job.pk}/").content.decode()
