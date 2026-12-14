"""``django-blastkit serve`` (spec v0.3 section 3)."""

import http.cookiejar
import io
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pytest
from django.conf import settings as django_settings
from django.core.signals import request_finished, request_started
from django.db import close_old_connections
from django.test import RequestFactory

from blastkit import jobs, runner, serve
from blastkit.models import Job
from tests.factories import submit

NUC = ">tx1 first\nACGTACGTACGTAGCTAGCTAGCATCGATCGATTGACCGTAGGCTAGCTAGGATCGATCGTAG\n"
PROT = ">p1\nMEEPQSDPSVEPPLSQETFSDLWKLLPENNVLSPLPSQAMDDLMLSPDDIEQWFTEDPGP\n"


def test_database_key():
    taken = set()
    assert serve.database_key("proteins/swiss prot", taken) == "proteins-swiss-prot"
    assert serve.database_key("proteins/swiss.prot", taken) == "proteins-swiss-prot-2"
    assert serve.database_key("...", taken) == "db"


def test_secret_key_is_private_and_kept(tmp_path):
    key = serve.secret_key(tmp_path)
    assert len(key) > 50
    assert stat.S_IMODE((tmp_path / "secret_key").stat().st_mode) == 0o600
    assert serve.secret_key(tmp_path) == key


def test_settings(tmp_path):
    values = serve.django_settings(
        data_dir=tmp_path, blast_bin="/opt/blast", threads=4, timeout=60, title="Lab BLAST"
    )
    assert values["DEBUG"] is False
    assert values["DATABASES"]["default"]["NAME"] == tmp_path / "blastkit.sqlite3"
    blastkit = values["BLASTKIT"]
    assert (blastkit["JOB_BACKEND"], blastkit["THREADS"], blastkit["TIMEOUT"]) == ("worker", 4, 60)
    assert blastkit["JOB_DIR"] == tmp_path / "jobs"
    assert values["BLASTKIT_SERVE"]["title"] == "Lab BLAST"
    assert blastkit["LOAD_BOOTSTRAP"] is True  # the page frame is not the default one


def test_context(settings):
    settings.BLASTKIT_SERVE = {"title": "Lab BLAST"}
    request = RequestFactory().get("/")
    assert serve.context(request) == {"blastkit_serve": {"title": "Lab BLAST"}}


def test_found_settings_entry(tmp_path):
    found = serve.Found("a", "A", tmp_path / "a", "protein", 1234, 56789, "sub/a")
    entry = found.settings_entry()
    assert entry["path"] == tmp_path / "a" and entry["type"] == "protein"
    assert entry["description"] == "1,234 sequences, 56,789 letters (sub/a)"


def test_application_serves_static_files(settings):
    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": "/static/blastkit/blastkit.css",
        "SERVER_NAME": "testserver",
        "SERVER_PORT": "80",
        "wsgi.url_scheme": "http",
        "wsgi.input": io.BytesIO(),
    }
    settings.STATIC_URL = "/static/"
    statuses = []
    # Like Django's test client: no database connection handling around the request.
    request_started.disconnect(close_old_connections)
    request_finished.disconnect(close_old_connections)
    try:
        body = serve.application()(environ, lambda status, headers: statuses.append(status))
        content = b"".join(body)
        body.close()
    finally:
        request_started.connect(close_old_connections)
        request_finished.connect(close_old_connections)
    assert statuses == ["200 OK"]
    assert b"--bk-" in content


def test_build_missing_reports_failures(tmp_path, monkeypatch):
    fasta = tmp_path / "x.fa"
    fasta.write_text("")
    lines = []
    discovery = serve.Discovery(unbuilt=[fasta])
    assert serve.build_missing(discovery, tmp_path, tmp_path / ".blastkit", lines.append) == 0
    assert "could not build" in lines[0] and "no FASTA records" in lines[0]


@pytest.mark.django_db
def test_worker_runs_queued_jobs(job_dir, blastkit_settings, monkeypatch):
    blastkit_settings(JOB_BACKEND="worker")
    worker = serve.Worker(poll_interval=0.01)
    done = []

    def execute(pk):
        done.append(pk)
        if len(done) == 2:
            worker.stop()
        return pk

    monkeypatch.setattr(jobs, "execute", execute)
    monkeypatch.setattr(serve.Worker, "cleanup", lambda self: None)
    # The loop runs in this thread, inside the test's transaction: closing the connection
    # there (a no-op for SQLite in memory) would break every later query on PostgreSQL.
    monkeypatch.setattr("django.db.close_old_connections", lambda: None)
    first, second = submit(), submit()
    safety = threading.Timer(10, worker.stop)  # never hang the test run
    safety.start()
    try:
        worker.run()  # returns after stop()
    finally:
        safety.cancel()
    assert done == [first.pk, second.pk] and worker.processed == 2


def test_worker_survives_errors(monkeypatch, caplog):
    worker = serve.Worker(poll_interval=0.01)
    calls = []

    def fail(name):
        calls.append(name)
        if len(calls) == 2:
            worker.stop()
        raise RuntimeError("database is locked")

    monkeypatch.setattr(jobs, "run_next", fail)
    monkeypatch.setattr(serve.Worker, "cleanup", lambda self: None)
    monkeypatch.setattr(jobs, "recover_interrupted", lambda: 0)  # no database in the thread
    worker.start()
    worker.join(10)
    assert len(calls) == 2 and not worker.is_alive()
    assert "worker thread failed" in caplog.text


def test_display_title(tmp_path):
    path = tmp_path / "zflnc"
    assert serve.display_title("Zv9_lncRNA.fa", path) == "zflnc"
    assert serve.display_title("/data/x/transcripts", path) == "zflnc"
    assert serve.display_title("  ", path) == "zflnc"
    assert serve.display_title("ZFLNC lncRNAs", path) == "ZFLNC lncRNAs"


@pytest.mark.django_db
def test_worker_cleanup_once_a_day(job_dir, monkeypatch):
    deleted = []
    monkeypatch.setattr(jobs, "delete_job", deleted.append)
    job = submit()
    Job.objects.filter(pk=job.pk).update(created_at=job.created_at.replace(year=2000))
    worker = serve.Worker()
    worker.cleanup()
    worker.cleanup()  # not again within a day
    assert [j.pk for j in deleted] == [job.pk]


# -- with BLAST+ ------------------------------------------------------------------------


def _makedb(fasta: Path, out: Path, dbtype: str = "nucl", seqids: bool = True) -> None:
    command = [
        runner.executable("makeblastdb"),
        "-in",
        str(fasta),
        "-dbtype",
        dbtype,
        "-out",
        str(out),
    ]
    subprocess.run(command + (["-parse_seqids"] if seqids else []), check=True, capture_output=True)


@pytest.fixture
def folder(tmp_path):
    """dbs/ with a nucleotide database, a protein database in a subfolder (built from a
    FASTA file of another name), FASTA files with and without databases, and a hidden
    folder that is not searched for FASTA files."""
    root = tmp_path / "dbs"
    (root / "proteins").mkdir(parents=True)
    (root / ".hidden").mkdir()
    (root / "transcripts.fa").write_text(NUC)
    _makedb(root / "transcripts.fa", root / "transcripts")
    (root / "proteins" / "uniprot_2026.fasta").write_text(PROT)
    _makedb(root / "proteins" / "uniprot_2026.fasta", root / "proteins" / "swissprot", "prot")
    (root / "new.fa.gz").write_bytes(__import__("gzip").compress(NUC.encode()))
    (root / ".hidden" / "skip.fa").write_text(NUC)
    return root


@pytest.mark.blast
def test_discover(folder, tmp_path):
    data = folder / ".blastkit"
    found = serve.discover(folder, data)
    keys = [(d.key, d.type, d.title, d.sequences) for d in found.databases]
    assert keys == [
        ("proteins-swissprot", "protein", "swissprot", 1),
        ("transcripts", "nucleotide", "transcripts", 1),
    ]
    # The title tells which FASTA file the protein database was built from.
    assert found.unbuilt == [folder / "new.fa.gz"]

    lines = []
    assert serve.build_missing(found, folder, data, lines.append) == 1
    assert "built" in lines[0]
    found = serve.discover(folder, data)
    assert [d.key for d in found.databases] == ["new", "proteins-swissprot", "transcripts"]
    assert found.databases[0].path == (data / "databases" / "new").resolve()
    assert found.unbuilt == []

    # A data folder outside the database folder is searched too.
    outside = tmp_path / "data"
    (outside / "databases").mkdir(parents=True)
    shutil.copytree(data / "databases", outside / "databases", dirs_exist_ok=True)
    shutil.rmtree(data)
    found = serve.discover(folder, outside)
    assert [d.key for d in found.databases] == ["new", "proteins-swissprot", "transcripts"]


@pytest.mark.blast
def test_discover_skips_volumes(tmp_path):
    root = tmp_path / "dbs"
    root.mkdir()
    (root / "a.fa").write_text(NUC)
    _makedb(root / "a.fa", root / "big.00")
    _makedb(root / "a.fa", root / "big.01")
    subprocess.run(
        [
            runner.executable("blastdb_aliastool"),
            "-dblist",
            "big.00 big.01",
            "-dbtype",
            "nucl",
            "-out",
            "big",
            "-title",
            "Big",
        ],
        cwd=root,
        check=True,
        capture_output=True,
    )
    found = serve.discover(root, root / ".blastkit")
    assert [(d.key, d.title, d.sequences) for d in found.databases] == [("big", "Big", 2)]


# -- the command, in a subprocess ---------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _serve(*args, env=None):
    env = {**os.environ, **(env or {})}
    env.pop("DJANGO_SETTINGS_MODULE", None)
    bin_dir = django_settings.BLASTKIT.get("BLAST_BIN_DIR") or ""
    command = [sys.executable, "-m", "blastkit.cli"]
    if bin_dir:
        command += ["--blast-bin", bin_dir]
    return subprocess.Popen(
        [*command, "serve", *map(str, args)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def _finish(process, timeout=30) -> str:
    out, _ = process.communicate(timeout=timeout)
    return out


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["missing-folder"], "is not a folder"),
        ([".", "--threads", "0"], "must be at least 1"),
    ],
)
def test_serve_argument_errors(tmp_path, args, message):
    process = _serve(*args)
    assert message in _finish(process)
    assert process.returncode == 2


def test_serve_without_blast(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "DJANGO_SETTINGS_MODULE"}
    command = [sys.executable, "-m", "blastkit.cli", "--blast-bin", str(tmp_path), "serve"]
    run = subprocess.run(
        [*command, str(tmp_path)], env=env, capture_output=True, text=True, timeout=60
    )
    assert "BLAST+ was not found" in run.stderr and run.returncode == 2


def test_serve_data_folder_not_writable(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    process = _serve(tmp_path, "--data", blocker / "data")
    assert "choose a folder with --data" in _finish(process)
    assert process.returncode == 2


@pytest.mark.blast
def test_serve_empty_folder(tmp_path):
    (tmp_path / "x.fa").write_text(NUC)
    process = _serve(tmp_path)
    out = _finish(process)
    assert "FASTA files without a database" in out and "x.fa" in out
    assert "no BLAST databases" in out and process.returncode == 2


@pytest.mark.blast
def test_serve_searches(folder):
    port = _free_port()
    # 127.0.0.2 is this computer too, but not one of the addresses that need no warning.
    process = _serve(
        folder,
        "--build",
        "--port",
        port,
        "--title",
        "Lab BLAST",
        "--host",
        "127.0.0.2",
        "--verbose",
    )
    base = f"http://127.0.0.2:{port}/"
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    try:
        page = ""
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                page = opener.open(base, timeout=5).read().decode()
                break
            except OSError:
                time.sleep(0.3)
        assert "Lab BLAST" in page and 'value="new"' in page
        assert "vendor/bootstrap.min.css" in page
        assert opener.open(base + "static/blastkit/blastkit.css", timeout=5).status == 200
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page).group(1)
        form = {
            "csrfmiddlewaretoken": token,
            "sequence": NUC,
            "database": "transcripts",
            "evalue": "0.001",
            "max_target_seqs": "50",
            "preset": "normal",
        }
        request = urllib.request.Request(
            base, data=urllib.parse.urlencode(form).encode(), headers={"Referer": base}
        )
        response = opener.open(request, timeout=10)
        job_url = response.url
        assert "/job/" in job_url
        status = ""
        while time.monotonic() < deadline and status != "done":
            time.sleep(0.3)
            status = opener.open(job_url + "status.json", timeout=5).read().decode()
            status = re.search(r'"status": "(\w+)"', status).group(1)
            assert status != "failed"
        tsv = opener.open(job_url + "download/tsv/", timeout=5).read().decode()
        assert tsv.startswith("tx1\ttx1\t100.000")
    finally:
        process.send_signal(signal.SIGINT)  # Ctrl+C
        out = _finish(process)
    assert process.returncode == 0
    assert "built" in out and f"Serving on {base}" in out and "Stopping..." in out
    assert "Anyone who can reach this computer" in out
    assert '"GET /static/blastkit/blastkit.css HTTP/1.1" 200' in out  # --verbose
    assert (folder / ".blastkit" / "databases" / "new.nin").exists()

    # The port is taken now.
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", port))
        sock.listen()
        process = _serve(folder, "--port", port)
        assert "already in use" in _finish(process)
    process = _serve(folder, "--host", "no-such-host.invalid")
    assert "cannot listen on no-such-host.invalid:8000" in _finish(process)
    assert process.returncode == 2


FAKE_BLASTDBCMD = """#!/bin/sh
if [ -n "$FAKE_FAIL" ]; then echo "BLAST Database error: broken" >&2; exit 2; fi
printf '%s/fake\\tNucleotide\\tFake\\t1\\t10\\n' "$FAKE_ROOT"
"""


@pytest.mark.parametrize(
    ("fail", "code", "message"),
    [
        ("1", 2, "could not open the BLAST database (exit code 2)\nBLAST Database error: broken"),
        ("", 1, "Error: BLAST+ programs not found"),
    ],
)
def test_serve_problems(tmp_path, fail, code, message):
    """Fake BLAST+ programs: listing the databases fails, or the system checks fail."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "blastn").write_text("#!/bin/sh\necho 'blastn: 2.10.0+'\n")
    (bin_dir / "blastdbcmd").write_text(FAKE_BLASTDBCMD)
    for script in bin_dir.iterdir():
        script.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != "DJANGO_SETTINGS_MODULE"}
    env.update(FAKE_FAIL=fail, FAKE_ROOT=str(tmp_path))
    command = [sys.executable, "-m", "blastkit.cli", "--blast-bin", str(bin_dir), "serve"]
    run = subprocess.run(
        [*command, str(tmp_path)], env=env, capture_output=True, text=True, timeout=60
    )
    assert run.returncode == code
    assert message in run.stdout + run.stderr
