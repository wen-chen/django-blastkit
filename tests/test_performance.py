"""Large result regression test (spec v0.2 section 5.5).

Runs a real search that produces a result of the reference size (10 queries, up to 500
hits each) and checks the server side of the result page against the 0.2 targets with a
50% margin.
"""

import gzip
import json
import os
import re
import subprocess
import time

import pytest

from blastkit import jobs, viewdata
from blastkit.databases import get_database
from blastkit.models import Job
from blastkit.programs import SearchParameters
from blastkit.sequences import parse_sequences
from tests import large
from tests.conftest import blast_bin

pytestmark = [pytest.mark.django_db, pytest.mark.blast]

# Spec v0.2 section 5.1 targets, plus 50%.
MAX_HTML_BYTES = 1_500_000
MAX_ELEMENTS = 37_500
MAX_REPORT_GZ_BYTES = 450_000
# Server time depends on the machine: shared CI runners are several times slower than a
# developer machine and vary, so the limit is only checked with BLASTKIT_PERF_STRICT=1
# (on a developer machine, and when accepting a release). The size and element limits
# above catch rendering too much, and are checked everywhere.
MAX_RENDER_SECONDS = 0.45
STRICT = os.environ.get("BLASTKIT_PERF_STRICT") == "1"


@pytest.fixture(scope="module")
def large_database(tmp_path_factory):
    directory = tmp_path_factory.mktemp("large")
    db_fasta, query_fasta = large.write(directory)
    subprocess.run(
        [
            blast_bin("makeblastdb"),
            "-in",
            str(db_fasta),
            "-dbtype",
            "nucl",
            "-parse_seqids",
            "-out",
            str(directory / "large"),
        ],
        check=True,
        capture_output=True,
    )
    return directory / "large", query_fasta.read_text()


@pytest.fixture
def large_job(large_database, blastkit_settings, settings, job_dir):
    path, queries = large_database
    databases = [
        *settings.BLASTKIT["DATABASES"],
        {
            "key": "large",
            "title": "Synthetic large",
            "path": path,
            "type": "nucleotide",
            "hit_url": "/seq/{id}/",
        },
    ]
    blastkit_settings(DATABASES=databases, JOB_BACKEND="inline", TIMEOUT=120)
    parameters = SearchParameters(program="blastn", task="blastn", evalue=10, max_target_seqs=500)
    job = jobs.submit(parse_sequences(queries), parameters, get_database("large"))
    job.refresh_from_db()
    assert job.status == Job.Status.DONE, job.error_detail
    return job


def test_reference_size(large_job):
    """The synthetic search is as large as the ZFLNC reference case."""
    data = json.loads(viewdata.report_path(large_job).read_text())
    hits = [len(q["hits"]) for q in data["queries"]]
    hsps = sum(len(h["hsps"]) for q in data["queries"] for h in q["hits"])
    assert max(hits) == 500
    assert 1_500 <= sum(hits) <= 2_500
    assert 2_500 <= hsps <= 5_000


def test_result_page(client, large_job):
    url = f"/blast/job/{large_job.pk}/"
    client.get(url)  # warm-up: templates compiled, view data already prepared
    timings = []
    for _ in range(5):
        start = time.perf_counter()
        client.get(url)
        timings.append(time.perf_counter() - start)
    seconds = min(timings)
    html = client.get(url).content.decode()
    elements = len(re.findall(r"<[a-zA-Z]", html))
    print(
        f"\nresult page: {len(html):,} bytes, {elements:,} elements, "
        f"best of 5: {seconds * 1000:.0f} ms"
    )
    assert len(html) <= MAX_HTML_BYTES
    assert elements <= MAX_ELEMENTS
    if STRICT:
        assert seconds <= MAX_RENDER_SECONDS


def test_report_size(client, large_job):
    response = client.get(f"/blast/job/{large_job.pk}/report.json", HTTP_ACCEPT_ENCODING="gzip")
    print(f"\nreport.json.gz: {len(response.content):,} bytes")
    assert response.status_code == 200
    assert len(response.content) <= MAX_REPORT_GZ_BYTES
    assert json.loads(gzip.decompress(response.content))["format"] == viewdata.FORMAT
