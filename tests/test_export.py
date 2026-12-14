"""HSPs as GFF3 and BED (spec v0.3 section 9)."""

import json
import shutil
from pathlib import Path

import pytest

from blastkit import export
from blastkit.downloads import Selected
from blastkit.models import Job
from tests.factories import submit

JSON_DIR = Path(__file__).parent / "data" / "json"
pytestmark = pytest.mark.django_db


def finish(job, sample):
    job.directory.mkdir(parents=True, exist_ok=True)
    shutil.copy(JSON_DIR / sample, job.json_path)
    job.status = Job.Status.DONE
    job.save()
    return job


@pytest.fixture
def worker(blastkit_settings, job_dir):
    blastkit_settings(JOB_BACKEND="worker")


@pytest.fixture
def blastn_job(worker):
    return finish(submit(), "blastn.json")


@pytest.fixture
def tblastx_job(worker):
    return finish(submit(program="tblastx"), "tblastx.json")


def text(response):
    return b"".join(response.streaming_content).decode()


def rows(content):
    return [line.split("\t") for line in content.splitlines() if not line.startswith("#")]


# -- GFF3 ------------------------------------------------------------------------------


def test_gff3(client, blastn_job):
    response = client.get(f"/blast/job/{blastn_job.pk}/hsps/gff3/", {"scope": "all"})
    assert response.status_code == 200
    assert response["Content-Disposition"] == (
        f'attachment; filename="blast-blastn-{str(blastn_job.pk)[:8]}-hsps.gff3"'
    )
    content = text(response)
    assert content.startswith("##gff-version 3\n")
    lines = rows(content)
    assert lines[0] == [
        "seq03",
        "blastkit",
        "match",
        "31",
        "330",
        "542.3",
        "+",
        ".",
        "ID=q1.hit1;Name=q_exact",
    ]
    assert lines[1] == [
        "seq03",
        "blastkit",
        "match_part",
        "31",
        "330",
        "542.3",
        "+",
        ".",
        "ID=q1.hit1.a;Parent=q1.hit1;Name=q_exact;Target=q_exact 1 300;"
        "evalue=4.15e-157;identity=100.0",
    ]
    # Minus strand: coordinates from small to large
    minus = [line for line in lines if line[0] == "seq12"]
    assert [[*line[3:5], line[6]] for line in minus] == [["1", "300", "-"], ["1", "300", "-"]]
    assert len(lines) == 6  # 3 hits with one HSP each


def test_gff3_frames(client, tblastx_job):
    content = text(client.get(f"/blast/job/{tblastx_job.pk}/hsps/gff3/", {"scope": "all"}))
    lines = rows(content)
    match = lines[0]
    assert match[2] == "match"
    parts = [line for line in lines if line[8].startswith("ID=q1.hit1.")]
    assert len(parts) == 7
    assert parts[0][8].startswith(
        "ID=q1.hit1.a;Parent=q1.hit1;Name=q_exact;Target=q_exact 3 299 -;"
    )
    assert parts[0][6] == "-"  # hit frame -2, though hit_from < hit_to
    strands = {part[6] for part in parts}
    assert match[6] == (strands.pop() if len(strands) == 1 else ".")
    assert match[3] == str(min(int(p[3]) for p in parts))
    assert match[4] == str(max(int(p[4]) for p in parts))


def test_selection_and_query(client, blastn_job):
    url = f"/blast/job/{blastn_job.pk}/hsps/gff3/"
    response = client.post(url, {"hits": "2.1"})
    assert 'hsps.gff3"' in response["Content-Disposition"]
    assert "-q3-hit1-hsps" in response["Content-Disposition"]
    assert [line[0] for line in rows(text(response))] == ["seq12", "seq12"]
    response = client.get(url, {"scope": "query", "query": "1"})
    assert "-q2-hsps" in response["Content-Disposition"]
    assert {line[0] for line in rows(text(response))} == {"seq07"}
    response = client.get(url)
    assert response.status_code == 400
    response = client.get(url, {"scope": "query", "query": "3"})
    assert response.status_code == 404  # q_none has no hits


def test_escaping():
    assert export.escape_seqid("chr1") == "chr1"
    assert export.escape_seqid("ref|NC_007112.7|") == "ref|NC_007112.7|"
    assert export.escape_seqid("a b/c>") == "a%20b%2Fc%3E"
    assert export.escape_attribute("a;b=c&d,e%f\tg\nh") == "a%3Bb%3Dc%26d%2Ce%25f%09g%0Ah"
    assert export.escape_attribute("ä") == "ä"
    job = Job(program="blastn", database_key="nucl")
    hit = {
        "num": 2,
        "id": "chr 1",
        "hsps": [[50.0, 1e-5, 9, 0, 0, 10, 1, 10, 20, 11, None, None, 0]],
    }
    lines = list(export.gff3(job, [Selected(0, "q;1", hit)]))
    assert lines[1].split("\t")[0] == "chr%201"
    assert lines[1].split("\t")[8] == "ID=q1.hit2;Name=q%3B1\n"
    assert "Target=q%3B1 1 10;" in lines[2]
    assert lines[2].split("\t")[3:5] == ["11", "20"]
    # A hit without HSPs is skipped
    assert list(export.gff3(job, [Selected(0, "q", {"num": 1, "id": "x", "hsps": []})])) == [
        "##gff-version 3\n"
    ]


# -- BED -------------------------------------------------------------------------------


def test_bed(client, blastn_job):
    response = client.get(f"/blast/job/{blastn_job.pk}/hsps/bed/", {"scope": "all"})
    assert response["Content-Disposition"].endswith('-hsps.bed"')
    content = text(response)
    assert content.splitlines()[0] == (
        "#chrom\tchromStart\tchromEnd\tname\tscore\tstrand\tevalue\tidentity"
    )
    assert rows(content) == [
        ["seq03", "30", "330", "q_exact|1a", "542", "+", "4.15e-157", "100.0"],
        ["seq07", "60", "460", "q_mut|1a", "619", "+", "8.89e-180", "94.2"],
        ["seq12", "0", "300", "q_rc|1a", "542", "-", "4.15e-157", "100.0"],
    ]


def test_bed_pieces():
    job = Job(program="tblastn", database_key="nucl")
    hsps = [[1500.4, 0.0, 0, 0, 0, 0, 1, 10, 30, 1, None, -1, 0]] * 28
    hit = {"num": 4, "id": "chr\t2", "hsps": hsps}
    lines = list(export.bed(job, [Selected(0, "q 1", hit)]))
    first = lines[1].rstrip("\n").split("\t")
    assert first == ["chr 2", "0", "30", "q 1|4a", "1000", "-", "0", "0.0"]
    assert lines[-1].split("\t")[3] == "q 1|4ab"
    assert export.hsp_label(25) == "z"
    assert export.hsp_label(26) == "aa"


# -- several databases, protein searches, the page and the API -------------------------


def test_several_databases():
    job = Job(program="blastn", database_key="a", database_keys=["a", "b"])
    hsp = [50.0, 1e-5, 9, 0, 0, 10, 1, 10, 11, 20, None, None, 0]
    selected = [
        Selected(0, "q", {"num": 1, "id": "x", "db": "a", "hsps": [hsp]}),
        Selected(0, "q", {"num": 2, "id": "y", "db": "b", "hsps": [hsp]}),
    ]
    gff = list(export.gff3(job, selected))
    assert gff[1].rstrip().endswith("ID=q1.hit1;Name=q;db=a")
    assert gff[4].rstrip().endswith(";identity=90.0;db=b")
    bed = list(export.bed(job, selected))
    assert bed[0].rstrip().endswith("\tidentity\tdb")
    assert bed[2].rstrip().endswith("\tb")


def test_protein_targets(client, worker):
    job = finish(submit(program="blastp", db="prot", query="query_prot.fa"), "blastp.json")
    assert not export.available(job)
    response = client.get(f"/blast/job/{job.pk}/hsps/bed/", {"scope": "all"})
    assert response.status_code == 404
    assert "only offered for searches of nucleotide sequences" in response.content.decode()
    html = client.get(f"/blast/job/{job.pk}/").content.decode()
    assert "HSPs (GFF3)" not in html
    assert "gff3" not in json.dumps(client.get(f"/blast/api/jobs/{job.pk}/").json())


def test_unknown_format_and_unfinished(client, worker):
    job = submit()
    assert client.get(f"/blast/job/{job.pk}/hsps/gtf/").status_code == 404
    response = client.get(f"/blast/job/{job.pk}/hsps/bed/", {"scope": "all"})
    assert response.status_code == 409


def test_result_page_and_api(client, blastn_job):
    html = client.get(f"/blast/job/{blastn_job.pk}/").content.decode()
    assert f'href="/blast/job/{blastn_job.pk}/hsps/gff3/?scope=all"' in html
    assert f'href="/blast/job/{blastn_job.pk}/hsps/bed/?scope=all"' in html
    assert 'data-bk-download="gff3"' in html
    assert 'data-bk-scope-link="bed"' in html
    page_data = json.loads(
        html.split('id="bk-result-data" type="application/json">')[1].split("<")[0]
    )
    assert page_data["sequences"]["gff3"] == f"/blast/job/{blastn_job.pk}/hsps/gff3/"
    data = client.get(f"/blast/api/jobs/{blastn_job.pk}/").json()
    assert data["urls"]["hsps"] == {
        "gff3": f"http://testserver/blast/job/{blastn_job.pk}/hsps/gff3/",
        "bed": f"http://testserver/blast/job/{blastn_job.pk}/hsps/bed/",
    }
