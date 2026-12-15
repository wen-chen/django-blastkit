import os
import socket
from datetime import timedelta

import pytest
from django.utils import timezone

from blastkit import jobs, runner
from blastkit.models import Job
from tests.factories import submit

pytestmark = pytest.mark.django_db


@pytest.fixture
def worker_backend(blastkit_settings, job_dir):
    blastkit_settings(JOB_BACKEND="worker")


class TestSubmit:
    def test_worker_backend_queues(self, worker_backend):
        job = submit()
        assert job.status == Job.Status.QUEUED
        assert job.query_path.read_text().startswith(">q_exact exact fragment of seq03\n")
        assert job.query_count == 4
        assert job.queries[0] == ["q_exact", "exact fragment of seq03", 300]
        assert job.query_type == "nucleotide"
        assert job.parameters["task"] == "megablast"
        assert job.task == "megablast"

    def test_renamed_queries_recorded(self, worker_backend):
        job = submit(query=">a\nACGTACGTACGTACGT\n>a\nACGTACGTACGTACGT\n")
        assert job.renamed_queries == [["a", "a_2"]]

    @pytest.mark.blast
    def test_inline_backend_runs(self, job_dir):
        job = submit(task="blastn")
        assert job.status == Job.Status.DONE
        assert job.json_path.is_file() and job.archive_path.is_file()
        assert job.blast_version == "2.17.0+"
        assert len(job.database_fingerprint) == 16
        assert job.started_at and job.finished_at and job.worker.startswith("inline:")


@pytest.mark.blast
class TestExecute:
    @pytest.mark.parametrize(
        ("program", "db", "query"),
        [
            ("blastn", "nucl", "query_nucl.fa"),
            ("blastp", "prot", "query_prot.fa"),
            ("blastx", "prot", "query_nucl.fa"),
            ("tblastn", "nucl", "query_prot.fa"),
            ("tblastx", "nucl", "query_nucl.fa"),
        ],
    )
    def test_programs(self, job_dir, program, db, query):
        job = submit(program=program, db=db, query=query)
        assert job.status == Job.Status.DONE, job.error_detail
        report = jobs.load_report(job)
        assert report.program == program
        assert report.queries[0].hits

    def test_report_ids_and_links(self, job_dir):
        job = submit(task="blastn")
        report = jobs.load_report(job)
        assert [q.id for q in report.queries] == ["q_exact", "q_mut", "q_rc", "q_none"]
        hit = report.queries[0].hits[0]
        assert hit.id == "seq03" and hit.url == "/transcript/seq03/"

    def test_local_id_database_links(self, job_dir):
        job = submit(db="dup", query="query_dup.fa")
        hit = jobs.load_report(job).queries[0].hits[0]
        assert hit.id == "geneA"
        assert hit.url == "/detail/geneA-Danio-rerio"

    def test_timeout(self, job_dir, blastkit_settings, tmp_path):
        fake = tmp_path / "bin"
        fake.mkdir()
        (fake / "blastn").write_text("#!/bin/sh\nsleep 5\n")
        (fake / "blastn").chmod(0o755)
        blastkit_settings(BLAST_BIN_DIR=str(fake), TIMEOUT=0.3)
        job = submit()
        assert job.status == Job.Status.FAILED
        assert "longer than 0.3 seconds" in job.error_message
        assert "timed out" in job.error_detail

    def test_blast_not_found(self, job_dir, blastkit_settings, tmp_path):
        blastkit_settings(BLAST_BIN_DIR=str(tmp_path))
        job = submit()
        assert job.status == Job.Status.FAILED
        assert "not available on this server" in job.error_message
        assert str(tmp_path) not in job.error_message
        assert str(tmp_path) in job.error_detail

    def test_failed_exit_code(self, job_dir, blastkit_settings, tmp_path, caplog):
        (tmp_path / "blastn").write_text("#!/bin/sh\necho 'Error: bad' >&2\nexit 1\n")
        (tmp_path / "blastn").chmod(0o755)
        blastkit_settings(BLAST_BIN_DIR=str(tmp_path))
        caplog.set_level("ERROR", logger="blastkit")
        job = submit()
        assert job.status == Job.Status.FAILED
        assert job.error_message.startswith("The search failed.")
        assert "Error: bad" in job.error_detail
        assert job.stderr_path.read_text().strip() == "Error: bad"
        assert f"BLAST job {job.pk} failed (blastn, db=nucl)" in caplog.text


class TestExecuteWithoutBlast:
    def test_missing_database(self, worker_backend, blastkit_settings, tmp_path):
        job = submit()
        blastkit_settings(
            DATABASES=[
                {"key": "nucl", "title": "x", "path": tmp_path / "gone", "type": "nucleotide"}
            ]
        )
        assert jobs.claim(job.pk, "w")
        job = jobs.execute(job.pk)
        assert job.status == Job.Status.FAILED
        assert "database is not available" in job.error_message

    def test_removed_database(self, worker_backend, blastkit_settings):
        job = submit()
        blastkit_settings(DATABASES=[])
        jobs.claim(job.pk, "w")
        assert jobs.execute(job.pk).status == Job.Status.FAILED

    def test_execute_requires_running(self, worker_backend):
        job = submit()
        with pytest.raises(ValueError, match="not running"):
            jobs.execute(job.pk)

    def test_unexpected_error_recorded(self, worker_backend, monkeypatch, blast_databases):
        job = submit()
        jobs.claim(job.pk, "w")

        def boom(*args, **kwargs):
            raise OSError("disk full")

        monkeypatch.setattr(runner, "run_search", boom)
        monkeypatch.setattr("blastkit.databases.Database.exists", lambda self: True)
        job = jobs.execute(job.pk)
        assert job.status == Job.Status.FAILED
        assert "OSError: disk full" in job.error_detail


class TestQueue:
    def test_claim_once(self, worker_backend):
        job = submit()
        assert jobs.claim(job.pk, "a")
        assert not jobs.claim(job.pk, "b")
        job.refresh_from_db()
        assert job.worker == "a" and job.status == Job.Status.RUNNING

    def test_claim_next_oldest_first(self, worker_backend):
        first, second = submit(), submit()
        Job.objects.filter(pk=second.pk).update(created_at=timezone.now() - timedelta(hours=1))
        assert jobs.claim_next("w").pk == second.pk
        assert jobs.claim_next("w").pk == first.pk
        assert jobs.claim_next("w") is None

    def test_claim_next_skips_taken(self, worker_backend, monkeypatch):
        first, second = submit(), submit()
        Job.objects.filter(pk=first.pk).update(created_at=timezone.now() - timedelta(hours=1))
        real_claim = jobs.claim
        calls = []

        def racing_claim(job_id, worker):
            calls.append(job_id)
            if len(calls) == 1:  # another worker wins the first one
                real_claim(job_id, "other")
                return False
            return real_claim(job_id, worker)

        monkeypatch.setattr(jobs, "claim", racing_claim)
        assert jobs.claim_next("me").pk == second.pk

    def test_run_next_empty(self, worker_backend):
        assert jobs.run_next("w") is None


class TestRecover:
    def make_running(self, worker, started=None):
        job = submit()
        Job.objects.filter(pk=job.pk).update(
            status=Job.Status.RUNNING, worker=worker, started_at=started or timezone.now()
        )
        return job

    def test_dead_local_process(self, worker_backend):
        host = socket.gethostname()
        dead = self.make_running(f"{host}:999999999")
        alive = self.make_running(f"{host}:{os.getpid()}")
        inline_dead = self.make_running(f"inline:{host}:999999998")
        other_host = self.make_running("elsewhere:1")
        assert jobs.recover_interrupted() == 2
        statuses = {
            j.pk: Job.objects.get(pk=j.pk).status for j in (dead, alive, inline_dead, other_host)
        }
        assert statuses[dead.pk] == statuses[inline_dead.pk] == Job.Status.FAILED
        assert statuses[alive.pk] == statuses[other_host.pk] == Job.Status.RUNNING
        assert "interrupted" in Job.objects.get(pk=dead.pk).error_message

    def test_too_old(self, worker_backend, blastkit_settings):
        blastkit_settings(TIMEOUT=10)
        old = self.make_running("elsewhere:1", timezone.now() - timedelta(seconds=100))
        assert jobs.recover_interrupted() == 1
        assert Job.objects.get(pk=old.pk).status == Job.Status.FAILED

    def test_permission_error_means_alive(self, worker_backend, monkeypatch):
        def deny(pid, sig):
            raise PermissionError

        monkeypatch.setattr(os, "kill", deny)
        self.make_running(f"{socket.gethostname()}:1")
        assert jobs.recover_interrupted() == 0


class TestCleanupHelpers:
    def test_expired_and_delete(self, worker_backend):
        old, new = submit(), submit()
        Job.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=31))
        assert list(jobs.expired_jobs()) == [Job.objects.get(pk=old.pk)]
        jobs.delete_job(old)
        assert not old.directory.exists()
        assert not Job.objects.filter(pk=old.pk).exists()
        assert new.directory.exists()

    def test_orphan_directories(self, worker_backend, job_dir):
        job = submit()
        orphan = job_dir / "0b6e4f3e-0000-4000-8000-000000000000"
        orphan.mkdir()
        (job_dir / "not-a-job").mkdir()
        assert jobs.orphan_directories() == [orphan]
        assert job.directory not in jobs.orphan_directories()

    def test_orphans_without_job_dir(self, blastkit_settings, tmp_path):
        blastkit_settings(JOB_DIR=tmp_path / "none")
        assert jobs.orphan_directories() == []


@pytest.mark.blast
class TestOutputFile:
    def test_formats(self, job_dir):
        job = submit(task="blastn")
        assert jobs.output_file(job, "json") == job.json_path
        tsv = jobs.output_file(job, "tsv")
        assert tsv.name == "result.tsv"
        assert tsv.read_text().startswith("q_exact\tseq03\t100.000")
        assert jobs.output_file(job, "tsv") == tsv  # cached
        assert "<BlastOutput>" in jobs.output_file(job, "xml").read_text()
        assert "BLASTN 2.17.0+" in jobs.output_file(job, "txt").read_text()

    def test_unknown_format(self, job_dir):
        with pytest.raises(ValueError):
            jobs.output_file(submit(), "exe")

    def test_not_done(self, job_dir, blastkit_settings):
        blastkit_settings(JOB_BACKEND="worker")
        with pytest.raises(jobs.JobError, match="no results"):
            jobs.output_file(submit(), "tsv")

    def test_database_changed(self, job_dir):
        job = submit()
        Job.objects.filter(pk=job.pk).update(database_fingerprint="different")
        job.refresh_from_db()
        with pytest.raises(jobs.DatabaseChangedError, match="run the search again"):
            jobs.output_file(job, "tsv")

    def test_database_removed_from_settings(self, job_dir, blastkit_settings):
        job = submit()
        blastkit_settings(DATABASES=[])
        with pytest.raises(jobs.DatabaseChangedError):
            jobs.output_file(job, "xml")

    def test_formatter_failure(self, job_dir, monkeypatch):
        job = submit()

        def fail(archive, fmt, output, **kwargs):
            output.write_text("partial")
            raise runner.BlastFailedError("x", returncode=3)

        monkeypatch.setattr(runner, "format_archive", fail)
        with pytest.raises(jobs.JobError, match="could not be produced"):
            jobs.output_file(job, "txt")
        assert not list(job.directory.glob("*.part"))
        assert not job.output_path("txt").exists()

    def test_partial_files_are_separate(self, job_dir, monkeypatch):
        """Two requests for one format at once each write their own partial file."""
        job = submit()
        partials = []

        def fmt(archive, fmt, output, **kwargs):
            partials.append(output)
            if len(partials) == 1:  # the second request starts while the first one runs
                jobs.output_file(job, "txt")
            output.write_text(f"result {len(partials)}")

        monkeypatch.setattr(runner, "format_archive", fmt)
        assert jobs.output_file(job, "txt").read_text() == "result 2"
        assert partials[0] != partials[1]
        assert not list(job.directory.glob("*.part"))


def test_version_from_json_missing(tmp_path):
    assert jobs._version_from_json(tmp_path / "nope.json") == ""
    (tmp_path / "x.json").write_text('{"program": "blastn"}')
    assert jobs._version_from_json(tmp_path / "x.json") == ""


FAKE_BLASTN = """#!/bin/sh
while [ $# -gt 0 ]; do [ "$1" = "-out" ] && out="$2"; shift; done
echo archive > "$out"
echo "Warning: [blastn] Examining 5 or more matches is recommended" >&2
"""
FAKE_FORMATTER = """#!/bin/sh
while [ $# -gt 0 ]; do [ "$1" = "-out" ] && out="$2"; shift; done
cp {json} "$out"
echo "Warning: formatter note" >&2
"""


def test_success_with_warnings(job_dir, blastkit_settings, tmp_path, blast_databases):
    """Exit code 0 with stderr output is a success; the warnings are kept (D7)."""
    from pathlib import Path

    sample = Path(__file__).parent / "data" / "json" / "blastn.json"
    (tmp_path / "blastn").write_text(FAKE_BLASTN)
    (tmp_path / "blast_formatter").write_text(FAKE_FORMATTER.format(json=sample))
    for name in ("blastn", "blast_formatter"):
        (tmp_path / name).chmod(0o755)
    blastkit_settings(BLAST_BIN_DIR=str(tmp_path))
    from blastkit.databases import Database

    original = Database.exists
    Database.exists = lambda self: True
    try:
        job = submit()
    finally:
        Database.exists = original
    assert job.status == Job.Status.DONE
    warnings = job.stderr_path.read_text()
    assert "Examining 5 or more" in warnings and "formatter note" in warnings
    assert job.blast_version == "2.17.0+"


def test_inline_job_taken_by_worker(job_dir, monkeypatch):
    """If a worker claims an inline job first, the request just returns it."""
    monkeypatch.setattr(jobs, "claim", lambda job_id, worker: False)
    job = submit()
    assert job.status == Job.Status.QUEUED


def test_recover_race(worker_backend, monkeypatch):
    job = submit()
    Job.objects.filter(pk=job.pk).update(
        status=Job.Status.RUNNING,
        worker="elsewhere:1",
        started_at=timezone.now() - timedelta(days=1),
    )
    real_filter = Job.objects.filter

    class Finished:
        def update(self, **kwargs):
            return 0  # another worker already finished it

    def filter_(*args, **kwargs):
        if kwargs.get("status") == Job.Status.RUNNING and "pk" in kwargs:
            return Finished()
        return real_filter(*args, **kwargs)

    monkeypatch.setattr(Job.objects, "filter", filter_)
    assert jobs.recover_interrupted() == 0


def test_orphans_empty_job_dir(worker_backend, job_dir):
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "readme.txt").write_text("x")
    assert jobs.orphan_directories() == []


def test_load_report_without_database(worker_backend, blastkit_settings):
    import shutil
    from pathlib import Path

    job = submit()
    shutil.copy(Path(__file__).parent / "data" / "json" / "blastn.json", job.json_path)
    blastkit_settings(DATABASES=[])
    report = jobs.load_report(job)
    assert report.queries[0].hits[0].url is None
    assert report.queries[0].id == "q_exact"
