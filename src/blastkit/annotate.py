"""Extra hit columns and links from the host site (spec v0.3 section 8).

A database may name a ``hit_annotator``: a callable, or the dotted path of one, called
as ``annotate(hits, database)`` once per job and database when the result page data is
prepared. *hits* is a list of :class:`HitInfo`; it returns :class:`Annotations` (or a
dict with the same keys). Whatever it returns is checked here: unsafe URLs, unknown
column types and values of the wrong kind are dropped, and a function that raises or
runs longer than ``ANNOTATOR_TIMEOUT`` seconds leaves the result without extra columns.
"""

from __future__ import annotations

import json
import logging
import math
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from .conf import settings
from .links import _import

if TYPE_CHECKING:
    from .databases import Database
    from .models import Job
    from .results import Hit, Hsp, Report

logger = logging.getLogger("blastkit")

COLUMN_TYPES = ("text", "number", "link")
COLUMN_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")
MAX_TEXT = 500
MAX_HSP_LINKS = 5
ANNOTATIONS = "annotations.json"
_SAFE_SCHEMES = ("", "http", "https")


@dataclass(frozen=True)
class HspInfo:
    """One HSP of a hit, in the coordinates of the hit (database) sequence."""

    hit_from: int
    hit_to: int
    strand: str  # "+" or "-" for nucleotide databases, "" for protein databases
    query_from: int
    query_to: int
    evalue: float
    bit_score: float

    @property
    def hit_start(self) -> int:
        return min(self.hit_from, self.hit_to)

    @property
    def hit_end(self) -> int:
        return max(self.hit_from, self.hit_to)


@dataclass(frozen=True)
class HitInfo:
    """One hit of one query, as passed to a ``hit_annotator``."""

    ref: str  # "<query index>.<hit number>", unique within the job
    query_id: str
    id: str
    accession: str
    title: str
    length: int
    hsps: tuple[HspInfo, ...]


@dataclass
class Annotations:
    """What a ``hit_annotator`` returns.

    - ``columns``: ``[{"key": "gene", "label": "Gene", "type": "text"}, ...]``;
      type is ``text``, ``number`` or ``link``.
    - ``hits``: ``{hit ref or id: {column key: value}}``; a link is
      ``{"text": ..., "url": ...}``. Values that depend on the query go under the ref.
    - ``hsp_links``: ``{hit ref or id: [[{"text": ..., "url": ...}, ...], ...]}``, one
      list per HSP, in the order of ``HitInfo.hsps``.
    """

    columns: list[dict[str, Any]] = field(default_factory=list)
    hits: dict[str, dict[str, Any]] = field(default_factory=dict)
    hsp_links: dict[str, list[list[dict[str, Any]]]] = field(default_factory=dict)


# -- calling the annotator -------------------------------------------------------------


def annotator_name(spec: Any) -> str:
    if not spec:
        return ""
    if callable(spec):
        return f"{getattr(spec, '__module__', '')}.{getattr(spec, '__qualname__', '')}"
    return str(spec)


def get_annotator(spec: Any) -> Callable[..., Any] | None:
    """The callable for a ``hit_annotator`` setting. Raises ImportError."""
    if not spec:
        return None
    if callable(spec):
        return spec
    if not isinstance(spec, str):
        raise ImportError(f"{spec!r} is neither a callable nor a dotted path")
    return _import(spec)


def _strand(hsp: Hsp, nucleotide: bool) -> str:
    if not nucleotide:
        return ""
    if hsp.hit_frame is not None:
        return "-" if hsp.hit_frame < 0 else "+"
    if hsp.hit_strand:
        return "-" if hsp.hit_strand == "Minus" else "+"
    return "-" if hsp.hit_from > hsp.hit_to else "+"


def hit_info(hit: Hit, query_index: int, query_id: str, nucleotide: bool) -> HitInfo:
    return HitInfo(
        ref=f"{query_index}.{hit.num}",
        query_id=query_id,
        id=hit.id,
        accession=hit.accession,
        title=hit.title,
        length=hit.length,
        hsps=tuple(
            HspInfo(
                hit_from=hsp.hit_from,
                hit_to=hsp.hit_to,
                strand=_strand(hsp, nucleotide),
                query_from=hsp.query_from,
                query_to=hsp.query_to,
                evalue=hsp.evalue,
                bit_score=hsp.bit_score,
            )
            for hsp in hit.hsps
        ),
    )


def _call(func: Callable[..., Any], hits: list[HitInfo], database: Database) -> Any:
    """Call *func* in a thread; raise TimeoutError after ``ANNOTATOR_TIMEOUT`` seconds."""
    outcome: dict[str, Any] = {}

    def target() -> None:
        try:
            outcome["value"] = func(hits, database)
        except BaseException as exc:  # reported by the caller
            outcome["error"] = exc
        finally:
            from django.db import connections

            connections.close_all()  # only this thread's connections

    thread = threading.Thread(target=target, name="blastkit-annotator", daemon=True)
    thread.start()
    thread.join(settings.ANNOTATOR_TIMEOUT)
    if thread.is_alive():
        raise TimeoutError(f"no answer after {settings.ANNOTATOR_TIMEOUT} seconds")
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("value")


# -- checking what it returned ---------------------------------------------------------


def safe_url(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    url = value.strip()
    # Browsers drop control characters, so "\x01javascript:" would run as javascript: where
    # urlsplit (some Python versions) sees no scheme at all.
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in url):
        return None
    try:
        scheme = urlsplit(url).scheme.lower()
    except ValueError:
        return None
    return url if scheme in _SAFE_SCHEMES else None


def clean_link(value: Any) -> dict[str, str] | None:
    """``{"text", "url"}`` with a safe URL, or None."""
    if not isinstance(value, dict):
        return None
    url = safe_url(value.get("url"))
    if url is None:
        return None
    text = value.get("text")
    text = str(text)[:MAX_TEXT] if text not in (None, "") else url
    return {"text": text, "url": url}


def clean_value(kind: str, value: Any) -> Any:
    """A column value of type *kind*, or None when it is missing or of the wrong kind."""
    if value is None:
        return None
    if kind == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return value if math.isfinite(value) else None
    if kind == "link":
        return clean_link(value)
    if isinstance(value, dict):
        # A link for a text column: another database declared the key first as text
        link = clean_link(value)
        value = link["text"] if link else None
    elif isinstance(value, (list, tuple, set)):
        value = None
    if value is None:
        return None
    text = str(value)
    return text[:MAX_TEXT] if text else None


def _field(result: Any, name: str) -> Any:
    if isinstance(result, dict):
        return result.get(name)
    return getattr(result, name, None)


def clean_columns(columns: Any, key: str) -> list[dict[str, str]]:
    cleaned: list[dict[str, str]] = []
    seen: set[str] = set()
    for column in columns if isinstance(columns, (list, tuple)) else []:
        if not isinstance(column, dict):
            continue
        name = column.get("key")
        kind = column.get("type", "text")
        if not isinstance(name, str) or not COLUMN_KEY_RE.match(name) or name in seen:
            logger.warning("hit_annotator of database %r: skipping column %r.", key, column)
            continue
        if kind not in COLUMN_TYPES:
            logger.warning("hit_annotator of database %r: unknown column type %r.", key, kind)
            continue
        seen.add(name)
        label = column.get("label")
        cleaned.append({"key": name, "label": str(label or name)[:MAX_TEXT], "type": kind})
    return cleaned


def _clean_hsp_links(value: Any, count: int) -> list[list[dict[str, str]]] | None:
    if not isinstance(value, (list, tuple)):
        return None
    links = []
    for hsp_links in list(value)[:count]:
        items = hsp_links if isinstance(hsp_links, (list, tuple)) else []
        links.append([link for link in map(clean_link, items) if link][:MAX_HSP_LINKS])
    if not any(links):
        return None
    return links + [[] for _ in range(count - len(links))]


@dataclass
class ReportAnnotations:
    """The checked annotations of a whole job: what goes into the view data."""

    columns: list[dict[str, str]] = field(default_factory=list)
    hits: dict[str, dict[str, Any]] = field(default_factory=dict)  # ref -> extra, links

    def __bool__(self) -> bool:
        return bool(self.columns or self.hits)


def _merge(
    combined: ReportAnnotations,
    result: Any,
    hits: list[HitInfo],
    database: Database,
) -> None:
    """Add one database's annotator *result* for *hits* to *combined*."""
    columns = clean_columns(_field(result, "columns"), database.key)
    known = {column["key"] for column in combined.columns}
    for column in columns:
        if column["key"] in known:
            continue
        if len(combined.columns) >= settings.MAX_EXTRA_COLUMNS:
            logger.warning(
                "hit_annotator of database %r: more than MAX_EXTRA_COLUMNS (%d) columns; "
                "the rest are left out.",
                database.key,
                settings.MAX_EXTRA_COLUMNS,
            )
            break
        combined.columns.append(column)
        known.add(column["key"])
    kinds = {column["key"]: column["type"] for column in combined.columns}
    own = [column["key"] for column in columns if column["key"] in kinds]
    values = _field(result, "hits")
    values = values if isinstance(values, dict) else {}
    hsp_links = _field(result, "hsp_links")
    hsp_links = hsp_links if isinstance(hsp_links, dict) else {}
    for hit in hits:
        entry: dict[str, Any] = {}
        row = values.get(hit.ref, values.get(hit.id))
        if isinstance(row, dict):
            extra = {}
            for name in own:
                value = clean_value(kinds[name], row.get(name))
                if value is not None:
                    extra[name] = value
            if extra:
                entry["extra"] = extra
        links = _clean_hsp_links(hsp_links.get(hit.ref, hsp_links.get(hit.id)), len(hit.hsps))
        if links:
            entry["links"] = links
        if entry:
            combined.hits[hit.ref] = entry


def annotate_report(job: Job, report: Report) -> ReportAnnotations:
    """Call the ``hit_annotator`` of each database of *job* for its hits in *report*."""
    from .databases import NUCLEOTIDE, get_database

    combined = ReportAnnotations()
    if job.is_subject_search:
        return combined
    for key in job.keys:
        database = get_database(key)
        if database is None or not database.hit_annotator:
            continue
        try:
            func = get_annotator(database.hit_annotator)
        except Exception as exc:  # ImportError, or any error raised by the module itself
            logger.warning("Cannot import hit_annotator for database %r: %r", key, exc)
            continue
        nucleotide = database.type == NUCLEOTIDE
        hits = [
            hit_info(hit, query.index - 1, query.id, nucleotide)
            for query in report.queries
            for hit in query.hits
            if (hit.db_key or job.database_key) == key
        ]
        if not hits:
            continue
        try:
            result = _call(func, hits, database)
        except Exception as exc:
            logger.warning("hit_annotator of database %r failed for job %s: %r", key, job.pk, exc)
            continue
        _merge(combined, result, hits, database)
    return combined


# -- using the stored annotations ------------------------------------------------------


def table_seqid(hit: Hit) -> str:
    """The ``sseqid`` that BLAST's tabular output shows for *hit*."""
    return hit.id if hit.is_local_id else hit.raw_id


def format_number(value: Any) -> str:
    """Whole numbers as they are, others with 6 significant digits (as the page script)."""
    if isinstance(value, int) or (value.is_integer() and abs(value) < 1e15):
        return str(int(value))
    return f"{value:.6g}"


def cell(column: dict[str, str], value: Any) -> dict[str, Any]:
    """A cell for the server-rendered page: ``type``, ``label``, ``text`` and ``url``."""
    kind, label = column["type"], column["label"]
    if value is None:
        return {"type": kind, "label": label, "text": "", "url": None}
    if kind == "link":
        return {"type": kind, "label": label, "text": value["text"], "url": value["url"]}
    text = format_number(value) if kind == "number" else value
    return {"type": kind, "label": label, "text": text, "url": None}


def table_value(column: dict[str, str], value: Any) -> str:
    """A column value in the TSV download: links as their URL, no tabs or newlines."""
    if value is None:
        return ""
    if column["type"] == "link":
        text = value["url"]
    elif column["type"] == "number":
        text = format_number(value)
    else:
        text = value
    return " ".join(str(text).split())


def stored(directory: Path) -> dict[str, Any] | None:
    """The annotations written next to the view data, or None."""
    try:
        return json.loads((directory / ANNOTATIONS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def apply(report: Report, data: dict[str, Any] | None) -> list[dict[str, str]]:
    """Set ``extra_cells`` on the hits and ``links`` on the HSPs of *report*.

    Returns the columns (empty without annotations).
    """
    columns = (data or {}).get("columns") or []
    hits = (data or {}).get("hits") or {}
    for query in report.queries:
        for hit in query.hits:
            entry = hits.get(f"{query.index - 1}.{hit.num}") or {}
            extra = entry.get("extra") or {}
            hit.extra_cells = [cell(column, extra.get(column["key"])) for column in columns]
            for hsp, links in zip(hit.hsps, entry.get("links") or [], strict=False):
                hsp.links = links
    return columns


def write_table(source: Path, output: Path, data: dict[str, Any], *, database: str) -> None:
    """Copy the full hit table *source* to *output* with the extra columns appended.

    Rows are matched by query ID, database and ``sseqid``. *database* is the key used
    for rows without a database column (a search in one database).
    """
    from .runner import FULL_TABLE_COLUMNS

    columns = data.get("columns") or []
    values = data.get("table") or {}
    q_col, s_col = FULL_TABLE_COLUMNS.index("qseqid"), FULL_TABLE_COLUMNS.index("sseqid")
    db_col = len(FULL_TABLE_COLUMNS)  # the database column of a merged table
    blank = "\t" * len(columns)
    with (
        source.open(encoding="utf-8", errors="replace") as src,
        output.open("w", encoding="utf-8") as out,
    ):
        header = src.readline().rstrip("\n")
        out.write(header + "".join(f"\t{column['key']}" for column in columns) + "\n")
        for line in src:
            fields = line.rstrip("\n").split("\t")
            if len(fields) <= s_col:
                out.write(line)
                continue
            key = fields[db_col] if len(fields) > db_col else database
            row = values.get(f"{fields[q_col]}\t{key}\t{fields[s_col]}")
            out.write("\t".join(fields) + ("\t" + "\t".join(row) if row else blank) + "\n")
