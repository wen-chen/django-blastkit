"""The JSON API (spec v0.3 section 5)."""

import json
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from django.test import Client
from django.utils import timezone

from blastkit import api
from blastkit.models import Job
from tests.test_views import post as post_form

pytestmark = pytest.mark.django_db
DATA = Path(__file__).parent / "data"
API = "/blast/api/"
QUERY = (DATA / "query_nucl.fa").read_text()


def submit(client, data=None, **extra):
    body = {"sequence": QUERY, "database": "nucl"} if data is None else data
    return client.post(
        API + "jobs/", json.dumps(body), content_type=extra.pop("content_type", "application/json")
    )


@pytest.fixture
def worker_backend(blastkit_settings, job_dir):
    blastkit_settings(JOB_BACKEND="worker")


def test_index(client):
    response = client.get(API)
    assert response.status_code == 200
    data = response.json()
    assert data["version"] == 1
    assert data["urls"]["jobs"] == "http://testserver/blast/api/jobs/"
    assert data["options"]["evalue"][2] == 0.001
    assert data["options"]["programs"]["blastn"]["tasks"][0] == "megablast"
    assert data["limits"]["max_queries"] == 10
    assert response["Cache-Control"].startswith("max-age=0")


def test_databases(client):
    data = client.get(API + "databases/").json()["databases"]
    by_key = {db["key"]: db for db in data}
    nucl = by_key["nucl"]
    assert nucl["title"] == "Synthetic transcripts"
    assert nucl["type"] == "nucleotide"
    assert nucl["programs"] == ["blastn", "tblastn", "tblastx"]
    assert "path" not in nucl
    assert by_key["prot"]["programs"] == ["blastp", "blastx"]


def test_disabled(client, blastkit_settings):
    blastkit_settings(API_ENABLED=False)
    for url in (API, API + "databases/", API + f"jobs/{uuid.uuid4()}/"):
        assert client.get(url).status_code == 404
    assert submit(client).status_code == 404
    assert Job.objects.count() == 0


def test_methods(client):
    response = client.get(API + "jobs/")
    assert response.status_code == 405
    assert response["Allow"] == "POST"
    assert response.json()["code"] == "method_not_allowed"
    assert client.post(API).status_code == 405


def test_submit_queued(worker_backend):
    client = Client(enforce_csrf_checks=True)  # the API does not need a CSRF token
    response = submit(client)
    assert response.status_code == 202
    data = response.json()
    job = Job.objects.get()
    assert data["id"] == str(job.pk)
    assert response["Location"] == f"http://testserver/blast/api/jobs/{job.pk}/"
    assert data["status"] == "queued"
    assert data["queue_position"] == 1
    assert data["program"] == "blastn" and data["task"] == "megablast"
    assert data["database"] == "nucl"
    assert data["urls"] == {
        "self": f"http://testserver/blast/api/jobs/{job.pk}/",
        "page": f"http://testserver/blast/job/{job.pk}/",
    }
    assert len(job.client) == 16
    # Like a program's BLAST+ default, not the page's unticked box.
    assert job.parameters["low_complexity"] is True
    second = submit(client).json()
    assert second["queue_position"] == 2
    # The page still needs its token.
    assert post_form(client).status_code == 403


def test_status(client, worker_backend):
    job_id = submit(client).json()["id"]
    response = client.get(f"{API}jobs/{job_id}/")
    assert response.status_code == 200
    assert response.json()["status"] == "queued"
    Job.objects.filter(pk=job_id).update(status=Job.Status.RUNNING, started_at=timezone.now())
    data = client.get(f"{API}jobs/{job_id}/").json()
    assert data["status"] == "running"
    assert data["queue_position"] is None
    assert data["started"] is not None
    Job.objects.filter(pk=job_id).update(
        status=Job.Status.FAILED, finished_at=timezone.now(), error_message="It broke."
    )
    data = client.get(f"{API}jobs/{job_id}/").json()
    assert data["error"] == "It broke."
    assert "report" not in data["urls"]


def test_status_not_found(client, worker_backend):
    response = client.get(f"{API}jobs/{uuid.uuid4()}/")
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"
    job_id = submit(client).json()["id"]
    Job.objects.filter(pk=job_id).update(created_at=timezone.now() - timedelta(days=365))
    assert client.get(f"{API}jobs/{job_id}/").status_code == 404


@pytest.mark.blast
def test_submit_inline(client):
    data = {"sequence": QUERY, "database": "nucl", "evalue": "1e-5", "low_complexity": True}
    response = submit(client, data)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "done", data
    job = Job.objects.get()
    assert job.parameters["evalue"] == 1e-5
    assert job.parameters["low_complexity"] is True
    urls = data["urls"]
    assert urls["report"] == f"http://testserver/blast/job/{job.pk}/report.json"
    assert set(urls["downloads"]) == {"json", "tsv", "xml", "txt", "tsv-full"}
    tsv = client.get(urls["downloads"]["tsv"])
    assert tsv.status_code == 200
    assert b"q_exact" in b"".join(tsv.streaming_content)
    assert client.get(urls["report"]).json()["queries"][0]["hits"]
    assert urls["sequences"]["full"].endswith("/sequences/full/")


@pytest.mark.blast
def test_submit_options(client):
    protein = (DATA / "query_prot.fa").read_text()
    data = {
        "sequence": protein,
        "database": "nucl",
        "program": "tblastn",
        "evalue": 10,
        "max_target_seqs": 10,
        "matrix": "BLOSUM80",
        "low_complexity": False,
        "preset": "distant",
        "word_size": None,
        "task": None,
    }
    response = submit(client, data)
    assert response.status_code == 200, response.json()
    job = Job.objects.get()
    assert job.program == "tblastn"
    assert job.parameters["matrix"] == "BLOSUM80"
    assert job.parameters["low_complexity"] is False
    assert job.parameters["evalue"] == 10


@pytest.mark.parametrize(
    ("data", "field", "message"),
    [
        ({"sequence": "", "database": "nucl"}, "sequence", "required"),
        ({"sequence": QUERY, "database": "nope"}, "database", "valid choice"),
        ({"sequence": QUERY}, "database", "required"),
        ({"sequence": QUERY, "database": "nucl", "evalue": 0.5}, "evalue", "valid choice"),
        ({"sequence": QUERY, "database": "nucl", "evalue": "abc"}, "evalue", "valid choice"),
        ({"sequence": QUERY, "database": "nucl", "program": "blastp"}, "program", "blastx"),
    ],
)
def test_invalid(client, worker_backend, data, field, message):
    response = submit(client, data)
    assert response.status_code == 400
    body = response.json()
    assert body["error"] == "Invalid request."
    assert body["code"] == "invalid"
    assert message in " ".join(body["fields"][field])
    assert Job.objects.count() == 0


def test_same_errors_as_the_form(client, worker_backend):
    page = post_form(client, sequence="ACGT")
    message = "The minimum length is 10"
    assert message in page.content.decode()
    body = submit(client, {"sequence": "ACGT", "database": "nucl"}).json()
    assert message in body["fields"]["sequence"][0]


@pytest.mark.parametrize(
    ("body", "content_type", "message"),
    [
        ("{}", "text/plain", "Content-Type: application/json"),
        ("{nope", "application/json", "not valid JSON"),
        (b"\xff\xfe", "application/json", "not valid JSON"),
        ("[1, 2]", "application/json", "must be a JSON object"),
        ('{"sequence": "A", "databse": "x"}', "application/json", "Unknown fields: databse"),
        ('{"sequence": ["A"], "evalue": true}', "application/json", "evalue, sequence"),
        ('{"sequence": "A", "low_complexity": "yes"}', "application/json", "low_complexity"),
    ],
)
def test_bad_request(client, worker_backend, body, content_type, message):
    response = client.post(API + "jobs/", body, content_type=content_type)
    assert response.status_code == 400
    assert message in response.json()["error"]


def test_json_with_charset(client, worker_backend):
    response = submit(client, content_type="application/json; charset=utf-8")
    assert response.status_code == 202


def test_too_large(client, worker_backend, blastkit_settings):
    blastkit_settings(MAX_TOTAL_LENGTH=1000, MAX_SUBJECT_LENGTH=500)
    assert api.max_body_bytes() == 103_000
    big = {"sequence": "A" * 103_000, "database": "nucl"}
    response = submit(client, big)
    assert response.status_code == 413
    assert response.json()["code"] == "too_large"


def test_too_large_without_length(worker_backend, blastkit_settings, rf):
    blastkit_settings(MAX_TOTAL_LENGTH=1000, MAX_SUBJECT_LENGTH=500)
    body = json.dumps({"sequence": "A" * 103_000})
    request = rf.post(API + "jobs/", body, content_type="application/json")
    request.META["CONTENT_LENGTH"] = "x"  # unknown length: the body is still capped
    assert api.submit(request).status_code == 413


def test_rate_limited(client, worker_backend, blastkit_settings):
    blastkit_settings(RATE_LIMIT={"QUEUED_PER_CLIENT": 2})
    assert submit(client).status_code == 202
    # The page and the API share the limits.
    assert post_form(client).status_code == 302
    response = submit(client)
    assert response.status_code == 429
    assert response["Retry-After"] == "30"
    assert response.json()["code"] == "rate_limited"
    assert "2 searches waiting" in response.json()["error"]
    # Invalid requests are rejected before they are counted.
    assert submit(client, {"sequence": ""}).status_code == 400


def test_subject_conflicts(client, worker_backend):
    both = {"sequence": QUERY, "database": "nucl", "subject": ">t\nACGT"}
    assert "not both" in submit(client, both).json()["error"]
    special = {"sequence": QUERY, "database": "@subject"}
    assert 'as "subject"' in submit(client, special).json()["error"]
    body = submit(client, {"sequence": QUERY, "subject": ""}).json()
    assert body["fields"]["subject"] == ["Please enter the target sequences."]


@pytest.mark.blast
def test_subject(client):
    targets = (DATA / "nucl.fa").read_text()
    response = submit(client, {"sequence": QUERY, "subject": targets})
    assert response.status_code == 200, response.json()
    data = response.json()
    assert data["status"] == "done"
    assert data["database"] is None
    assert data["subject_count"] == 30
    tsv = client.get(data["urls"]["downloads"]["tsv"])
    assert b"seq07" in b"".join(tsv.streaming_content)
