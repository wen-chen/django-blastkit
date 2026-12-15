"""Running BLAST+ programs and ``blast_formatter``.

This is the only module that starts BLAST+ processes. Commands are always argument
lists (never ``shell=True``), and success is judged by the exit code alone; stderr is
kept as warnings (design decisions D6 and D7).
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .conf import settings

logger = logging.getLogger("blastkit")

# Columns of the full table (spec v0.2 9.5)
FULL_TABLE_COLUMNS = (
    *("qseqid", "qlen", "sseqid", "sacc", "stitle", "slen", "pident", "length", "mismatch"),
    *("gapopen", "gaps", "ppos", "qstart", "qend", "sstart", "send", "qframe", "sframe"),
    *("sstrand", "evalue", "bitscore", "score", "qcovs", "qcovhsp", "nident", "positive"),
)

# Output formats produced from the ASN.1 archive: download name -> (outfmt, extension, type)
ARCHIVE_FORMAT = "11"
DOWNLOAD_FORMATS: dict[str, tuple[str, str, str]] = {
    "json": ("15", "json", "application/json"),
    "tsv": ("6", "tsv", "text/tab-separated-values"),
    "xml": ("5", "xml", "application/xml"),
    "txt": ("0", "txt", "text/plain"),
    "tsv-full": (f"6 {' '.join(FULL_TABLE_COLUMNS)}", "full.tsv", "text/tab-separated-values"),
}
# Formats whose file starts with a header line written by blastkit
HEADERS: dict[str, str] = {"tsv-full": "\t".join(FULL_TABLE_COLUMNS) + "\n"}

_VERSION_RE = re.compile(r":\s*(\d+\.\d+\.\d+\+?)")
_DB_ERROR_MARKERS = (
    "BLAST Database error",
    "No alias or index file found",
    "Fail to initialize local or remote DB",  # blast_formatter when all files are gone
)


class BlastError(Exception):
    """Base class for BLAST+ failures."""

    def __init__(self, message: str, command: list[str] | None = None, stderr: str = ""):
        super().__init__(message)
        self.command = command or []
        self.stderr = stderr

    @property
    def detail(self) -> str:
        """Full command and stderr, for logs and the admin only (may contain paths)."""
        parts = [str(self)]
        if self.command:
            parts.append("Command: " + " ".join(self.command))
        if self.stderr:
            parts.append("stderr:\n" + self.stderr.strip())
        return "\n".join(parts)


class BlastNotFoundError(BlastError):
    """The BLAST+ executable could not be found or started."""


class BlastTimeoutError(BlastError):
    """BLAST+ ran longer than the allowed time."""


class BlastDatabaseError(BlastError):
    """The BLAST database is missing or cannot be read."""


class BlastFailedError(BlastError):
    """BLAST+ exited with a non-zero status."""

    def __init__(self, message: str, returncode: int, **kwargs):
        super().__init__(message, **kwargs)
        self.returncode = returncode


@dataclass
class RunResult:
    command: list[str]
    returncode: int
    stderr: str
    stdout: str = ""


def executable(name: str, bin_dir: str | Path | None = None) -> str:
    """Path of a BLAST+ executable. Uses ``BLAST_BIN_DIR`` or falls back to ``PATH``."""
    if not re.fullmatch(r"[a-z_]+", name):
        raise ValueError(f"Invalid BLAST+ program name: {name!r}")
    bin_dir = settings.BLAST_BIN_DIR if bin_dir is None else bin_dir
    if bin_dir:
        return str(Path(bin_dir) / name)
    return shutil.which(name) or name


def find_executable(name: str, bin_dir: str | Path | None = None) -> str | None:
    """Like :func:`executable` but returns None when the file does not exist."""
    return shutil.which(executable(name, bin_dir))


def _environment() -> dict[str, str]:
    env = dict(os.environ)
    # BLAST+ reports usage to NCBI by default; this costs ~1 s per call and contacts NCBI.
    env["BLAST_USAGE_REPORT"] = "false"
    return env


def _absolute(path: str | Path) -> str:
    return os.path.abspath(path)


def _in_database_directory(database: Path | None) -> tuple[str | None, str | None]:
    """The directory to run BLAST+ in, and the name to give ``-db``, for *database*.

    BLAST+ copies the ``-db`` value into its archive and from there into the XML, text and
    JSON downloads; running in the database's directory with only its name keeps server
    paths out of them. blast_formatter must then run in the same directory to find the
    database again (archives of older versions hold the full path, which still works).
    """
    if database is None:
        return None, None
    path = Path(_absolute(database))
    return str(path.parent), path.name


def _for_directory(command: list[str], cwd: str | None) -> list[str]:
    """*command* with a relative program path made absolute, to run in *cwd*."""
    if cwd is not None and os.sep in command[0]:
        return [_absolute(command[0]), *command[1:]]
    return command


def _run(command: list[str], timeout: float | None, cwd: str | None = None) -> RunResult:
    command = _for_directory(command, cwd)
    try:
        completed = subprocess.run(
            command,
            cwd=cwd,
            env=_environment(),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise BlastNotFoundError(
            f"BLAST+ program not found: {command[0]}", command=command
        ) from exc
    except PermissionError as exc:
        raise BlastNotFoundError(
            f"BLAST+ program is not executable: {command[0]}", command=command
        ) from exc
    except subprocess.TimeoutExpired as exc:
        stderr = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else ""
        raise BlastTimeoutError(
            f"BLAST+ timed out after {timeout} seconds", command=command, stderr=stderr or ""
        ) from exc
    return RunResult(
        command=command,
        returncode=completed.returncode,
        stderr=completed.stderr,
        stdout=completed.stdout,
    )


def _check(result: RunResult, what: str) -> RunResult:
    if result.returncode == 0:
        if result.stderr.strip():
            logger.info("%s finished with warnings: %s", what, result.stderr.strip())
        return result
    if any(marker in result.stderr for marker in _DB_ERROR_MARKERS):
        raise BlastDatabaseError(
            f"{what} could not open the BLAST database (exit code {result.returncode})",
            command=result.command,
            stderr=result.stderr,
        )
    raise BlastFailedError(
        f"{what} failed with exit code {result.returncode}",
        returncode=result.returncode,
        command=result.command,
        stderr=result.stderr,
    )


def blast_version(bin_dir: str | Path | None = None, timeout: float = 30) -> str | None:
    """The BLAST+ version, such as ``2.17.0+``, or None when BLAST+ cannot be run."""
    try:
        result = _run([executable("blastn", bin_dir), "-version"], timeout=timeout)
    except BlastError:
        return None
    match = _VERSION_RE.search(result.stdout)  # first line: "blastn: 2.17.0+"
    if result.returncode != 0 or not match:
        return None
    return match.group(1)


def parse_version(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version)[:3])


def run_search(
    program: str,
    arguments: list[str],
    *,
    query: Path,
    database: Path | None = None,
    archive: Path,
    subject: Path | None = None,
    timeout: float | None = None,
    threads: int | None = None,
) -> RunResult:
    """Run a BLAST search and write an ASN.1 archive (``-outfmt 11``) to *archive*.

    Searches *database*, or aligns with the sequences in the FASTA file *subject*.
    *program* and *arguments* must come from :mod:`blastkit.programs`.
    """
    from .programs import PROGRAMS

    if program not in PROGRAMS:
        raise ValueError(f"Unknown program: {program!r}")
    if (database is None) == (subject is None):
        raise ValueError("Give either a database or a subject file.")
    timeout = settings.TIMEOUT if timeout is None else timeout
    threads = settings.THREADS if threads is None else threads
    cwd, name = _in_database_directory(database)
    command = [executable(program), *arguments, "-query", _absolute(query)]
    if subject is not None:
        # BLAST+ ignores -num_threads with -subject (and warns about it).
        command += ["-subject", _absolute(subject)]
    else:
        command += ["-db", name, "-num_threads", str(int(threads))]
    command += ["-out", _absolute(archive), "-outfmt", ARCHIVE_FORMAT]
    return _check(_run(command, timeout, cwd), program)


def format_archive(
    archive: Path,
    fmt: str,
    output: Path,
    *,
    database: Path | None = None,
    timeout: float | None = None,
) -> RunResult:
    """Convert an ASN.1 archive into one of :data:`DOWNLOAD_FORMATS` with blast_formatter.

    Needs the original *database* (the path given to :func:`run_search`) to still be in
    place; leave it out for a search with target sequences.
    """
    outfmt = DOWNLOAD_FORMATS[fmt][0]
    timeout = settings.TIMEOUT if timeout is None else timeout
    command = [
        executable("blast_formatter"),
        "-archive",
        _absolute(archive),
        "-outfmt",
        outfmt,
        "-out",
        _absolute(output),
    ]
    result = _check(_run(command, timeout, _in_database_directory(database)[0]), "blast_formatter")
    if fmt in HEADERS:
        _prepend(output, HEADERS[fmt])
    return result


def _prepend(path: Path, text: str) -> None:
    combined = path.with_name(path.name + ".header")
    with combined.open("w", encoding="utf-8") as out, path.open(encoding="utf-8") as src:
        out.write(text)
        shutil.copyfileobj(src, out)
    combined.replace(path)


# blastdbcmd output formats for fetching hit sequences (spec v0.2 9.3): one sequence per
# line, in the order of the entries file; or every sequence of the database with its OID.
ENTRY_FORMAT = "%s"
SCAN_FORMAT = "%o %s"


def fetch_sequences(
    database: Path,
    db_type: str,
    output: Path,
    *,
    entries: Path | None = None,
    timeout: float | None = None,
) -> RunResult:
    """Write hit sequences to *output* with blastdbcmd.

    With *entries* (a file of sequence IDs, one per line) only those are written, one per
    line in the same order; without it, every sequence of the database is written as
    ``<OID> <sequence>`` (for databases built without ``-parse_seqids``).
    """
    dbtype = "nucl" if db_type == "nucleotide" else "prot"
    cwd, name = _in_database_directory(database)
    command = [executable("blastdbcmd"), "-db", name, "-dbtype", dbtype]
    if entries is None:
        command += ["-entry", "all", "-outfmt", SCAN_FORMAT]
    else:
        command += ["-entry_batch", _absolute(entries), "-outfmt", ENTRY_FORMAT]
    command += ["-out", _absolute(output)]
    timeout = settings.SEQUENCE_TIMEOUT if timeout is None else timeout
    return _check(_run(command, timeout, cwd), "blastdbcmd")


@dataclass
class DatabaseInfo:
    title: str
    sequences: int
    letters: int
    version: str  # BLAST database format version, "4" or "5"
    first_id: str  # first sequence ID as stored; "gnl|BL_ORD_ID|0" without -parse_seqids

    @property
    def has_seqids(self) -> bool:
        return bool(self.first_id) and not self.first_id.startswith(("gnl|BL_ORD_ID|", "BL_ORD"))


def _first_line(command: list[str], timeout: float, cwd: str | None = None) -> str:
    """First line of a command's output; the process is stopped after that line."""
    command = _for_directory(command, cwd)
    try:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            errors="replace",
            env=_environment(),
        )
    except OSError as exc:
        raise BlastNotFoundError(f"BLAST+ program not found: {command[0]}", command) from exc
    try:
        line = process.stdout.readline() if process.stdout else ""
    finally:
        process.kill()
        process.communicate(timeout=timeout)
    return line.strip()


_INFO_TITLE_RE = re.compile(r"^Database:\s*(.*)$", re.MULTILINE)
_INFO_COUNT_RE = re.compile(r"([\d,]+)\s+sequences;\s+([\d,]+)\s+total")
_INFO_VERSION_RE = re.compile(r"BLASTDB Version:\s*(\d+)")


@dataclass(frozen=True)
class ListedDatabase:
    path: Path
    type: str  # "nucleotide" or "protein"
    title: str
    sequences: int
    letters: int


def list_databases(directory: Path, *, timeout: float = 120) -> list[ListedDatabase]:
    """All BLAST databases below *directory* (``blastdbcmd -list -recursive``)."""
    command = [
        executable("blastdbcmd"),
        "-list",
        str(directory),
        "-recursive",
        "-list_outfmt",
        "%f\t%p\t%t\t%n\t%l",
    ]
    result = _check(_run(command, timeout), "blastdbcmd")
    found = []
    for line in result.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) != 5 or parts[1] not in ("Nucleotide", "Protein"):
            continue
        try:
            sequences, letters = int(parts[3]), int(parts[4])
        except ValueError:
            continue
        found.append(ListedDatabase(Path(parts[0]), parts[1].lower(), parts[2], sequences, letters))
    return found


def makeblastdb(
    fasta: Path,
    out: Path,
    db_type: str,
    *,
    title: str,
    parse_seqids: bool,
    timeout: float | None = None,
) -> RunResult:
    """Build a BLAST database from an uncompressed FASTA file (``blastkit_makedb``)."""
    command = [
        executable("makeblastdb"),
        "-in",
        str(fasta),
        "-dbtype",
        "nucl" if db_type == "nucleotide" else "prot",
        "-out",
        str(out),
        "-title",
        title,
    ]
    if parse_seqids:
        command.append("-parse_seqids")
    return _check(_run(command, timeout), "makeblastdb")


def database_info(path: Path, db_type: str, *, timeout: float = 60) -> DatabaseInfo:
    """Summary of a BLAST database via ``blastdbcmd`` (used by ``blastkit_checkdb``)."""
    dbtype = "nucl" if db_type == "nucleotide" else "prot"
    cwd, name = _in_database_directory(path)
    base = [executable("blastdbcmd"), "-db", name, "-dbtype", dbtype]
    info = _check(_run([*base, "-info"], timeout, cwd), "blastdbcmd")
    count = _INFO_COUNT_RE.search(info.stdout)
    title = _INFO_TITLE_RE.search(info.stdout)
    version = _INFO_VERSION_RE.search(info.stdout)
    first_id = _first_line([*base, "-entry", "all", "-outfmt", "%i"], timeout, cwd)
    return DatabaseInfo(
        title=title.group(1).strip() if title else "",
        sequences=int(count.group(1).replace(",", "")) if count else 0,
        letters=int(count.group(2).replace(",", "")) if count else 0,
        version=version.group(1) if version else "",
        first_id=first_id,
    )
