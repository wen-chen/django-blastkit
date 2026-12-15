import json
import os
import stat
from pathlib import Path

import pytest
from django.conf import settings as django_settings

from blastkit import runner
from blastkit.programs import SearchParameters

DATA = Path(__file__).parent / "data"


def db(name):
    return django_settings.TEST_DB_DIR / name


def fake_program(tmp_path, name, script):
    path = tmp_path / name
    path.write_text("#!/bin/sh\n" + script)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


class TestExecutable:
    def test_bin_dir(self):
        assert runner.executable("blastn", "/opt/blast/bin") == "/opt/blast/bin/blastn"

    def test_rejects_odd_names(self):
        with pytest.raises(ValueError):
            runner.executable("../blastn", "/x")

    def test_path_fallback(self, monkeypatch):
        monkeypatch.setenv("PATH", "/nonexistent")
        assert runner.executable("blastn", "") == "blastn"
        assert runner.find_executable("blastn", "") is None

    def test_parse_version(self):
        assert runner.parse_version("2.17.0+") == (2, 17, 0)
        assert runner.parse_version("2.9.0") < (2, 12, 0)


class TestFakePrograms:
    """Error handling, without needing BLAST+."""

    def test_not_found(self, tmp_path, blastkit_settings):
        blastkit_settings(BLAST_BIN_DIR=str(tmp_path))
        with pytest.raises(runner.BlastNotFoundError) as info:
            runner.run_search(
                "blastn", [], query=tmp_path / "q", database=tmp_path / "d", archive=tmp_path / "a"
            )
        assert "Command:" in info.value.detail

    def test_not_executable(self, tmp_path, blastkit_settings):
        (tmp_path / "blastn").write_text("x")
        blastkit_settings(BLAST_BIN_DIR=str(tmp_path))
        with pytest.raises(runner.BlastNotFoundError, match="not executable"):
            runner.run_search(
                "blastn", [], query=tmp_path / "q", database=tmp_path / "d", archive=tmp_path / "a"
            )

    def test_timeout(self, tmp_path, blastkit_settings):
        fake_program(tmp_path, "blastn", "sleep 5\n")
        blastkit_settings(BLAST_BIN_DIR=str(tmp_path))
        with pytest.raises(runner.BlastTimeoutError):
            runner.run_search(
                "blastn",
                [],
                query=tmp_path / "q",
                database=tmp_path / "d",
                archive=tmp_path / "a",
                timeout=0.5,
            )

    def test_nonzero_exit(self, tmp_path, blastkit_settings):
        fake_program(tmp_path, "blastn", "echo 'bad option' >&2\nexit 1\n")
        blastkit_settings(BLAST_BIN_DIR=str(tmp_path))
        with pytest.raises(runner.BlastFailedError) as info:
            runner.run_search(
                "blastn", [], query=tmp_path / "q", database=tmp_path / "d", archive=tmp_path / "a"
            )
        assert info.value.returncode == 1
        assert "bad option" in info.value.detail

    def test_database_error(self, tmp_path, blastkit_settings):
        fake_program(tmp_path, "blastn", "echo 'BLAST Database error: x' >&2\nexit 2\n")
        blastkit_settings(BLAST_BIN_DIR=str(tmp_path))
        with pytest.raises(runner.BlastDatabaseError):
            runner.run_search(
                "blastn", [], query=tmp_path / "q", database=tmp_path / "d", archive=tmp_path / "a"
            )

    def test_stderr_with_exit_zero_is_success(self, tmp_path, blastkit_settings, caplog):
        fake_program(tmp_path, "blastn", "echo 'Warning: something' >&2\nexit 0\n")
        blastkit_settings(BLAST_BIN_DIR=str(tmp_path))
        caplog.set_level("INFO", logger="blastkit")
        result = runner.run_search(
            "blastn", [], query=tmp_path / "q", database=tmp_path / "d", archive=tmp_path / "a"
        )
        assert result.returncode == 0
        assert "Warning: something" in result.stderr
        assert "finished with warnings" in caplog.text

    def test_unknown_program(self, tmp_path):
        with pytest.raises(ValueError):
            runner.run_search(
                "makeblastdb", [], query=tmp_path, database=tmp_path, archive=tmp_path
            )

    def test_version_unparseable(self, tmp_path):
        fake_program(tmp_path, "blastn", "echo nonsense\n")
        assert runner.blast_version(tmp_path) is None

    def test_database_info_without_blastdbcmd(self, tmp_path, blastkit_settings):
        blastkit_settings(BLAST_BIN_DIR=str(tmp_path))
        with pytest.raises(runner.BlastNotFoundError):
            runner._first_line([str(tmp_path / "blastdbcmd")], timeout=5)

    def test_version_missing(self, tmp_path):
        assert runner.blast_version(tmp_path) is None


@pytest.mark.blast
class TestRealBlast:
    def test_version(self):
        assert runner.blast_version() == "2.17.0+" or runner.parse_version(
            runner.blast_version()
        ) >= (2, 12, 0)

    @pytest.mark.parametrize(
        ("program", "query", "database"),
        [
            ("blastn", "query_nucl.fa", "nucl"),
            ("blastp", "query_prot.fa", "prot"),
            ("blastx", "query_nucl.fa", "prot"),
            ("tblastn", "query_prot.fa", "nucl"),
            ("tblastx", "query_nucl.fa", "nucl"),
        ],
    )
    def test_search_and_format(self, tmp_path, program, query, database):
        params = SearchParameters(program=program).validate()
        archive = tmp_path / "result.asn"
        runner.run_search(
            program,
            params.build_arguments(),
            query=DATA / query,
            database=db(database),
            archive=archive,
        )
        assert archive.stat().st_size > 0
        out = tmp_path / "result.json"
        runner.format_archive(archive, "json", out, database=db(database))
        data = json.loads(out.read_text())
        assert data["BlastOutput2"][0]["report"]["program"] == program
        hits = data["BlastOutput2"][0]["report"]["results"]["search"]["hits"]
        assert hits, f"{program} found no hits"

    @pytest.mark.parametrize("fmt", ["tsv", "xml", "txt"])
    def test_other_formats(self, tmp_path, fmt):
        params = SearchParameters(program="blastn", task="blastn").validate()
        archive = tmp_path / "result.asn"
        runner.run_search(
            "blastn",
            params.build_arguments(),
            query=DATA / "query_nucl.fa",
            database=db("nucl"),
            archive=archive,
        )
        out = tmp_path / f"result.{fmt}"
        runner.format_archive(archive, fmt, out, database=db("nucl"))
        text = out.read_text()
        assert {"tsv": "q_exact\tseq03", "xml": "<BlastOutput>", "txt": "BLASTN 2.17.0"}[
            fmt
        ] in text
        # Only the database's name, not where it is on the server.
        assert str(db("nucl").parent) not in text
        if fmt == "xml":
            assert "<BlastOutput_db>nucl</BlastOutput_db>" in text

    def test_archive_with_full_path(self, tmp_path):
        """Archives of versions before 0.3.0 name the database by its full path."""
        archive = tmp_path / "result.asn"
        command = [
            runner.executable("blastn"),
            *SearchParameters(program="blastn").validate().build_arguments(),
            "-query",
            str(DATA / "query_nucl.fa"),
            "-db",
            str(db("nucl")),
            "-out",
            str(archive),
            "-outfmt",
            runner.ARCHIVE_FORMAT,
        ]
        assert runner._run(command, 60).returncode == 0
        out = tmp_path / "result.tsv"
        runner.format_archive(archive, "tsv", out, database=db("nucl"))
        assert "q_exact\tseq03" in out.read_text()

    def test_relative_paths(self, tmp_path, monkeypatch):
        """Paths are made absolute, since BLAST+ runs in the database's directory."""
        monkeypatch.chdir(tmp_path)
        params = SearchParameters(program="blastn").validate()
        runner.run_search(
            "blastn",
            params.build_arguments(),
            query=Path(os.path.relpath(DATA / "query_nucl.fa")),
            database=Path(os.path.relpath(db("nucl"))),
            archive=Path("result.asn"),
        )
        runner.format_archive(
            Path("result.asn"), "tsv", Path("out.tsv"), database=Path(os.path.relpath(db("nucl")))
        )
        assert "q_exact\tseq03" in (tmp_path / "out.tsv").read_text()

    def test_presets_run_for_every_task(self, tmp_path):
        """Every program x task x preset combination is accepted by BLAST+ (spec section 3)."""
        from blastkit.programs import PRESETS, PROGRAMS

        short = tmp_path / "short.fa"
        short.write_text((DATA / "query_nucl.fa").read_text().split(">")[1].join([">", ""]))
        queries = {"nucleotide": short, "protein": DATA / "query_prot.fa"}
        dbs = {"nucleotide": db("nucl"), "protein": db("prot")}
        for program in PROGRAMS.values():
            for task in program.tasks:
                for preset in PRESETS:
                    params = SearchParameters(
                        program=program.name, task=task.name, preset=preset
                    ).validate()
                    runner.run_search(
                        program.name,
                        params.build_arguments(),
                        query=queries[program.query_type],
                        database=dbs[program.db_type],
                        archive=tmp_path / "a.asn",
                    )

    def test_format_fails_when_database_removed(self, tmp_path):
        import shutil

        copy = tmp_path / "db"
        copy.mkdir()
        for f in django_settings.TEST_DB_DIR.glob("nucl.*"):
            shutil.copy(f, copy)
        params = SearchParameters(program="blastn").validate()
        archive = tmp_path / "result.asn"
        runner.run_search(
            "blastn",
            params.build_arguments(),
            query=DATA / "query_nucl.fa",
            database=copy / "nucl",
            archive=archive,
        )
        # Only the sequence file: with all files gone blast_formatter tries NCBI's remote
        # databases for ~10 s (jobs check the database before formatting; see jobs.py).
        os.remove(copy / "nucl.nsq")
        with pytest.raises(runner.BlastDatabaseError):
            runner.format_archive(archive, "tsv", tmp_path / "out.tsv", database=copy / "nucl")

    def test_missing_database(self, tmp_path):
        params = SearchParameters(program="blastn").validate()
        with pytest.raises(runner.BlastDatabaseError):
            runner.run_search(
                "blastn",
                params.build_arguments(),
                query=DATA / "query_nucl.fa",
                database=tmp_path / "missing",
                archive=tmp_path / "a.asn",
            )


def test_usage_report_disabled(tmp_path, blastkit_settings):
    fake_program(tmp_path, "blastn", 'echo "report=$BLAST_USAGE_REPORT"\necho "blastn: 2.17.0+"\n')
    blastkit_settings(BLAST_BIN_DIR=str(tmp_path))
    result = runner._run([str(tmp_path / "blastn")], timeout=5)
    assert "report=false" in result.stdout
