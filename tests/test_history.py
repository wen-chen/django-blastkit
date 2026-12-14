"""Search history in a signed cookie (spec v0.3 section 10)."""

import shutil
from datetime import timedelta
from pathlib import Path

import pytest
from django.core import signing
from django.http import HttpResponse
from django.test import Client
from django.utils import timezone

from blastkit import checks, history
from blastkit.models import Job

DATA = Path(__file__).parent / "data"
JSON_DIR = DATA / "json"
pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def worker(blastkit_settings, job_dir):
    blastkit_settings(JOB_BACKEND="worker")


def search(client, **values):
    data = {
        "sequence": (DATA / "query_nucl.fa").read_text(),
        "database": "nucl",
        "evalue": "0.001",
        "max_target_seqs": "50",
        "preset": "normal",
        "low_complexity": "on",
        **values,
    }
    response = client.post("/blast/", data)
    assert response.status_code == 302, response.content.decode()[:500]
    return Job.objects.order_by("-created_at").first()


def cookie_ids(client):
    return signing.loads(client.cookies[history.COOKIE].value, salt=history.SALT)


def test_submit_adds_to_history(client):
    first = search(client)
    second = search(client)
    morsel = client.cookies[history.COOKIE]
    assert morsel["path"] == "/blast/"
    assert morsel["httponly"]
    assert morsel["samesite"] == "Lax"
    assert morsel["max-age"] == 30 * 24 * 3600
    assert cookie_ids(client) == [str(second.pk), str(first.pk)]
    html = client.get("/blast/history/").content.decode()
    assert "Your recent searches in this browser." in html
    assert html.index(str(second.pk)) < html.index(str(first.pk))
    assert "Synthetic transcripts" in html
    assert "blastn" in html
    assert "(q_exact, …)" in html
    assert f'href="/blast/?job={first.pk}"' in html
    assert f'href="/blast/job/{first.pk}/"' in html
    assert "Queued" in html


def test_links(client):
    html = client.get("/blast/").content.decode()
    assert "data-bk-history-link" not in html
    job = search(client)
    html = client.get("/blast/").content.decode()
    assert 'href="/blast/history/" data-bk-history-link' in html
    # The result page has the link too
    job.directory.mkdir(parents=True, exist_ok=True)
    shutil.copy(JSON_DIR / "blastn.json", job.json_path)
    Job.objects.filter(pk=job.pk).update(status=Job.Status.DONE)
    html = client.get(f"/blast/job/{job.pk}/").content.decode()
    assert "data-bk-history-link" in html
    # Another browser has no history
    other = Client()
    assert "data-bk-history-link" not in other.get(f"/blast/job/{job.pk}/").content.decode()
    assert "No searches yet." in other.get("/blast/history/").content.decode()


def test_size_limit(client, blastkit_settings):
    blastkit_settings(HISTORY_SIZE=2)
    jobs = [search(client) for _ in range(3)]
    assert cookie_ids(client) == [str(jobs[2].pk), str(jobs[1].pk)]


def test_read_and_add(client, rf):
    first = search(client)
    second = search(client)
    value = signing.dumps([str(first.pk), str(second.pk), str(first.pk)], salt=history.SALT)
    request = rf.get("/blast/")
    request.COOKIES[history.COOKIE] = value
    assert history.read(request) == [str(first.pk), str(second.pk)]  # no repeats
    response = HttpResponse()
    history.add(request, response, second)  # already there: moves to the front
    request.COOKIES[history.COOKIE] = response.cookies[history.COOKIE].value
    assert history.read(request) == [str(second.pk), str(first.pk)]
    assert not response.cookies[history.COOKIE]["secure"]
    secure = rf.get("/blast/", secure=True)
    response = HttpResponse()
    history.add(secure, response, first)
    assert response.cookies[history.COOKIE]["secure"]


def test_tampered_cookie(client):
    job = search(client)
    value = client.cookies[history.COOKIE].value
    client.cookies[history.COOKIE] = value[:-2] + ("AA" if not value.endswith("AA") else "BB")
    assert "data-bk-history-link" not in client.get("/blast/").content.decode()
    assert str(job.pk) not in client.get("/blast/history/").content.decode()
    # Not a list, or not job IDs
    client.cookies[history.COOKIE] = signing.dumps({"a": 1}, salt=history.SALT)
    assert "No searches yet." in client.get("/blast/history/").content.decode()
    client.cookies[history.COOKIE] = signing.dumps(["../etc", 5, str(job.pk)], salt=history.SALT)
    assert str(job.pk) in client.get("/blast/history/").content.decode()
    # Signed with another salt
    client.cookies[history.COOKIE] = signing.dumps([str(job.pk)], salt="other")
    assert "No searches yet." in client.get("/blast/history/").content.decode()


def test_expired_and_deleted_jobs_leave(client):
    old = search(client)
    gone = search(client)
    kept = search(client)
    Job.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=31))
    Job.objects.filter(pk=gone.pk).delete()
    response = client.get("/blast/history/")
    html = response.content.decode()
    assert str(kept.pk) in html
    assert str(old.pk) not in html
    assert cookie_ids(client) == [str(kept.pk)]
    # Nothing to rewrite the next time
    assert history.COOKIE not in client.get("/blast/history/").cookies


def test_remove_and_clear(client):
    first = search(client)
    second = search(client)
    response = client.post("/blast/history/", {"remove": str(first.pk)})
    assert response.status_code == 302
    assert response["Location"] == "/blast/history/"
    assert cookie_ids(client) == [str(second.pk)]
    assert Job.objects.filter(pk=first.pk).exists()  # only the history changes
    client.post("/blast/history/", {"remove": "not-a-job"})
    assert cookie_ids(client) == [str(second.pk)]
    response = client.post("/blast/history/", {"clear": "1"})
    assert response.cookies[history.COOKIE]["max-age"] == 0
    assert "No searches yet." in client.get("/blast/history/").content.decode()
    # Removing the last one deletes the cookie too
    third = search(client)
    response = client.post("/blast/history/", {"remove": str(third.pk)})
    assert response.cookies[history.COOKIE].value == ""


def test_remove_needs_csrf(client):
    job = search(client)
    strict = Client(enforce_csrf_checks=True)
    strict.cookies[history.COOKIE] = client.cookies[history.COOKIE].value
    assert strict.post("/blast/history/", {"clear": "1"}).status_code == 403
    html = strict.get("/blast/history/").content.decode()
    assert str(job.pk) in html
    assert 'name="csrfmiddlewaretoken"' in html


def test_turned_off(client, blastkit_settings):
    search(client)
    blastkit_settings(HISTORY_SIZE=0)
    assert client.get("/blast/history/").status_code == 404
    assert "data-bk-history-link" not in client.get("/blast/").content.decode()
    fresh = Client()
    search(fresh)
    assert history.COOKIE not in fresh.cookies


def test_api_submissions_are_not_added(client):
    response = client.post(
        "/blast/api/jobs/",
        {"sequence": (DATA / "query_nucl.fa").read_text(), "database": "nucl"},
        content_type="application/json",
    )
    assert response.status_code == 202
    assert history.COOKIE not in client.cookies


def test_check(blastkit_settings):
    for value in (-1, True, "5", 2.5):
        blastkit_settings(HISTORY_SIZE=value)
        assert "blastkit.E008" in [m.id for m in checks.check_settings()]
    blastkit_settings(HISTORY_SIZE=0)
    assert "blastkit.E008" not in [m.id for m in checks.check_settings()]
