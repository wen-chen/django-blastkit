"""Hit sequences, aligned regions, alignments and the full table (spec v0.2 section 9)."""

import json
from pathlib import Path

import pytest
from django.core.cache import cache
from django.urls import reverse

from blastkit import downloads, jobs, runner, viewdata
from blastkit.databases import Database, DatabaseConfigError, get_database
from tests.factories import submit

DATA = Path(__file__).parent / "data"
pytestmark = pytest.mark.django_db


def fasta(text: str) -> dict[str, str]:
    """Header line -> sequence."""
    records, name = {}, None
    for line in text.splitlines():
        if line.startswith(">"):
            name = line[1:]
            records[name] = ""
        elif line.strip():
            records[name] += line.strip()
    return records


def first_word_records(path: Path) -> dict[str, str]:
    return {name.split()[0]: seq for name, seq in fasta(path.read_text()).items()}


@pytest.fixture(autouse=True)
def clear_cache():
    cache.clear()


# -- pure parts ----------------------------------------------------------------------

REPORT = {
    "queries": [
        {"index": 0, "id": "q1", "hits": [{"num": 1, "seqid": "a"}, {"num": 2, "seqid": "b"}]},
        {"index": 1, "id": "q2", "hits": [{"num": 1, "seqid": "a"}]},
        {"index": 2, "id": "q3", "hits": []},
    ]
}


class TestSelect:
    def test_references(self):
        assert downloads.parse_hit_references("0.1, 0.5,1.3,") == [(0, 1), (0, 5), (1, 3)]
        for bad in ("1", "a.1", "0.-1", "0.1.2", "", ","):
            with pytest.raises(downloads.DownloadError):
                downloads.parse_hit_references(bad)

    def test_scopes(self):
        everything = downloads.select(REPORT, scope="all")
        assert [(s.query, s.hit["num"]) for s in everything] == [(0, 1), (0, 2), (1, 1)]
        one = downloads.select(REPORT, scope="query", query="1")
        assert [(s.query_id, s.hit["num"]) for s in one] == [("q2", 1)]

    def test_hits_in_report_order(self):
        chosen = downloads.select(REPORT, hits="1.1,0.2,0.2")
        assert [(s.query, s.hit["num"]) for s in chosen] == [(0, 2), (1, 1)]

    @pytest.mark.parametrize(
        ("params", "status"),
        [
            ({"scope": "query", "query": "9"}, 400),
            ({"scope": "query", "query": "x"}, 400),
            ({"scope": "query", "query": "2"}, 404),  # a query without hits
            ({"scope": "nope"}, 400),
            ({}, 400),
            ({"hits": "0.9"}, 400),
        ],
    )
    def test_errors(self, params, status):
        with pytest.raises(downloads.DownloadError) as exc:
            downloads.select(REPORT, **params)
        assert exc.value.status == status

    def test_unique_by_sequence(self):
        hits = downloads.unique_hits(downloads.select(REPORT, scope="all"))
        assert [h["seqid"] for h in hits] == ["a", "b"]


def test_wrap_and_header():
    assert list(downloads.wrap("A" * 130)) == ["A" * 60 + "\n", "A" * 60 + "\n", "A" * 10 + "\n"]
    assert downloads.header("s1", "a gene", "10-1") == ">s1:10-1 a gene\n"
    assert downloads.header("s1") == ">s1\n"


class TestDatabaseOption:
    def test_values(self):
        base = {"key": "x", "title": "X", "path": "/tmp/x", "type": "nucleotide"}
        assert Database.from_config(base).sequences == "auto"
        assert Database.from_config({**base, "sequences": False}).sequences is False
        for bad in (True, "none", "direct"):
            with pytest.raises(DatabaseConfigError, match="sequences"):
                Database.from_config({**base, "sequences": bad})

    def test_disabled(self, blastkit_settings, settings):
        databases = [dict(d) for d in settings.BLASTKIT["DATABASES"]]
        databases[0]["sequences"] = False
        blastkit_settings(DATABASES=databases)
        database = get_database("nucl")
        assert downloads.sequence_mode(database) == downloads.NONE
        assert "does not offer" in downloads.mode_reason(database, downloads.NONE)


@pytest.mark.blast
class TestModes:
    def test_detected(self, blastkit_settings):
        assert downloads.sequence_mode(get_database("nucl")) == downloads.DIRECT
        assert downloads.sequence_mode(get_database("prot")) == downloads.DIRECT
        assert downloads.sequence_mode(get_database("dup")) == downloads.SCAN
        cache.clear()
        blastkit_settings(SEQUENCE_SCAN_MAX_BASES=100)
        assert downloads.sequence_mode(get_database("dup")) == downloads.NONE
        assert downloads.sequence_mode(get_database("nucl")) == downloads.DIRECT

    def test_cached_by_fingerprint(self, monkeypatch):
        database = get_database("nucl")
        assert downloads.sequence_mode(database) == downloads.DIRECT
        monkeypatch.setattr(runner, "database_info", lambda *a, **k: pytest.fail("not cached"))
        assert downloads.sequence_mode(database) == downloads.DIRECT


# -- downloads through the views -----------------------------------------------------


def url(job, name, *args):
    return reverse(f"blastkit:{name}", args=[job.pk, *args])


def no_temporary_files(job) -> bool:
    return not list(viewdata.view_dir(job).glob("tmp-*"))


@pytest.mark.blast
class TestFullSequences:
    def test_direct(self, client, job_dir):
        job = submit(task="blastn")
        response = client.get(url(job, "sequences", "full"), {"scope": "all"})
        assert response.status_code == 200
        assert response["Content-Disposition"] == (
            f'attachment; filename="blast-blastn-{str(job.pk)[:8]}-sequences.fa"'
        )
        text = b"".join(response.streaming_content).decode()
        assert all(len(line) <= 60 for line in text.splitlines() if not line.startswith(">"))
        records = fasta(text)
        truth = first_word_records(DATA / "nucl.fa")
        report = json.loads(viewdata.report_path(job).read_text())
        expected = {h["seqid"] for q in report["queries"] for h in q["hits"]}
        assert len(records) == len(expected) > 1  # one record per sequence
        for name, sequence in records.items():
            assert sequence == truth[name.split()[0]]
        assert no_temporary_files(job)

    def test_scan_without_seqids(self, client, job_dir):
        job = submit(db="dup", query="query_dup.fa", task="blastn")
        response = client.get(url(job, "sequences", "full"), {"scope": "query", "query": "0"})
        assert response.status_code == 200
        assert "-q1-sequences.fa" in response["Content-Disposition"]
        records = fasta(b"".join(response.streaming_content).decode())
        sequences = set(fasta((DATA / "dup.fa").read_text()).values())
        assert records and set(records.values()) <= sequences
        report = json.loads(viewdata.report_path(job).read_text())
        assert len(records) == len(report["queries"][0]["hits"])
        assert no_temporary_files(job)

    def test_single_hit_for_the_dialog(self, client, job_dir):
        job = submit(task="blastn")
        response = client.get(url(job, "sequence", 0, 1))
        assert response.status_code == 200
        assert response["Content-Type"].startswith("text/plain")
        assert "Content-Disposition" not in response
        text = b"".join(response.streaming_content).decode()
        assert text.count(">") == 1
        download = client.get(url(job, "sequence", 0, 1), {"download": "1"})
        assert "-q1-hit1.fa" in download["Content-Disposition"]
        missing = client.get(url(job, "sequence", 0, 999))
        assert missing.status_code == 400
        assert missing["Content-Type"].startswith("text/plain")

    def test_selected_by_post(self, client, job_dir):
        job = submit(task="blastn")
        response = client.post(url(job, "sequences", "full"), {"hits": "0.1,1.1"})
        assert response.status_code == 200
        assert "-selected-sequences.fa" in response["Content-Disposition"]
        assert b"".join(response.streaming_content).count(b">") >= 1

    def test_too_many(self, client, job_dir, blastkit_settings):
        job = submit(task="blastn")
        blastkit_settings(MAX_DOWNLOAD_SEQUENCES=1)
        response = client.get(url(job, "sequences", "full"), {"scope": "all"})
        assert response.status_code == 400
        assert b"At most 1 sequence" in response.content

    def test_database_changed(self, client, job_dir):
        job = submit(task="blastn")
        job.database_fingerprint = "0" * 16
        job.save()
        response = client.get(url(job, "sequences", "full"), {"scope": "all"})
        assert response.status_code == 409
        assert b"database has changed" in response.content
        # Aligned regions come from the result itself.
        assert client.get(url(job, "sequences", "aligned"), {"scope": "all"}).status_code == 200

    def test_disabled_database(self, client, job_dir, blastkit_settings, settings):
        job = submit(task="blastn")
        databases = [dict(d) for d in settings.BLASTKIT["DATABASES"]]
        databases[0]["sequences"] = False
        blastkit_settings(DATABASES=databases)
        response = client.get(url(job, "sequences", "full"), {"scope": "all"})
        assert response.status_code == 409
        assert b"aligned regions" in response.content

    def test_timeout(self, client, job_dir, monkeypatch):
        job = submit(task="blastn")

        def slow(*args, **kwargs):
            raise runner.BlastTimeoutError("timed out", command=["blastdbcmd"])

        monkeypatch.setattr(runner, "fetch_sequences", slow)
        response = client.get(url(job, "sequences", "full"), {"scope": "all"})
        assert response.status_code == 504
        assert no_temporary_files(job)

    def test_closed_before_reading_removes_files(self, job_dir):
        job = submit(task="blastn")
        report = downloads.load_report(job)
        lines = downloads.full_sequences(job, downloads.select(report, scope="all"))
        assert not no_temporary_files(job)
        lines.close()
        assert no_temporary_files(job)

    def test_unknown_kind_and_bad_request(self, client, job_dir):
        job = submit(task="blastn")
        assert client.get(url(job, "sequences", "other"), {"scope": "all"}).status_code == 404
        assert client.get(url(job, "sequences", "full"), {"hits": "x"}).status_code == 400


@pytest.mark.blast
class TestAlignedRegionsAndAlignments:
    def test_aligned_regions(self, client, job_dir):
        job = submit(task="blastn")
        response = client.get(url(job, "sequences", "aligned"), {"scope": "query", "query": "0"})
        assert response.status_code == 200
        assert "-q1-aligned.fa" in response["Content-Disposition"]
        records = fasta(b"".join(response.streaming_content).decode())
        report = json.loads(viewdata.report_path(job).read_text())
        alignments = json.loads(viewdata.alignments_path(job, 0).read_text())
        expected = []
        for hit, aligned in zip(report["queries"][0]["hits"], alignments["hits"], strict=True):
            for numbers, (_q, _m, hseq) in zip(hit["hsps"], aligned["hsps"], strict=True):
                name = f"{hit['id']}:{numbers[8]}-{numbers[9]} {hit['description']}".rstrip()
                expected.append((name, hseq.replace("-", "")))
        assert list(records.items()) == expected

    def test_minus_strand_coordinates(self, client, job_dir):
        job = submit(query="query_nucl.fa", task="blastn")
        report = json.loads(viewdata.report_path(job).read_text())
        minus = [
            (q["index"], h)
            for q in report["queries"]
            for h in q["hits"]
            if any(x[8] > x[9] for x in h["hsps"])
        ]
        if not minus:
            pytest.skip("no minus-strand hit in the sample")
        index, hit = minus[0]
        text = b"".join(
            client.get(
                url(job, "sequences", "aligned"), {"hits": f"{index}.{hit['num']}"}
            ).streaming_content
        ).decode()
        hsp = next(x for x in hit["hsps"] if x[8] > x[9])
        assert f">{hit['id']}:{hsp[8]}-{hsp[9]}" in text

    def test_alignment_fasta(self, client, job_dir):
        job = submit(task="blastn")
        response = client.get(url(job, "alignment_fasta"), {"hits": "0.1"})
        assert response.status_code == 200
        assert "-q1-hit1-alignments.fa" in response["Content-Disposition"]
        text = b"".join(response.streaming_content).decode()
        report = json.loads(viewdata.report_path(job).read_text())
        query = report["queries"][0]
        hit = query["hits"][0]
        blocks = text.strip("\n").split("\n\n")
        assert len(blocks) == len(hit["hsps"])
        first = blocks[0].splitlines()
        hsp = hit["hsps"][0]
        assert first[0] == f">{query['id']}:{hsp[6]}-{hsp[7]}"
        assert any(line == f">{hit['id']}:{hsp[8]}-{hsp[9]}" for line in first)
        aligned = json.loads(viewdata.alignments_path(job, 0).read_text())["hits"][0]["hsps"][0]
        assert "".join(first[1 : first.index(f">{hit['id']}:{hsp[8]}-{hsp[9]}")]) == aligned[0]

    def test_not_done(self, client, job_dir, blastkit_settings):
        blastkit_settings(JOB_BACKEND="worker")
        job = submit()
        response = client.get(url(job, "alignment_fasta"), {"scope": "all"})
        assert response.status_code == 409


@pytest.mark.blast
class TestFullTable:
    def test_header_and_columns(self, client, job_dir):
        job = submit(task="blastn")
        path = jobs.output_file(job, "tsv-full")
        lines = path.read_text().splitlines()
        assert lines[0].split("\t") == list(runner.FULL_TABLE_COLUMNS)
        assert len(lines) > 1
        assert all(len(line.split("\t")) == len(runner.FULL_TABLE_COLUMNS) for line in lines[1:])
        response = client.get(reverse("blastkit:download", args=[job.pk, "tsv-full"]))
        assert response.status_code == 200
        name = f'filename="blast-blastn-{str(job.pk)[:8]}-full.tsv"'
        assert name in response["Content-Disposition"]


@pytest.mark.blast
class TestResultPage:
    def page(self, client, job):
        response = client.get(reverse("blastkit:job", args=[job.pk]))
        assert response.status_code == 200
        return response.content.decode()

    def page_data(self, html):
        import re

        pattern = r'<script id="bk-result-data" type="application/json">(.*?)</script>'
        match = re.search(pattern, html)
        return json.loads(match.group(1))

    def test_links_and_data(self, client, job_dir):
        job = submit(task="blastn")
        html = self.page(client, job)
        full = reverse("blastkit:sequences", args=[job.pk, "full"])
        aligned = reverse("blastkit:sequences", args=[job.pk, "aligned"])
        alignment = reverse("blastkit:alignment_fasta", args=[job.pk])
        assert f'href="{full}?scope=all"' in html
        assert f'href="{aligned}?scope=all"' in html
        assert f'href="{alignment}?scope=all"' in html
        assert reverse("blastkit:download", args=[job.pk, "tsv-full"]) in html
        # Server-rendered cards link to one hit's sequence and alignment.
        assert reverse("blastkit:sequence", args=[job.pk, 0, 1]) + "?download=1" in html
        assert f'href="{alignment}?hits=0.1"' in html
        assert "data-bk-download-form" in html and "csrfmiddlewaretoken" in html
        data = self.page_data(html)["sequences"]
        assert data["mode"] == "direct" and data["reason"] == ""
        single = reverse("blastkit:sequence", args=[job.pk, 0, 0])
        assert data["single"] == single[: -len("0/0/")] + "{query}/{hit}/"
        assert data["full"] == full and data["alignments"] == alignment

    def test_none_mode(self, client, job_dir):
        job = submit(task="blastn")
        job.database_fingerprint = "0" * 16
        job.save()
        html = self.page(client, job)
        full = reverse("blastkit:sequences", args=[job.pk, "full"])
        assert f'href="{full}?scope=all"' not in html
        assert "data-bk-sequence-note" in html and "database has changed" in html
        assert "?download=1" not in html  # no FASTA links on the cards
        assert 'data-bk-unavailable="' in html
        assert self.page_data(html)["sequences"]["mode"] == "none"


# -- the remaining error paths -------------------------------------------------------


class TestErrorPaths:
    def test_too_many_references(self, monkeypatch):
        monkeypatch.setattr(downloads, "MAX_HIT_REFERENCES", 2)
        with pytest.raises(downloads.DownloadError):
            downloads.parse_hit_references("0.1,0.2,0.3")

    def test_reason_when_detected_as_unavailable(self):
        assert "not available" in downloads.mode_reason(None, downloads.NONE)
        assert downloads.mode_reason(None, downloads.DIRECT) == ""

    def test_database_info_failure_is_not_cached(self, monkeypatch):
        calls = []

        def broken(*args, **kwargs):
            calls.append(1)
            raise runner.BlastError("cannot read", command=["blastdbcmd"])

        monkeypatch.setattr(runner, "database_info", broken)
        database = get_database("nucl")
        assert downloads.sequence_mode(database) == downloads.NONE
        assert downloads.sequence_mode(database) == downloads.NONE
        assert len(calls) == 2

    def test_report_not_prepared(self, monkeypatch):
        monkeypatch.setattr(viewdata, "ensure", lambda job: False)
        with pytest.raises(downloads.DownloadError) as info:
            downloads.load_report(object())
        assert info.value.status == 409


@pytest.mark.blast
class TestFetchFailures:
    def selected(self, job):
        return downloads.select(downloads.load_report(job), scope="all")

    def test_direct_count_mismatch(self, job_dir, monkeypatch):
        job = submit(task="blastn")
        real = runner.fetch_sequences

        def short(database, db_type, output, **kwargs):
            real(database, db_type, output, **kwargs)
            lines = Path(output).read_text().splitlines()
            Path(output).write_text("\n".join(lines[:-1]) + "\n")

        monkeypatch.setattr(runner, "fetch_sequences", short)
        with pytest.raises(downloads.DownloadError) as info:
            list(downloads.full_sequences(job, self.selected(job)))
        assert info.value.status == 500
        assert no_temporary_files(job)

    def test_blast_error(self, job_dir, monkeypatch):
        job = submit(task="blastn")

        def broken(*args, **kwargs):
            raise runner.BlastError("failed", command=["blastdbcmd"])

        monkeypatch.setattr(runner, "fetch_sequences", broken)
        with pytest.raises(downloads.DownloadError) as info:
            list(downloads.full_sequences(job, self.selected(job)))
        assert info.value.status == 500

    def test_scan_needs_local_ids(self, job_dir, monkeypatch):
        job = submit(task="blastn")
        monkeypatch.setattr(downloads, "sequence_mode", lambda database: downloads.SCAN)
        with pytest.raises(downloads.DownloadError) as info:
            list(downloads.full_sequences(job, self.selected(job)))
        assert info.value.status == 500

    def test_alignments_of_several_hits_and_hsps(self, job_dir):
        job = submit(task="blastn")
        report = downloads.load_report(job)
        selected = downloads.select(report, scope="all")
        text = "".join(downloads.alignment_fasta(job, selected))
        hsps = sum(len(item.hit["hsps"]) for item in selected)
        assert text.count("\n\n") == hsps - 1
        # two items of the same query: its alignments are read once
        same = [selected[0], selected[0]]
        assert "".join(downloads.alignment_fasta(job, same)).count(">") == 2 * sum(
            len(item.hit["hsps"]) for item in same
        )
