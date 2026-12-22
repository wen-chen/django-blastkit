"""Building BLAST databases from FASTA files (spec v0.3 section 2) and the CLI entry."""

import gzip
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command

from blastkit import cli, makedb, runner
from blastkit.fasta import is_fasta_name, parse_seqids_problems, scan_fasta
from blastkit.makedb import MakeDbError, build_database, default_output, settings_entry

NUC = (
    ">tx1 first transcript\nACGTACGTACGTAGCTAGCTAGCATCGATCGA\n"
    ">tx2\nTTGACCGTAGGCTAGCTAGGATCGATCGTAG\n"
)
PROT = ">p1 a protein\nMEEPQSDPSVEPPLSQETFSDLWKLLPENNVLSPLPSQAMDDLMLSPDDIEQWFTEDPGP\n"


def write(path: Path, text: str) -> Path:
    path.write_text(text)
    return path


def test_default_output_and_names(tmp_path):
    assert default_output(tmp_path / "transcripts.fa") == tmp_path / "transcripts"
    assert default_output(tmp_path / "transcripts.fasta.gz") == tmp_path / "transcripts"
    assert default_output(tmp_path / "genome") == tmp_path / "genome"
    assert default_output(tmp_path / "my  genes.fa") == tmp_path / "my_genes"
    assert is_fasta_name(Path("x.FA")) and is_fasta_name(Path("x.faa.gz"))
    assert not is_fasta_name(Path("x.txt")) and not is_fasta_name(Path("x.gz"))


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "no FASTA records"),
        (NUC + PROT * 3, "mixed nucleotide and protein"),
    ],
)
def test_input_errors(tmp_path, text, message):
    fasta = write(tmp_path / "in.fa", text)
    with pytest.raises(MakeDbError, match=message):
        build_database(fasta)


def test_missing_file_and_output_directory(tmp_path):
    with pytest.raises(MakeDbError, match="no such file"):
        build_database(tmp_path / "missing.fa")
    fasta = write(tmp_path / "in.fa", NUC)
    with pytest.raises(MakeDbError, match="output directory does not exist"):
        build_database(fasta, tmp_path / "nowhere" / "db")
    with pytest.raises(MakeDbError, match="Unknown database type"):
        build_database(fasta, db_type="rna")


def test_existing_database_needs_force(tmp_path, monkeypatch):
    fasta = write(tmp_path / "in.fa", NUC)
    (tmp_path / "in.nin").write_text("")
    with pytest.raises(MakeDbError, match="already exists"):
        build_database(fasta)
    calls = []
    monkeypatch.setattr(runner, "makeblastdb", lambda *a, **k: calls.append(k))
    build_database(fasta, force=True)
    assert len(calls) == 1


def test_parse_seqids_falls_back_when_makeblastdb_rejects_the_ids(tmp_path, monkeypatch):
    fasta = write(tmp_path / "in.fa", NUC)
    calls = []

    def fake(source, out, db_type, *, title, parse_seqids):
        calls.append(parse_seqids)
        if parse_seqids:
            raise runner.BlastFailedError(
                "makeblastdb failed", 1, stderr="\nBLAST options error: bad ID\n"
            )

    monkeypatch.setattr(runner, "makeblastdb", fake)
    result = build_database(fasta)
    assert calls == [True, False]
    assert result.retried and not result.parse_seqids
    assert result.reasons == ["makeblastdb -parse_seqids failed: BLAST options error: bad ID"]
    # Chosen by the user: no second attempt.
    calls.clear()
    with pytest.raises(runner.BlastFailedError):
        build_database(fasta, parse_seqids=True, force=True)
    assert calls == [True]


def test_spaces_without_symlinks_or_with_a_spaced_temporary_folder(tmp_path, monkeypatch):
    folder = tmp_path / "My Data"
    folder.mkdir()
    fasta = write(folder / "in.fa", NUC)
    seen = {}

    def fake(source, out, db_type, *, title, parse_seqids):
        seen["source"] = source.read_text()
        (out.parent / f"{out.name}.nin").write_text("")

    def no_symlinks(*args):
        raise OSError("not allowed")

    monkeypatch.setattr(runner, "makeblastdb", fake)
    monkeypatch.setattr(makedb.os, "symlink", no_symlinks)
    build_database(fasta)
    assert seen["source"] == NUC  # copied instead
    assert (folder / "in.nin").is_file()

    spaced_tmp = tmp_path / "temp files"
    spaced_tmp.mkdir()
    monkeypatch.setattr(makedb.tempfile, "tempdir", str(spaced_tmp))
    with pytest.raises(MakeDbError, match="set TMPDIR"):
        build_database(fasta, force=True)


def test_parse_seqids_problems(tmp_path):
    long_id = "x" * 51
    fasta = write(tmp_path / "in.fa", f">{long_id}\nACGTACGT\n>ACGTACGTACGTAC\nACGTACGT\n")
    assert parse_seqids_problems(scan_fasta(fasta)) == [
        "1 IDs longer than 50 characters",
        "1 IDs that look like sequence",
    ]


def test_cli_configures_django_in_a_fresh_process(tmp_path):
    """Without a Django project: python -m blastkit.cli version / makedb."""
    env = {**os.environ, "BLAST_BIN_DIR": str(tmp_path)}  # no BLAST+ there
    env.pop("DJANGO_SETTINGS_MODULE", None)
    run = subprocess.run(
        [sys.executable, "-m", "blastkit.cli", "version"], env=env, capture_output=True, text=True
    )
    assert run.returncode == 0, run.stderr
    assert "BLAST+ not found" in run.stdout
    run = subprocess.run(
        [sys.executable, "-m", "blastkit.cli", "makedb", str(tmp_path / "missing.fa")],
        env=env,
        capture_output=True,
        text=True,
    )
    assert run.returncode == 2 and "no such file" in run.stderr


def test_first_error_without_text():
    assert makedb._first_error("") == "makeblastdb -parse_seqids failed"


def test_settings_entry_quotes_values(tmp_path):
    result = makedb.BuildResult(tmp_path / "my db", "protein", 'My "best" db', True, None)
    entry = settings_entry(result)
    assert '"key": "my-db"' in entry
    assert '"title": "My \\"best\\" db"' in entry
    assert '"type": "protein"' in entry


@pytest.mark.blast
class TestWithBlast:
    def test_nucleotide_with_seqids(self, tmp_path):
        fasta = write(tmp_path / "tx.fa", NUC)
        result = build_database(fasta)
        assert result.db_type == "nucleotide" and result.parse_seqids and not result.reasons
        info = runner.database_info(tmp_path / "tx", "nucleotide")
        assert (info.sequences, info.title) == (2, "tx") and info.first_id.endswith("tx1")

    def test_duplicate_ids_build_without_seqids(self, tmp_path):
        fasta = write(tmp_path / "dup.fa", NUC + ">tx1\nACGTTGCA\n")
        result = build_database(fasta, title="Duplicates")
        assert not result.parse_seqids
        assert result.reasons == ["1 duplicate IDs"]
        info = runner.database_info(tmp_path / "dup", "nucleotide")
        assert info.sequences == 3 and not info.has_seqids and info.title == "Duplicates"

    def test_gzip_protein(self, tmp_path):
        fasta = tmp_path / "prot.faa.gz"
        with gzip.open(fasta, "wt") as handle:
            handle.write(PROT)
        result = build_database(fasta)
        assert result.db_type == "protein" and result.path == tmp_path / "prot"
        assert runner.database_info(tmp_path / "prot", "protein").sequences == 1
        assert not list(tmp_path.glob(".blastkit-makedb-*"))  # temporary file removed

    def test_folders_with_spaces(self, tmp_path):
        """BLAST+ splits names at spaces: everything still works in "My Data/"."""
        folder = tmp_path / "My Data"
        folder.mkdir()
        fasta = write(folder / "my genes.fa", NUC)
        result = build_database(fasta)
        assert result.path == folder / "my_genes" and result.parse_seqids
        assert not list(folder.glob(".blastkit-makedb-*"))
        info = runner.database_info(folder / "my_genes", "nucleotide")
        assert (info.sequences, info.title) == (2, "my_genes") and info.has_seqids
        with pytest.raises(MakeDbError, match="names with spaces"):
            build_database(fasta, folder / "my genes")

        archive = tmp_path / "result.asn"
        runner.run_search(
            "blastn",
            ["-task", "blastn"],
            query=fasta,
            database=folder / "my_genes",
            archive=archive,
        )
        out = folder / "hits.tsv"
        runner.format_archive(archive, "tsv", out, database=folder / "my_genes")
        assert out.read_text().startswith("tx1\ttx1\t")
        entries = write(folder / "ids.txt", "tx2\n")
        sequences = folder / "seqs.txt"
        runner.fetch_sequences(folder / "my_genes", "nucleotide", sequences, entries=entries)
        assert sequences.read_text().strip() == "TTGACCGTAGGCTAGCTAGGATCGATCGTAG"

    def test_command_output(self, tmp_path, capsys):
        fasta = write(tmp_path / "dup.fa", NUC + ">tx1\nACGTTGCA\n")
        call_command("blastkit_makedb", str(fasta), "--out", str(tmp_path / "db"))
        out = capsys.readouterr().out
        assert "Built nucleotide database" in out and "3 sequences" in out
        assert "Built without -parse_seqids (1 duplicate IDs)" in out
        assert '"type": "nucleotide"' in out
        call_command(
            "blastkit_makedb", str(fasta), "--out", str(tmp_path / "db2"), "--no-parse-seqids"
        )
        assert "as requested" in capsys.readouterr().out
        fasta = write(tmp_path / "ok.fa", NUC)
        call_command("blastkit_makedb", str(fasta))
        assert "Sequence IDs are indexed" in capsys.readouterr().out

    def test_command_warns_about_invalid_characters(self, tmp_path, capsys):
        fasta = write(tmp_path / "bad.fa", NUC + ">tx3\nACGT!!ACGTACGTACGTACGT\n")
        call_command("blastkit_makedb", str(fasta))
        assert "'manage.py blastkit_checkdb " in capsys.readouterr().out
        # Without a Django project the hint names the django-blastkit command
        assert cli.main(["makedb", str(fasta), "--force"]) == 0
        assert f"'django-blastkit checkdb {fasta}'" in capsys.readouterr().out
        assert cli.main(["checkdb", str(fasta)]) == 0
        assert "invalid" in capsys.readouterr().out.lower()

    def test_cli_makedb(self, tmp_path, capsys):
        fasta = write(tmp_path / "tx.fa", NUC)
        assert cli.main(["makedb", str(fasta), "--title", "Transcripts"]) == 0
        assert "Built nucleotide database" in capsys.readouterr().out
        assert cli.main(["makedb", str(fasta)]) == 2  # exists already
        assert "already exists" in capsys.readouterr().err


def test_command_errors(tmp_path, monkeypatch):
    with pytest.raises(CommandError, match="no such file") as excinfo:
        call_command("blastkit_makedb", str(tmp_path / "missing.fa"))
    assert excinfo.value.returncode == 2

    def fail(*args, **kwargs):
        raise runner.BlastFailedError("makeblastdb failed with exit code 1", 1, stderr="disk full")

    monkeypatch.setattr(runner, "makeblastdb", fail)
    fasta = write(tmp_path / "in.fa", NUC)
    with pytest.raises(CommandError, match="disk full") as excinfo:
        call_command("blastkit_makedb", str(fasta), "--no-parse-seqids")
    assert excinfo.value.returncode == 1


def test_cli_help_and_version(capsys, monkeypatch):
    assert cli.main([]) == 2
    out = capsys.readouterr().out
    assert "makedb" in out and "checkdb" in out
    monkeypatch.setattr(runner, "blast_version", lambda *a, **k: None)
    assert cli.main(["version"]) == 0
    out = capsys.readouterr().out
    assert "django-blastkit " in out and "BLAST+ not found" in out
