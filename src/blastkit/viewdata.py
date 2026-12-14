"""Data for the interactive result page (spec v0.2 section 4, design decision D11).

When a job finishes, its BLAST JSON is turned into small files under ``<job dir>/view/``:

- ``report.json``: queries, hits and HSP numbers (no alignment strings);
- ``alignments-<i>.json``: the alignment strings of query *i* (0-based);
- a gzip-compressed copy of each, served as is to browsers that accept gzip;
- ``annotations.json``: the extra columns and links of a ``hit_annotator`` (spec v0.3
  section 8), only when there are some;
- ``meta.json``: the format version and a signature of the settings the files depend on.

Only result data goes into these files. Anything that depends on the current settings
(database title, download availability, display limits) is sent by the result page itself.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

from . import annotate
from .conf import settings
from .databases import get_database
from .models import Job
from .programs import PROGRAMS
from .results import Hsp, Report

logger = logging.getLogger("blastkit")

# 3: hits have "seqid" (0.2 M5); 4: "databases" and "columns", hits have "db" (0.3 M6) and
# may have "extra" and "links" (0.3 M7)
FORMAT = 4
VIEW_DIR = "view"
META = "meta.json"
REPORT = "report.json"


class PrepareError(Exception):
    """The view data could not be produced from the job's result."""


class ResultTooLarge(PrepareError):
    """``result.json`` is larger than ``MAX_RESULT_BYTES``; only downloads are offered."""


def view_dir(job: Job) -> Path:
    return job.directory / VIEW_DIR


def report_path(job: Job) -> Path:
    return view_dir(job) / REPORT


def alignments_path(job: Job, query: int) -> Path:
    return view_dir(job) / f"alignments-{query}.json"


def is_too_large(job: Job) -> bool:
    try:
        size = sum(path.stat().st_size for path in job.json_paths)
    except OSError:
        return False
    return size > settings.MAX_RESULT_BYTES


def _hit_url_name(hit_url: Any) -> str:
    if callable(hit_url):
        return f"{getattr(hit_url, '__module__', '')}.{getattr(hit_url, '__qualname__', '')}"
    return repr(hit_url)


def signature(job: Job) -> str:
    """Changes when the view data would come out differently for the same result."""
    parts = [str(FORMAT)]
    for key in job.keys or [job.database_key]:
        database = get_database(key)
        hit_url = database.hit_url if database is not None else None
        annotator = database.hit_annotator if database is not None else None
        parts.append(f"{key}|{_hit_url_name(hit_url)}|{annotate.annotator_name(annotator)}")
    text = "|".join(parts)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def is_current(job: Job) -> bool:
    try:
        meta = json.loads((view_dir(job) / META).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return meta.get("format") == FORMAT and meta.get("signature") == signature(job)


# -- building ----------------------------------------------------------------------


def _hsp_numbers(hsp: Hsp) -> list[Any]:
    return [
        round(hsp.bit_score, 1),
        hsp.evalue,
        hsp.identity,
        hsp.positive,
        hsp.gaps,
        hsp.align_len,
        hsp.query_from,
        hsp.query_to,
        hsp.hit_from,
        hsp.hit_to,
        hsp.query_frame,
        hsp.hit_frame,
        hsp.score,
    ]


def _target_type(job: Job, database) -> str:
    if database is not None:
        return database.type
    program = PROGRAMS.get(job.program)
    return program.db_type if job.is_subject_search and program is not None else ""


def _hit_data(hit, extra: dict[str, Any] | None) -> dict[str, Any]:
    data = {
        "num": hit.num,
        "id": hit.id,
        "description": hit.description,
        "length": hit.length,
        "url": hit.url,
        "seqid": hit.raw_id,
        "db": hit.db_key,
        "hsps": [_hsp_numbers(hsp) for hsp in hit.hsps],
    }
    if extra:
        data.update(extra)
    return data


def build(
    job: Job, report: Report, annotations: annotate.ReportAnnotations | None = None
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The report data and the alignment data of each query (in query order)."""
    database = get_database(job.database_key)
    annotations = annotations or annotate.ReportAnnotations()
    queries = []
    alignments = []
    for index, query in enumerate(report.queries):
        queries.append(
            {
                "index": index,
                "id": query.id,
                "description": query.description,
                "length": query.length,
                "anchor": query.anchor,
                "hits": [
                    _hit_data(hit, annotations.hits.get(f"{index}.{hit.num}")) for hit in query.hits
                ],
            }
        )
        alignments.append(
            {
                "query": index,
                "hits": [
                    {"num": hit.num, "hsps": [[h.qseq, h.midline, h.hseq] for h in hit.hsps]}
                    for hit in query.hits
                ],
            }
        )
    data = {
        "format": FORMAT,
        "job": str(job.pk),
        "program": job.program,
        "task": job.task,
        "query_type": job.query_type,
        "database": {
            "key": job.database_key,
            "type": _target_type(job, database),
        },
        "databases": [
            {"key": key, "title": db.title if db is not None else key}
            for key, db in ((key, get_database(key)) for key in job.keys)
        ],
        "columns": annotations.columns,
        "queries": queries,
    }
    return data, alignments


def stored_annotations(
    job: Job, report: Report, annotations: annotate.ReportAnnotations
) -> dict[str, Any]:
    """What ``annotations.json`` holds: the columns, each hit's values and links, and
    the values of the full TSV download by query ID, database and ``sseqid``."""
    table = {}
    for index, query in enumerate(report.queries):
        for hit in query.hits:
            extra = annotations.hits.get(f"{index}.{hit.num}", {}).get("extra")
            if not extra:
                continue
            key = f"{query.id}\t{hit.db_key or job.database_key}\t{annotate.table_seqid(hit)}"
            table.setdefault(
                key,
                [
                    annotate.table_value(column, extra.get(column["key"]))
                    for column in annotations.columns
                ],
            )
    return {"columns": annotations.columns, "hits": annotations.hits, "table": table}


def _write_atomic(path: Path, content: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _write_json(path: Path, data: Any) -> None:
    content = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    # mtime=0 keeps the compressed bytes reproducible.
    _write_atomic(path.with_name(path.name + ".gz"), gzip.compress(content, mtime=0))
    _write_atomic(path, content)


def prepare(job: Job, report: Report | None = None) -> None:
    """Write the view files for a finished job.

    Raises :class:`ResultTooLarge` or :class:`PrepareError`.
    """
    from .jobs import load_report  # jobs imports this module

    if is_too_large(job):
        raise ResultTooLarge(
            f"result.json is larger than MAX_RESULT_BYTES ({settings.MAX_RESULT_BYTES})"
        )
    try:
        if report is None:
            report = load_report(job)
        annotations = annotate.annotate_report(job, report)
        data, alignments = build(job, report, annotations)
        directory = view_dir(job)
        directory.mkdir(exist_ok=True)
        for index, query_alignments in enumerate(alignments):
            _write_json(alignments_path(job, index), query_alignments)
        if annotations:
            content = stored_annotations(job, report, annotations)
            _write_atomic(directory / annotate.ANNOTATIONS, json.dumps(content).encode())
        else:
            (directory / annotate.ANNOTATIONS).unlink(missing_ok=True)
        _write_json(report_path(job), data)
        # meta.json last: the files are only used once it says they are complete.
        meta = {"format": FORMAT, "signature": signature(job)}
        _write_atomic(directory / META, json.dumps(meta).encode())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise PrepareError(f"{type(exc).__name__}: {exc}") from exc


def ensure(job: Job) -> bool:
    """Make sure the view files exist and are current. False when the result is too large.

    Jobs finished by blastkit 0.1, or prepared under other settings, are prepared now.
    """
    if job.status != Job.Status.DONE:
        raise PrepareError(f"Job {job.pk} is {job.status}")
    if is_current(job):
        return True
    try:
        prepare(job)
    except ResultTooLarge:
        return False
    logger.info("Prepared view data for job %s", job.pk)
    return True
