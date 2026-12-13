"""Large result regression test (spec v0.2 section 5.5).

Runs a real search that produces a result of the reference size (10 queries, up to 500
hits each) and checks the server side of the result page against the 0.2 targets with a
50% margin.
"""

import gzip
import json
import re
import subprocess
import sys
import time

import pytest
from django.template import Context, Template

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
MAX_RENDER_SECONDS = 0.45  # on a developer machine; see _calibration()
# CI machines are slower and vary, so the timing check compares the page with a fixed
# template workload measured alternately in the same run. The page takes about 2.0 times
# the calibration (68 ms against 34 ms on a developer machine); the limit adds 50%.
MAX_RENDER_RATIO = 3.0
MAX_REPORT_GZ_BYTES = 450_000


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


def _coverage_active() -> bool:
    """Line tracing slows blastkit's own code far more than the calibration workload.

    CI runs the BLAST tests a second time without coverage, where the time is checked.
    """
    if sys.gettrace() is not None:
        return True
    monitoring = getattr(sys, "monitoring", None)
    return monitoring is not None and monitoring.get_tool(monitoring.COVERAGE_ID) is not None


def _seconds(func):
    start = time.perf_counter()
    func()
    return time.perf_counter() - start


def _calibration_workload():
    """A plain 4,000-row table: how fast this machine renders templates."""
    template = Template(
        "{% for r in rows %}<tr><td>{{ r.a }}</td><td>{{ r.b|floatformat:1 }}</td>"
        '<td class="x">{{ r.c|default:"-" }}</td></tr>{% endfor %}'
    )
    rows = [{"a": f"id{i}", "b": i / 7, "c": "" if i % 3 else "text"} for i in range(4000)]
    context = Context({"rows": rows})
    return lambda: template.render(context)


def test_result_page(client, large_job):
    url = f"/blast/job/{large_job.pk}/"
    client.get(url)  # warm-up: templates compiled, view data already prepared
    calibrate = _calibration_workload()
    calibrate()
    # Alternate the two so a busy moment affects both; keep the best of each.
    page_times, calibration_times = [], []
    for _ in range(5):
        page_times.append(_seconds(lambda: client.get(url)))
        calibration_times.append(_seconds(calibrate))
    seconds, calibration = min(page_times), min(calibration_times)
    html = client.get(url).content.decode()
    elements = len(re.findall(r"<[a-zA-Z]", html))
    print(
        f"\nresult page: {len(html):,} bytes, {elements:,} elements, "
        f"best of 5: {seconds * 1000:.0f} ms ({seconds / calibration:.2f}x calibration "
        f"of {calibration * 1000:.0f} ms)"
    )
    assert len(html) <= MAX_HTML_BYTES
    assert elements <= MAX_ELEMENTS
    if not _coverage_active():
        assert seconds / calibration <= MAX_RENDER_RATIO


def test_report_size(client, large_job):
    response = client.get(f"/blast/job/{large_job.pk}/report.json", HTTP_ACCEPT_ENCODING="gzip")
    print(f"\nreport.json.gz: {len(response.content):,} bytes")
    assert response.status_code == 200
    assert len(response.content) <= MAX_REPORT_GZ_BYTES
    assert json.loads(gzip.decompress(response.content))["format"] == viewdata.FORMAT
