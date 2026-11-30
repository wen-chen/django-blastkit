import os
import shutil
import subprocess
from pathlib import Path

import pytest
from django.conf import settings

DATA_DIR = Path(__file__).parent / "data"


def blast_bin(name: str) -> str | None:
    bin_dir = settings.BLASTKIT.get("BLAST_BIN_DIR")
    path = str(Path(bin_dir) / name) if bin_dir else name
    return shutil.which(path)


HAVE_BLAST = blast_bin("blastn") is not None and blast_bin("makeblastdb") is not None


def pytest_report_header(config):
    where = settings.BLASTKIT.get("BLAST_BIN_DIR") or "PATH"
    if HAVE_BLAST:
        return f"blastkit: BLAST+ found ({where}); 'blast' tests will run"
    return (
        f"blastkit: BLAST+ NOT found ({where}); 'blast' tests will be skipped. "
        "Set BLASTKIT_TEST_BLAST_BIN_DIR."
    )


def pytest_collection_modifyitems(config, items):
    if HAVE_BLAST:
        return
    skip = pytest.mark.skip(reason="NCBI BLAST+ not available")
    for item in items:
        if "blast" in item.keywords:
            item.add_marker(skip)


def build_databases(target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    makeblastdb = blast_bin("makeblastdb")
    for fasta, dbtype, name, parse in (
        ("nucl.fa", "nucl", "nucl", True),
        ("prot.fa", "prot", "prot", True),
        ("dup.fa", "nucl", "dup", False),
    ):
        command = [
            makeblastdb,
            "-in",
            str(DATA_DIR / fasta),
            "-dbtype",
            dbtype,
            "-out",
            str(target / name),
        ]
        if parse:
            command.append("-parse_seqids")
        subprocess.run(
            command,
            check=True,
            capture_output=True,
            env={**os.environ, "BLAST_USAGE_REPORT": "false"},
        )


@pytest.fixture(scope="session", autouse=True)
def blast_databases():
    """Build the test BLAST databases once per session (when BLAST+ is available)."""
    if HAVE_BLAST:
        build_databases(settings.TEST_DB_DIR)
    yield settings.TEST_DB_DIR
    shutil.rmtree(settings.TEST_WORK_DIR, ignore_errors=True)


@pytest.fixture
def job_dir(tmp_path, settings):
    """Give each test its own JOB_DIR."""
    blastkit = dict(settings.BLASTKIT)
    blastkit["JOB_DIR"] = tmp_path / "jobs"
    settings.BLASTKIT = blastkit
    return tmp_path / "jobs"


@pytest.fixture
def blastkit_settings(settings):
    """Return a function that updates BLASTKIT keys for one test."""

    def update(**values):
        blastkit = dict(settings.BLASTKIT)
        blastkit.update(values)
        settings.BLASTKIT = blastkit
        return blastkit

    return update
