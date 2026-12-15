"""Building a BLAST database from a FASTA file (spec v0.3 section 2).

Used by the ``blastkit_makedb`` management command and ``django-blastkit makedb``.
The paths come from the person running the command, never from web users.
"""

from __future__ import annotations

import gzip
import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import runner
from .databases import NUCLEOTIDE, PROTEIN
from .fasta import FastaReport, parse_seqids_problems, scan_fasta

# Files makeblastdb writes for a database NAME: NAME.nin / NAME.pin and so on.
_DB_MARKERS = (".nin", ".pin", ".nal", ".pal")


class MakeDbError(Exception):
    """A problem with the input or the options (exit code 2)."""


@dataclass
class BuildResult:
    path: Path
    db_type: str
    title: str
    parse_seqids: bool
    report: FastaReport
    reasons: list[str] = field(default_factory=list)  # why -parse_seqids was not used
    retried: bool = False  # -parse_seqids failed and the database was built without it


def default_output(fasta: Path) -> Path:
    """``x/transcripts.fa.gz`` -> ``x/transcripts``; ``x/my genes.fa`` -> ``x/my_genes``."""
    name = fasta.name
    if name.lower().endswith(".gz"):
        name = name[:-3]
    stem = Path(name).stem if "." in name else name
    return fasta.with_name(re.sub(r"\s+", "_", stem))


def has_space(path: str | Path) -> bool:
    """BLAST+ splits database names and makeblastdb's file names at white space."""
    return any(char.isspace() for char in str(path))


def database_exists(path: Path) -> bool:
    return any(path.with_name(path.name + marker).exists() for marker in _DB_MARKERS)


def build_database(
    fasta: Path,
    out: Path | None = None,
    *,
    title: str | None = None,
    db_type: str | None = None,
    parse_seqids: bool | None = None,
    force: bool = False,
) -> BuildResult:
    """Scan *fasta* and run ``makeblastdb``. Raises MakeDbError or runner.BlastError.

    *parse_seqids* None chooses automatically: used unless the IDs would break it.
    """
    if not fasta.is_file():
        raise MakeDbError(f"{fasta}: no such file.")
    out = out or default_output(fasta)
    if not out.parent.is_dir():
        raise MakeDbError(f"{out.parent}: the output directory does not exist.")
    if has_space(out.name):
        raise MakeDbError(f"{out.name!r}: BLAST+ cannot use database names with spaces.")
    if database_exists(out) and not force:
        raise MakeDbError(f"{out}: a BLAST database already exists (use --force to replace it).")
    report = scan_fasta(fasta)
    if report.sequences == 0:
        raise MakeDbError(f"{fasta}: no FASTA records found.")
    if db_type is None:
        if len(report.types) > 1 and report.types.most_common(2)[1][1] * 10 > report.sequences:
            raise MakeDbError(
                f"{fasta}: mixed nucleotide and protein sequences {dict(report.types)}; "
                "give --type."
            )
        db_type = report.main_type
    if db_type not in (NUCLEOTIDE, PROTEIN):
        raise MakeDbError(f"Unknown database type {db_type!r}.")
    reasons = parse_seqids_problems(report)
    automatic = parse_seqids is None
    use_seqids = not reasons if automatic else parse_seqids
    title = title or out.name
    result = BuildResult(out, db_type, title, use_seqids, report, reasons if not use_seqids else [])
    # makeblastdb fails with spaces in its file names (even run in the folder), so a
    # database for a folder with spaces is built in the system's temporary folder and moved.
    move = has_space(out.resolve().parent)
    with tempfile.TemporaryDirectory(
        dir=None if move else out.parent, prefix=".blastkit-makedb-"
    ) as tmp:
        work = Path(tmp)
        if has_space(work):
            raise MakeDbError(
                f"{work}: BLAST+ cannot use folders with spaces; set TMPDIR to another folder."
            )
        source = fasta
        if fasta.suffix == ".gz":
            source = work / "input.fa"
            with gzip.open(fasta, "rb") as src, source.open("wb") as dst:
                shutil.copyfileobj(src, dst)
        elif has_space(fasta.resolve()):
            source = work / "input.fa"
            try:
                os.symlink(fasta.resolve(), source)
            except OSError:
                shutil.copyfile(fasta, source)
        target = out
        if move:
            (work / "db").mkdir()
            target = work / "db" / out.name
        try:
            runner.makeblastdb(source, target, db_type, title=title, parse_seqids=use_seqids)
        except runner.BlastFailedError as exc:
            if not (automatic and use_seqids):
                raise
            # Some IDs makeblastdb cannot parse (for example odd NCBI-style ones).
            result.parse_seqids = False
            result.retried = True
            result.reasons = [_first_error(exc.stderr)]
            runner.makeblastdb(source, target, db_type, title=title, parse_seqids=False)
        if move:
            for built in sorted((work / "db").iterdir()):
                shutil.move(built, out.parent / built.name)
    return result


def _first_error(stderr: str) -> str:
    for line in stderr.splitlines():
        if line.strip():
            return f"makeblastdb -parse_seqids failed: {line.strip()}"
    return "makeblastdb -parse_seqids failed"


def settings_entry(result: BuildResult, key: str | None = None) -> str:
    """A ``DATABASES`` entry for settings.py."""
    key = key or "".join(c if c.isalnum() or c in "-_" else "-" for c in result.path.name)
    fields = {
        "key": key,
        "title": result.title,
        "path": str(result.path.resolve()),
        "type": result.db_type,
    }
    lines = [f"    {json.dumps(name)}: {json.dumps(value)}," for name, value in fields.items()]
    return "{\n" + "\n".join(lines) + "\n},"
