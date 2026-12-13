import signal
import threading
from datetime import timedelta
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from blastkit.models import Job
from tests.factories import submit

DATA = Path(__file__).parent / "data"


def run(name, *args):
    out, err = StringIO(), StringIO()
    call_command(name, *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


@pytest.fixture
def worker_backend(blastkit_settings, job_dir):
    blastkit_settings(JOB_BACKEND="worker")


# The worker calls close_old_connections(), which closes a connection left inside a
# transaction. Real transactions keep the test connection usable on PostgreSQL.
@pytest.mark.django_db(transaction=True)
class TestWorker:
    @pytest.mark.blast
    def test_once_processes_queue(self, worker_backend):
        first = submit()
        submit(program="blastp", db="prot", query="query_prot.fa")
        out, _err = run("blastkit_worker", "--once")
        assert "stopped after 2 job(s)" in out
        assert {j.status for j in Job.objects.all()} == {Job.Status.DONE}
        assert Job.objects.get(pk=first.pk).worker.endswith(f"{__import__('os').getpid()}")

    def test_once_empty_queue(self, worker_backend):
        out, _err = run("blastkit_worker", "--once")
        assert "stopped after 0 job(s)" in out

    def test_recovers_interrupted(self, worker_backend):
        job = submit()
        Job.objects.filter(pk=job.pk).update(
            status=Job.Status.RUNNING,
            worker="host:1",
            started_at=timezone.now() - timedelta(days=1),
        )
        _out, err = run("blastkit_worker", "--once")
        assert "Marked 1 interrupted job(s)" in err
        assert Job.objects.get(pk=job.pk).status == Job.Status.FAILED

    def test_signal_stops_idle_loop(self, worker_backend):
        from blastkit.management.commands.blastkit_worker import Command

        command = Command(stdout=StringIO(), stderr=StringIO())
        timer = threading.Timer(0.3, lambda: command._stop(signal.SIGTERM, None))
        timer.start()
        try:
            command.handle(once=False, poll_interval=0.05)
        finally:
            timer.cancel()
        assert command.stopping
        assert "Stopping after the current job" in command.stderr._out.getvalue()

    def test_signal_handlers_restored(self, worker_backend):
        before = signal.getsignal(signal.SIGTERM)
        run("blastkit_worker", "--once")
        assert signal.getsignal(signal.SIGTERM) == before


@pytest.mark.django_db
class TestCleanup:
    def test_deletes_expired(self, worker_backend, job_dir):
        old, new = submit(), submit()
        Job.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=40))
        orphan = job_dir / "0b6e4f3e-0000-4000-8000-000000000000"
        orphan.mkdir()
        out, _ = run("blastkit_cleanup", "--dry-run", "-v", "2")
        assert "Would delete 1 job(s) older than 30 day(s) and 1 orphaned directory" in out
        assert str(old.pk) in out and str(orphan) in out
        assert Job.objects.count() == 2
        out, _ = run("blastkit_cleanup")
        assert "Deleted 1 job(s)" in out
        assert list(Job.objects.all()) == [Job.objects.get(pk=new.pk)]
        assert not orphan.exists() and not old.directory.exists()

    def test_days_option_and_running_kept(self, worker_backend):
        job = submit()
        Job.objects.filter(pk=job.pk).update(
            created_at=timezone.now() - timedelta(days=2), status=Job.Status.RUNNING
        )
        out, _ = run("blastkit_cleanup", "--days", "1")
        assert "Deleted 0 job(s) older than 1 day(s) and 0 orphaned directories" in out

    def test_negative_days(self):
        with pytest.raises(CommandError):
            run("blastkit_cleanup", "--days", "-1")


class TestCheckdbFasta:
    def test_clean_fasta(self):
        out, _ = run("blastkit_checkdb", str(DATA / "nucl.fa"))
        assert "30 sequences" in out
        assert "-parse_seqids -out nucl" in out
        assert "No problems found." in out

    def test_duplicates(self):
        out, _ = run("blastkit_checkdb", str(DATA / "dup.fa"))
        assert "1 duplicate IDs: geneA" in out
        assert "Cannot use -parse_seqids" in out
        assert "makeblastdb -in" in out and "-parse_seqids -out" not in out

    def test_protein(self):
        out, _ = run("blastkit_checkdb", str(DATA / "prot.fa"))
        assert "(protein)" in out and "-dbtype prot" in out

    def test_problems(self, tmp_path):
        fasta = tmp_path / "bad.fa"
        long_id = "X" * 51
        fasta.write_text(
            "junk\n"
            f">{long_id}\nACGTACGTACGT\n"
            ">empty\n"
            ">sp|P1|NAME protein\nMKTAYIAKQRQISFVKSHFSRQ\n"
            ">ACGTACGTACGTAA\nACGTAC1GTACGTA\n"
            ">ok\nACGTACGT ACGTACGT\n"
        )
        out, _ = run("blastkit_checkdb", str(fasta))
        assert "Text before the first" in out
        assert "Mixed sequence types" in out
        assert "1 empty sequences: empty" in out
        assert "invalid characters in 1 sequences ('1')" in out
        assert "longer than 50 characters" in out
        assert "look like nucleotide sequence" in out
        assert "contain '|'" in out
        assert "Cannot use -parse_seqids" in out

    def test_many_examples_truncated(self, tmp_path):
        fasta = tmp_path / "many.fa"
        fasta.write_text("".join(f">d{i}\nACGTACGTAC\n>d{i}\nACGTACGTAC\n" for i in range(7)))
        out, _ = run("blastkit_checkdb", str(fasta))
        assert "(7 in total)" in out

    def test_no_records(self, tmp_path):
        fasta = tmp_path / "empty.fa"
        fasta.write_text("")
        with pytest.raises(CommandError, match="no FASTA records"):
            run("blastkit_checkdb", str(fasta))

    def test_not_found(self, tmp_path):
        with pytest.raises(CommandError, match="neither a FASTA file nor a BLAST database"):
            run("blastkit_checkdb", str(tmp_path / "nothing"))


@pytest.mark.blast
class TestCheckdbDatabase:
    def test_parse_seqids_database(self, blast_databases):
        out, _ = run("blastkit_checkdb", str(blast_databases / "nucl"))
        assert "nucleotide database" in out
        assert "30 sequences" in out
        assert "Built with -parse_seqids (first ID: lcl|seq01)" in out

    def test_database_without_seqids(self, blast_databases):
        out, _ = run("blastkit_checkdb", str(blast_databases / "dup"))
        assert "Built without -parse_seqids" in out

    def test_database_file_given(self, blast_databases):
        out, _ = run("blastkit_checkdb", str(blast_databases / "prot.pin"))
        assert "protein database" in out

    def test_unreadable_database(self, tmp_path):
        (tmp_path / "broken.nin").write_text("garbage")
        with pytest.raises(CommandError, match="Cannot open"):
            run("blastkit_checkdb", str(tmp_path / "broken"))


@pytest.mark.django_db
def test_admin_pages(admin_client, worker_backend):
    job = submit()
    response = admin_client.get("/admin/blastkit/job/")
    assert response.status_code == 200
    assert str(job.pk) in response.content.decode()
    response = admin_client.get(f"/admin/blastkit/job/{job.pk}/change/")
    assert response.status_code == 200
    assert admin_client.get("/admin/blastkit/job/add/").status_code == 403


def test_admin_duration():
    from blastkit.admin import JobAdmin

    job = Job(started_at=timezone.now() - timedelta(seconds=3), finished_at=timezone.now())
    assert JobAdmin.duration(None, job) == "3.0"
    assert JobAdmin.duration(None, Job()) == "-"
