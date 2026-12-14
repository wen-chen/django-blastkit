"""Hit sequences, aligned regions and alignments as FASTA (spec v0.2 section 9).

Users only name hits by number (query index and hit number, or a whole query or the
whole report); everything else, including the sequence IDs given to ``blastdbcmd``, comes
from the job's own prepared report (design decision D12).
"""

from __future__ import annotations

import json
import logging
import secrets
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from django.core.cache import cache
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from . import runner, viewdata
from .conf import settings
from .databases import Database, get_database
from .models import Job

logger = logging.getLogger("blastkit")

DIRECT = "direct"
SCAN = "scan"
SUBJECT = "subject"  # target sequences entered by the user, kept in the job's subject.fa
NONE = "none"
MODES = (DIRECT, SCAN, NONE)

LINE_LENGTH = 60
LOCAL_ID_PREFIX = "gnl|BL_ORD_ID|"
MAX_HIT_REFERENCES = 100_000  # a sanity limit on the length of a "hits" list
_CACHE_SECONDS = 24 * 3600

# Report HSP array positions (spec v0.2 4.2)
_QUERY_FROM, _QUERY_TO, _HIT_FROM, _HIT_TO = 6, 7, 8, 9


class DownloadError(Exception):
    """A user-facing reason why a download cannot be produced; *status* is the HTTP status."""

    status = 400

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        if status is not None:
            self.status = status


# -- which databases can give full sequences -----------------------------------------


def sequence_mode(database: Database | None) -> str:
    """``direct``, ``scan`` or ``none`` for *database* (cached per database fingerprint)."""
    if database is None or database.sequences is False or not database.exists():
        return NONE
    key = f"blastkit:sequence-mode:{database.key}:{database.fingerprint()}"
    mode = cache.get(key)
    if mode in MODES:
        return mode
    try:
        info = runner.database_info(database.path, database.type, timeout=settings.SEQUENCE_TIMEOUT)
    except runner.BlastError as exc:
        logger.warning("Cannot inspect database %r for sequence downloads: %s", database.key, exc)
        return NONE  # not cached: try again next time
    mode = mode_for(info)
    cache.set(key, mode, _CACHE_SECONDS)
    return mode


def mode_for(info: runner.DatabaseInfo) -> str:
    """The download mode a database allows, from its ``blastdbcmd -info`` summary."""
    if info.has_seqids:
        return DIRECT
    if info.letters <= settings.SEQUENCE_SCAN_MAX_BASES:
        return SCAN
    return NONE


def mode_reason(database: Database | None, mode: str) -> str:
    """Why full sequences are unavailable (empty when they are available)."""
    if mode != NONE:
        return ""
    if database is not None and database.sequences is False:
        return _("This site does not offer full sequences of this database.")
    return _("Full sequences are not available for this database.")


# -- selecting hits ------------------------------------------------------------------


@dataclass(frozen=True)
class Selected:
    query: int
    query_id: str
    hit: dict[str, Any]  # a hit of report.json


def load_report(job: Job) -> dict[str, Any]:
    if not viewdata.ensure(job):
        raise DownloadError(_("Sequences cannot be downloaded for this result."), 409)
    return json.loads(viewdata.report_path(job).read_text(encoding="utf-8"))


def parse_hit_references(text: str) -> list[tuple[int, int]]:
    """``"0.1,0.5,1.3"`` -> ``[(0, 1), (0, 5), (1, 3)]`` (query index, hit number)."""
    references = []
    for part in text.replace(" ", "").split(","):
        if not part:
            continue
        query, dot, hit = part.partition(".")
        if not dot or not query.isdigit() or not hit.isdigit():
            raise DownloadError(_("Invalid hit list."))
        references.append((int(query), int(hit)))
        if len(references) > MAX_HIT_REFERENCES:
            raise DownloadError(_("Invalid hit list."))
    if not references:
        raise DownloadError(_("No hits were selected."))
    return references


def select(
    report: dict[str, Any],
    *,
    scope: str | None = None,
    query: str | int | None = None,
    hits: str | None = None,
) -> list[Selected]:
    """The hits named by a request, in report order without repeats."""
    queries = report["queries"]
    if hits:
        wanted = set(parse_hit_references(hits))
        found = [
            Selected(q["index"], q["id"], hit)
            for q in queries
            for hit in q["hits"]
            if (q["index"], hit["num"]) in wanted
        ]
        if len(found) != len(wanted):
            raise DownloadError(_("Some of the selected hits are not in this result."))
        return found
    if scope == "all":
        chosen = queries
    elif scope == "query":
        index = int(query) if isinstance(query, int) or (query or "").isdigit() else -1
        if not 0 <= index < len(queries):
            raise DownloadError(_("There is no such query in this search."))
        chosen = [queries[index]]
    else:
        raise DownloadError(_("Choose the hits to download."))
    found = [Selected(q["index"], q["id"], hit) for q in chosen for hit in q["hits"]]
    if not found:
        raise DownloadError(_("There are no hits to download."), 404)
    return found


# -- FASTA ---------------------------------------------------------------------------


def wrap(sequence: str, width: int = LINE_LENGTH) -> Iterator[str]:
    for start in range(0, len(sequence), width):
        yield sequence[start : start + width] + "\n"


def header(hit_id: str, description: str = "", location: str = "") -> str:
    name = f"{hit_id}:{location}" if location else hit_id
    return f">{name} {description}".rstrip() + "\n"


def aligned_regions(job: Job, selected: Iterable[Selected]) -> Iterator[str]:
    """Each HSP's hit sequence without gaps, as shown in the alignment."""
    for item, alignment in _with_alignments(job, selected):
        hit = item.hit
        for numbers, (_qseq, _midline, hseq) in zip(hit["hsps"], alignment, strict=True):
            location = f"{numbers[_HIT_FROM]}-{numbers[_HIT_TO]}"
            yield header(hit["id"], hit["description"], location)
            yield from wrap(hseq.replace("-", ""))


def alignment_fasta(job: Job, selected: Iterable[Selected]) -> Iterator[str]:
    """Each HSP as two gapped records (query, then hit); a blank line between HSPs."""
    first = True
    for item, alignment in _with_alignments(job, selected):
        hit = item.hit
        for numbers, (qseq, _midline, hseq) in zip(hit["hsps"], alignment, strict=True):
            if not first:
                yield "\n"
            first = False
            yield header(item.query_id, "", f"{numbers[_QUERY_FROM]}-{numbers[_QUERY_TO]}")
            yield from wrap(qseq)
            yield header(hit["id"], "", f"{numbers[_HIT_FROM]}-{numbers[_HIT_TO]}")
            yield from wrap(hseq)


def _with_alignments(job: Job, selected: Iterable[Selected]):
    loaded: dict[int, dict[int, list]] = {}
    for item in selected:
        if item.query not in loaded:
            path = viewdata.alignments_path(job, item.query)
            data = json.loads(path.read_text(encoding="utf-8"))
            loaded[item.query] = {h["num"]: h["hsps"] for h in data["hits"]}
        yield item, loaded[item.query][item.hit["num"]]


# -- full sequences ------------------------------------------------------------------


def unique_hits(selected: Iterable[Selected]) -> list[dict[str, Any]]:
    """Hits by sequence: a sequence hit by several queries is written once."""
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    for item in selected:
        seen.setdefault((item.hit.get("db", ""), item.hit["seqid"]), item.hit)
    return list(seen.values())


def full_sequences(job: Job, selected: Iterable[Selected]) -> Iterator[str]:
    """The complete hit sequences, from the BLAST database.

    blastdbcmd runs before this returns, so failures raise :class:`DownloadError` here
    rather than in the middle of a response. The returned iterator removes its temporary
    files when it is exhausted or closed.
    """
    if job.is_subject_search:
        database, mode = None, SUBJECT
    elif job.is_multi_database:
        database, mode = None, "multi"
    else:
        database = _current_database(job)
        mode = sequence_mode(database)
    if mode == NONE:
        raise DownloadError(
            mode_reason(database, mode) + " " + _("You can download the aligned regions."), 409
        )
    hits = unique_hits(selected)
    limit = settings.MAX_DOWNLOAD_SEQUENCES
    if len(hits) > limit:
        raise DownloadError(
            ngettext(
                "At most %(limit)d sequence can be downloaded at a time; %(count)d were "
                "selected. Please select fewer hits.",
                "At most %(limit)d sequences can be downloaded at a time; %(count)d were "
                "selected. Please select fewer hits.",
                limit,
            )
            % {"limit": limit, "count": len(hits)}
        )
    if mode == SUBJECT:
        return _TemporaryFasta(_subject_records(job, hits), ())
    if mode == "multi":
        return _TemporaryFasta(_multi_records(job, hits), ())
    records, temporary = _database_records(job, database, mode, hits)
    return _TemporaryFasta(records, temporary)


def _multi_records(job: Job, hits: list[dict[str, Any]]) -> list[tuple[dict[str, Any], str]]:
    """Records of hits from several databases, fetched database by database."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for hit in hits:
        groups.setdefault(hit.get("db", ""), []).append(hit)
    found: dict[int, str] = {}
    for key, group in groups.items():
        database = _current_database(job, key)
        mode = sequence_mode(database)
        if mode == NONE:
            raise DownloadError(
                _("Full sequences are not available for %(database)s.")
                % {"database": database.title}
                + " "
                + _("You can download the aligned regions."),
                409,
            )
        records, temporary = _database_records(job, database, mode, group)
        try:
            for hit, sequence in records:
                found[id(hit)] = sequence
        finally:
            for path in temporary:
                path.unlink(missing_ok=True)
    return [(hit, found[id(hit)]) for hit in hits if id(hit) in found]


def _database_records(job: Job, database: Database, mode: str, hits: list[dict[str, Any]]):
    """Records ``(hit, sequence)`` from *database*, and the temporary files to remove."""
    stem = viewdata.view_dir(job) / f"tmp-{secrets.token_hex(8)}"
    entries = stem.with_name(stem.name + "-entries.txt")
    output = stem.with_name(stem.name + "-out.txt")
    try:
        if mode == DIRECT:
            entries.write_text("".join(h["seqid"] + "\n" for h in hits), encoding="utf-8")
            _fetch(job, database, output, entries)
            lines = _count_lines(output)
            if lines != len(hits):
                logger.error(
                    "blastdbcmd returned %d sequences for %d IDs (job %s)", lines, len(hits), job.pk
                )
                raise DownloadError(_("The sequences could not be retrieved."), 500)
            records = _direct_records(output, hits)
        else:
            by_oid = {}
            for hit in hits:
                if not hit["seqid"].startswith(LOCAL_ID_PREFIX):
                    raise DownloadError(_("The sequences could not be retrieved."), 500)
                by_oid[hit["seqid"][len(LOCAL_ID_PREFIX) :]] = hit
            _fetch(job, database, output, None)
            records = _scan_records(output, by_oid)
    except BaseException:
        entries.unlink(missing_ok=True)
        output.unlink(missing_ok=True)
        raise
    return records, (entries, output)


def read_fasta(path: Path) -> dict[str, str]:
    """ID -> sequence of a FASTA file written by blastkit (unique IDs)."""
    sequences: dict[str, list[str]] = {}
    current: list[str] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.startswith(">"):
                words = line[1:].split(None, 1)
                current = sequences.setdefault(words[0] if words else "", [])
            else:
                current.append(line.strip())
    return {key: "".join(parts) for key, parts in sequences.items()}


def _subject_records(job: Job, hits: list[dict[str, Any]]) -> list[tuple[dict[str, Any], str]]:
    try:
        sequences = read_fasta(job.subject_path)
    except OSError as exc:
        logger.error("Reading the target sequences of job %s failed: %s", job.pk, exc)
        raise DownloadError(_("The sequences could not be retrieved."), 500) from exc
    records = []
    for hit in hits:
        sequence = sequences.get(hit["seqid"])
        if sequence is None:
            logger.error("Target sequence %r not found (job %s)", hit["seqid"], job.pk)
            raise DownloadError(_("The sequences could not be retrieved."), 500)
        records.append((hit, sequence))
    return records


def _current_database(job: Job, key: str | None = None) -> Database:
    key = job.database_key if key is None else key
    database = get_database(key)
    if (
        database is None
        or not database.exists()
        or database.fingerprint() != job.fingerprint_of(key)
    ):
        raise DownloadError(
            _(
                "The database has changed since this search was run, so the sequences can "
                "no longer be retrieved. Please run the search again."
            ),
            409,
        )
    return database


def _fetch(job: Job, database: Database, output: Path, entries: Path | None) -> None:
    try:
        runner.fetch_sequences(database.path, database.type, output, entries=entries)
    except runner.BlastTimeoutError as exc:
        raise DownloadError(
            _("Retrieving the sequences took too long. Please select fewer hits."), 504
        ) from exc
    except runner.BlastError as exc:
        logger.error("Retrieving sequences for job %s failed: %s", job.pk, exc.detail)
        raise DownloadError(_("The sequences could not be retrieved."), 500) from exc


def _count_lines(path: Path) -> int:
    with path.open("rb") as handle:
        return sum(1 for _line in handle)


def _direct_records(output: Path, hits: list[dict[str, Any]]):
    with output.open(encoding="ascii", errors="replace") as handle:
        for hit, line in zip(hits, handle, strict=True):
            yield hit, line.strip()


def _scan_records(output: Path, by_oid: dict[str, dict[str, Any]]):
    with output.open(encoding="ascii", errors="replace") as handle:
        for line in handle:
            oid, _space, sequence = line.partition(" ")
            hit = by_oid.get(oid)
            if hit is not None:
                yield hit, sequence.strip()


class _TemporaryFasta:
    """FASTA text from *records*; removes the temporary files when exhausted or closed.

    A class rather than a generator: Django closes a streaming response's iterator even
    when it was never started, and a generator's ``finally`` would not run then.
    """

    def __init__(self, records, temporary: tuple[Path, ...]):
        self._lines = self._generate(records)
        self._temporary = temporary

    def _generate(self, records) -> Iterator[str]:
        for hit, sequence in records:
            yield header(hit["id"], hit["description"])
            yield from wrap(sequence)

    def __iter__(self):
        return self

    def __next__(self) -> str:
        try:
            return next(self._lines)
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        self._lines.close()
        for path in self._temporary:
            path.unlink(missing_ok=True)
