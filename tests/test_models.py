from datetime import timedelta

import pytest
from django.utils import timezone

from blastkit.models import Job


def test_paths_and_str(job_dir):
    job = Job(program="blastn", database_key="nucl")
    assert job.directory == job_dir / str(job.id)
    assert job.query_path.name == "query.fa"
    assert job.archive_path.name == "result.asn"
    assert job.json_path.name == "result.json"
    assert job.stderr_path.name == "stderr.txt"
    assert job.output_path("tsv").name == "result.tsv"
    assert str(job).startswith("blastn nucl ")


def test_times():
    now = timezone.now()
    job = Job(created_at=now - timedelta(seconds=30))
    assert job.elapsed is None
    assert job.waited >= 30
    job.started_at = now - timedelta(seconds=10)
    assert 9 < job.elapsed < 12
    job.finished_at = now - timedelta(seconds=5)
    assert job.elapsed == pytest.approx(5)


def test_expiry(blastkit_settings):
    blastkit_settings(RESULT_RETENTION_DAYS=2)
    job = Job(created_at=timezone.now() - timedelta(days=1))
    assert not job.is_expired
    assert job.expires_at == job.created_at + timedelta(days=2)
    job.created_at -= timedelta(days=2)
    assert job.is_expired


def test_state_and_query_ids():
    job = Job(queries=[["a", "desc", 10]])
    assert job.query_ids == [("a", "desc")]
    assert not job.is_finished
    job.status = Job.Status.FAILED
    assert job.is_finished
