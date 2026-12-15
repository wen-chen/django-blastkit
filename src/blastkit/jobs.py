"""Submitting, executing and reading BLAST jobs (spec section 5).

:func:`execute` is a plain function taking a job id, so other task systems can call it.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import socket
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from . import annotate, links, merging, runner, viewdata
from .conf import settings
from .databases import Database, get_database
from .models import Job
from .programs import SearchParameters
from .results import Report, parse_report
from .sequences import ParsedQueries

logger = logging.getLogger("blastkit")

INTERRUPTED_GRACE = 60  # seconds added to TIMEOUT before a running job is considered dead
_VERSION_RE = re.compile(r"(\d+\.\d+\.\d+\+?)")


class JobError(Exception):
    """A job file cannot be produced; the message is shown to the user."""


class DatabaseChangedError(JobError):
    pass


def worker_name(prefix: str = "") -> str:
    return f"{prefix}{socket.gethostname()}:{os.getpid()}"


# -- submit ------------------------------------------------------------------------


def submit(
    parsed: ParsedQueries,
    parameters: SearchParameters,
    database: Database | Sequence[Database] | None,
    *,
    client: str = "",
    subjects: ParsedQueries | None = None,
) -> Job:
    """Create a queued job and write its query file. Runs it now with the inline backend.

    Searches *database* (or a list of databases, spec v0.3 section 7), or aligns the
    queries with *subjects* (target sequences entered by the user; *database* is then
    None). *client* identifies the submitter for the rate limits (``ratelimit.client_id``).
    """
    databases = [database] if isinstance(database, Database) else list(database or [])
    if bool(databases) == (subjects is not None):
        raise ValueError("Give either a database or target sequences.")
    parameters = parameters.validate()
    job = Job(
        program=parameters.program,
        task=parameters.task or "",
        database_key=databases[0].key if databases else "",
        database_keys=[db.key for db in databases],
        subject_count=len(subjects.queries) if subjects is not None else 0,
        subject_length=subjects.total_length if subjects is not None else 0,
        parameters=parameters.to_dict(),
        query_type=parsed.type,
        queries=[[q.id, q.description, q.length] for q in parsed.queries],
        renamed_queries=[list(pair) for pair in parsed.renamed],
        query_count=len(parsed.queries),
        query_length=parsed.total_length,
        client=client,
    )
    job.directory.mkdir(parents=True, exist_ok=False)
    job.query_path.write_text(parsed.to_fasta(), encoding="utf-8")
    if subjects is not None:
        job.subject_path.write_text(subjects.to_fasta(), encoding="utf-8")
    job.save()
    if settings.JOB_BACKEND == "inline":
        if claim(job.pk, worker_name("inline:")):
            execute(job.pk)
        job.refresh_from_db()
    return job


# -- claim -------------------------------------------------------------------------


def claim(job_id, worker: str) -> bool:
    """Atomically move a job from queued to running. True if this caller got it."""
    updated = Job.objects.filter(pk=job_id, status=Job.Status.QUEUED).update(
        status=Job.Status.RUNNING, started_at=timezone.now(), worker=worker
    )
    return updated == 1


def claim_next(worker: str) -> Job | None:
    """Claim the oldest queued job, or return None when the queue is empty."""
    while True:
        candidate = (
            Job.objects.filter(status=Job.Status.QUEUED)
            .order_by("created_at")
            .values_list("pk", flat=True)
            .first()
        )
        if candidate is None:
            return None
        if claim(candidate, worker):
            return Job.objects.get(pk=candidate)
        # Another worker took it; try the next one.


# -- execute -----------------------------------------------------------------------


def _user_message(exc: Exception) -> str:
    if isinstance(exc, runner.BlastTimeoutError):
        return _(
            "The search took longer than %(seconds)s seconds and was stopped. Try fewer or "
            "shorter sequences, or a stricter e-value."
        ) % {"seconds": settings.TIMEOUT}
    if isinstance(exc, runner.BlastNotFoundError):
        return _("BLAST is not available on this server. Please contact the site administrator.")
    if isinstance(exc, (runner.BlastDatabaseError, DatabaseChangedError)):
        return _("The selected database is not available. Please contact the site administrator.")
    if isinstance(exc, viewdata.PrepareError):
        return _("The results could not be processed. Please contact the site administrator.")
    return _("The search failed. Please check your parameters or contact the site administrator.")


def _fail(job: Job, exc: Exception, detail: str, database: str = "") -> None:
    job.status = Job.Status.FAILED
    job.finished_at = timezone.now()
    job.error_message = _user_message(exc)
    if database:
        job.error_message = _("Searching %(database)s failed: %(message)s") % {
            "database": database,
            "message": job.error_message,
        }
    job.error_detail = detail
    job.save(update_fields=["status", "finished_at", "error_message", "error_detail"])
    summary = detail.strip().splitlines()[-1] if detail.strip() else str(exc)
    logger.error(
        "BLAST job %s failed (%s, db=%s): %s", job.pk, job.program, job.database_key, summary
    )


def execute(job_id) -> Job:
    """Run a job that has been claimed (status ``running``). Never raises for BLAST errors."""
    job = Job.objects.get(pk=job_id)
    if job.status != Job.Status.RUNNING:
        raise ValueError(f"Job {job_id} is {job.status}, not running.")

    if job.is_multi_database:
        return _execute_each(job)
    if job.is_subject_search:
        target = {"subject": job.subject_path}
    else:
        database = get_database(job.database_key)
        if database is None or not database.exists():
            error = runner.BlastDatabaseError(f"Database {job.database_key!r} is not available")
            _fail(job, error, error.detail)
            return job
        job.database_fingerprint = database.fingerprint()
        target = {"database": database.path.resolve()}

    try:
        parameters = SearchParameters.from_dict(job.parameters).validate()
        result = runner.run_search(
            job.program,
            parameters.build_arguments(),
            query=job.query_path,
            archive=job.archive_path,
            **target,
        )
        warnings = result.stderr
        formatted = runner.format_archive(
            job.archive_path, "json", job.json_path, database=target.get("database")
        )
        warnings += formatted.stderr
        if warnings.strip():
            job.stderr_path.write_text(warnings, encoding="utf-8")
        job.blast_version = _version_from_json(job.json_path)
        _prepare_view(job)
    except runner.BlastError as exc:
        _write_stderr(job, exc.stderr)
        _fail(job, exc, exc.detail)
        return job
    except viewdata.PrepareError as exc:
        logger.exception("Preparing the results of job %s failed", job.pk)
        _fail(job, exc, f"Preparing the result page failed: {exc}")
        return job
    except Exception as exc:  # unexpected: still record it so the job does not hang
        logger.exception("BLAST job %s raised an unexpected error", job.pk)
        _fail(job, exc, f"{type(exc).__name__}: {exc}")
        return job

    job.status = Job.Status.DONE
    job.finished_at = timezone.now()
    job.save(update_fields=["status", "finished_at", "database_fingerprint", "blast_version"])
    return job


def _execute_each(job: Job) -> Job:
    """Run the search in each database (spec v0.3 section 7); stop at the first failure."""
    try:
        parameters = SearchParameters.from_dict(job.parameters).validate()
        arguments = parameters.build_arguments()
    except Exception as exc:
        logger.exception("BLAST job %s raised an unexpected error", job.pk)
        _fail(job, exc, f"{type(exc).__name__}: {exc}")
        return job
    fingerprints = {}
    warnings = []
    for number, key in enumerate(job.keys, start=1):
        database = get_database(key)
        directory = job.database_directory(number)
        try:
            if database is None or not database.exists():
                raise runner.BlastDatabaseError(f"Database {key!r} is not available")
            fingerprints[key] = database.fingerprint()
            directory.mkdir(exist_ok=True)
            result = runner.run_search(
                job.program,
                arguments,
                query=job.query_path,
                database=database.path.resolve(),
                archive=directory / job.archive_path.name,
            )
            formatted = runner.format_archive(
                directory / job.archive_path.name,
                "json",
                directory / job.json_path.name,
                database=database.path.resolve(),
            )
        except runner.BlastError as exc:
            title = database.title if database is not None else key
            _write_stderr(job, "".join(warnings) + exc.stderr)
            _fail(job, exc, f"[{key}] {exc.detail}", database=title)
            return job
        except Exception as exc:  # unexpected: still record it so the job does not hang
            logger.exception("BLAST job %s raised an unexpected error", job.pk)
            _fail(job, exc, f"[{key}] {type(exc).__name__}: {exc}")
            return job
        for text in (result.stderr, formatted.stderr):
            if text.strip():
                warnings.append(f"[{key}]\n{text}")
    if warnings:
        job.stderr_path.write_text("".join(warnings), encoding="utf-8")
    job.database_fingerprints = fingerprints
    job.database_fingerprint = fingerprints[job.database_key]
    job.blast_version = _version_from_json(job.database_directory(1) / job.json_path.name)
    try:
        _prepare_view(job)
    except viewdata.PrepareError as exc:
        logger.exception("Preparing the results of job %s failed", job.pk)
        _fail(job, exc, f"Preparing the result page failed: {exc}")
        return job
    except Exception as exc:  # unexpected: still record it so the job does not hang
        logger.exception("BLAST job %s raised an unexpected error", job.pk)
        _fail(job, exc, f"{type(exc).__name__}: {exc}")
        return job
    job.status = Job.Status.DONE
    job.finished_at = timezone.now()
    job.save(
        update_fields=[
            "status",
            "finished_at",
            "database_fingerprint",
            "database_fingerprints",
            "blast_version",
        ]
    )
    return job


def _prepare_view(job: Job) -> None:
    """Write the result page data (spec v0.2 section 4). Too large results get none."""
    try:
        viewdata.prepare(job)
    except viewdata.ResultTooLarge:
        logger.info("Result of job %s is too large to display; downloads only.", job.pk)


def _write_stderr(job: Job, stderr: str) -> None:
    if stderr and job.directory.is_dir():
        job.stderr_path.write_text(stderr, encoding="utf-8")


def _version_from_json(path: Path) -> str:
    try:
        with path.open(encoding="utf-8") as handle:
            head = handle.read(4096)
    except OSError:
        return ""
    match = re.search(r'"version"\s*:\s*"[^"]*?' + _VERSION_RE.pattern, head)
    return match.group(1) if match else ""


def run_next(worker: str) -> Job | None:
    """Claim and execute the oldest queued job. Returns it, or None if the queue is empty."""
    job = claim_next(worker)
    if job is None:
        return None
    return execute(job.pk)


# -- recovery and cleanup ----------------------------------------------------------


def _process_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _is_dead(job: Job, host: str, cutoff) -> bool:
    if job.started_at is None or job.started_at < cutoff:
        return True
    name = job.worker.removeprefix("inline:")
    job_host, _sep, pid = name.rpartition(":")
    if job_host == host and pid.isdigit():
        return not _process_alive(int(pid))
    return False


def recover_interrupted() -> int:
    """Mark ``running`` jobs whose process is gone as failed. Returns how many."""
    host = socket.gethostname()
    cutoff = timezone.now() - timedelta(seconds=settings.TIMEOUT + INTERRUPTED_GRACE)
    count = 0
    for job in Job.objects.filter(status=Job.Status.RUNNING):
        if not _is_dead(job, host, cutoff):
            continue
        updated = Job.objects.filter(pk=job.pk, status=Job.Status.RUNNING).update(
            status=Job.Status.FAILED,
            finished_at=timezone.now(),
            error_message=_("The search was interrupted when the service restarted."),
            error_detail=f"Worker {job.worker or '?'} stopped while the job was running.",
        )
        if updated:
            count += 1
            logger.warning("BLAST job %s was interrupted (worker %s)", job.pk, job.worker)
    return count


def expired_jobs(days: int | None = None):
    days = settings.RESULT_RETENTION_DAYS if days is None else days
    return Job.objects.filter(created_at__lt=timezone.now() - timedelta(days=days))


_UUID_DIR_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def orphan_directories() -> list[Path]:
    """Job directories (UUID-named) in JOB_DIR without a Job row."""
    job_dir = settings.JOB_DIR
    if not job_dir.is_dir():
        return []
    candidates = {p.name: p for p in job_dir.iterdir() if p.is_dir() and _UUID_DIR_RE.match(p.name)}
    if not candidates:
        return []
    known = {
        str(pk) for pk in Job.objects.filter(pk__in=list(candidates)).values_list("pk", flat=True)
    }
    return sorted(path for name, path in candidates.items() if name not in known)


def delete_job(job: Job) -> None:
    directory = job.directory
    with transaction.atomic():
        job.delete()
    shutil.rmtree(directory, ignore_errors=True)


# -- results -----------------------------------------------------------------------


def load_report(job: Job) -> Report:
    """Parse the job's JSON result and attach hit links."""
    if job.is_multi_database:
        reports = []
        for number, key in enumerate(job.keys, start=1):
            path = job.database_directory(number) / job.json_path.name
            report = parse_report(path, query_ids=job.query_ids, db_key=key)
            database = get_database(key)
            if database is not None:
                links.annotate(report, database)
            title = database.title if database is not None else key
            for query in report.queries:
                for hit in query.hits:
                    hit.db_title = title
            reports.append(report)
        limit = int(job.parameters.get("max_target_seqs") or settings.DEFAULT_MAX_TARGET_SEQS)
        return merging.merge_reports(reports, limit)
    database = get_database(job.database_key)
    report = parse_report(job.json_path, query_ids=job.query_ids, db_key=job.database_key)
    if database is not None:
        links.annotate(report, database)
    return report


# Downloads that combine the databases of a search in several databases; the other
# formats are BLAST's own and are offered for each database.
MERGED_FORMATS = ("tsv", "tsv-full")
_TABLE_COLUMNS = {
    "tsv": (
        *("qseqid", "sseqid", "pident", "length", "mismatch", "gapopen"),
        *("qstart", "qend", "sstart", "send", "evalue", "bitscore"),
    ),
    "tsv-full": runner.FULL_TABLE_COLUMNS,
}


def output_file(job: Job, fmt: str, database: str | None = None) -> Path:
    """Path of the job's result in a download format, converting it when needed.

    For a search in several databases, BLAST's own formats need the key of one of them
    (*database*); the tables are merged. The full table gets the extra columns of a
    ``hit_annotator``. Raises :class:`JobError` with a user-facing message when the
    file cannot be produced.
    """
    if fmt not in runner.DOWNLOAD_FORMATS:
        raise ValueError(f"Unknown format {fmt!r}")
    if job.status != Job.Status.DONE:
        raise JobError(_("This search has no results."))
    if not job.is_multi_database:
        database = None  # only one database: ignore ?db=, which would change the full table
    path = _output_file(job, fmt, database)
    if fmt == "tsv-full":
        return _annotated_table(job, path, database or job.database_key)
    return path


@contextmanager
def _replacing(path: Path) -> Iterator[Path]:
    """A new temporary file next to *path*, moved onto *path* when the block succeeds.

    Each caller gets its own file, so two requests for the same download at once
    cannot write into one partial file.
    """
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".part")
    os.close(fd)
    partial = Path(name)
    try:
        yield partial
        os.replace(partial, path)
    finally:
        partial.unlink(missing_ok=True)


def _annotated_table(job: Job, path: Path, database: str) -> Path:
    """*path* with the extra columns appended, when the job has any (spec v0.3 8)."""
    if not viewdata.is_current(job):
        return path
    stored = annotate.stored(viewdata.view_dir(job))
    if not stored or not stored.get("columns"):
        return path
    output = path.with_name(path.name.replace(".tsv", ".annotated.tsv"))
    source_time = (viewdata.view_dir(job) / annotate.ANNOTATIONS).stat().st_mtime
    if output.is_file() and output.stat().st_mtime >= source_time:
        return output
    with _replacing(output) as partial:
        annotate.write_table(path, partial, stored, database=database)
    return output


def _output_file(job: Job, fmt: str, database: str | None) -> Path:
    if job.is_multi_database:
        return _multi_output_file(job, fmt, database)
    if fmt == "json":
        return job.json_path
    extension = runner.DOWNLOAD_FORMATS[fmt][1]
    path = job.output_path(extension)
    if path.is_file():
        return path

    database = get_database(job.database_key)
    # Check before calling blast_formatter: with the files gone it would query NCBI.
    # The archive of a search with target sequences holds the sequences itself.
    if not job.is_subject_search and (
        database is None
        or not database.exists()
        or database.fingerprint() != job.database_fingerprint
    ):
        raise DatabaseChangedError(
            _(
                "The database has changed since this search was run, so this format can no "
                "longer be produced. Please run the search again."
            )
        )
    try:
        with _replacing(path) as partial:
            runner.format_archive(
                job.archive_path,
                fmt,
                partial,
                database=None if job.is_subject_search else database.path.resolve(),
            )
    except runner.BlastError as exc:
        logger.error("Formatting job %s as %s failed: %s", job.pk, fmt, exc.detail)
        raise JobError(_("This format could not be produced. Please try again later.")) from exc
    return path


def _multi_output_file(job: Job, fmt: str, database: str | None) -> Path:
    extension = runner.DOWNLOAD_FORMATS[fmt][1]
    if fmt in MERGED_FORMATS and database is None:
        path = job.output_path(extension)
        if path.is_file():
            return path
        tables = [
            (key, _database_output(job, number, key, fmt))
            for number, key in enumerate(job.keys, start=1)
        ]
        with _replacing(path) as partial:
            merging.merge_tables(
                tables,
                partial,
                columns=_TABLE_COLUMNS[fmt],
                header=fmt in runner.HEADERS,
                limit=int(
                    job.parameters.get("max_target_seqs") or settings.DEFAULT_MAX_TARGET_SEQS
                ),
                query_ids=[query_id for query_id, _description in job.query_ids],
            )
        return path
    if database not in job.keys:
        raise JobError(_("Choose one of the databases of this search."))
    number = job.keys.index(database) + 1
    return _database_output(job, number, database, fmt)


def _database_output(job: Job, number: int, key: str, fmt: str) -> Path:
    """One database's result in *fmt*, for a search in several databases."""
    directory = job.database_directory(number)
    if fmt == "json":
        return directory / job.json_path.name
    path = directory / f"result.{runner.DOWNLOAD_FORMATS[fmt][1]}"
    if path.is_file():
        return path
    database = get_database(key)
    if (
        database is None
        or not database.exists()
        or database.fingerprint() != job.fingerprint_of(key)
    ):
        raise DatabaseChangedError(
            _(
                "The database has changed since this search was run, so this format can no "
                "longer be produced. Please run the search again."
            )
        )
    try:
        with _replacing(path) as partial:
            runner.format_archive(
                directory / job.archive_path.name, fmt, partial, database=database.path.resolve()
            )
    except runner.BlastError as exc:
        logger.error("Formatting job %s (%s) as %s failed: %s", job.pk, key, fmt, exc.detail)
        raise JobError(_("This format could not be produced. Please try again later.")) from exc
    return path
