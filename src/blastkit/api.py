"""A JSON API for submitting searches and following them (spec v0.3 section 5).

Submissions are checked by the same :class:`~blastkit.forms.SearchForm` as the search
page, and count against the same rate limits. Results are read from the URLs the
result page already uses (``report.json``, downloads, sequences); the job status
lists them.
"""

from __future__ import annotations

import json
from contextlib import suppress
from dataclasses import replace
from functools import wraps
from typing import Any
from urllib.parse import quote

from django.http import JsonResponse
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt

from . import downloads, export, jobs, ratelimit, runner
from .conf import settings
from .databases import load_databases
from .forms import SUBJECT_CHOICE, SearchForm, evalue_label
from .models import Job
from .programs import MATRICES, PRESETS, PROGRAMS

API_VERSION = 1
BODY_OVERHEAD = 100_000  # bytes allowed in a request body beyond the sequence text

# JSON fields of a submission, and the form fields they fill
FIELDS = (
    "sequence",
    "database",
    "databases",
    "subject",
    "program",
    "task",
    "evalue",
    "max_target_seqs",
    "word_size",
    "matrix",
    "low_complexity",
    "preset",
)


def error(message: str, status: int, code: str, **extra: Any) -> JsonResponse:
    return JsonResponse({"error": message, "code": code, **extra}, status=status)


def api_view(*methods: str):
    """Only *methods*; 404 when the API is turned off; JSON 405 for other methods."""

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not settings.API_ENABLED:
                return error(_("Not found."), 404, "not_found")
            if request.method not in methods:
                response = error(_("Method not allowed."), 405, "method_not_allowed")
                response["Allow"] = ", ".join(methods)
                return response
            return view(request, *args, **kwargs)

        return csrf_exempt(never_cache(wrapper))

    return decorator


def _url(request, name: str, *args) -> str:
    return request.build_absolute_uri(reverse(name, args=args))


# -- index and databases -------------------------------------------------------------


@api_view("GET")
def index(request):
    return JsonResponse(
        {
            "version": API_VERSION,
            "urls": {
                "databases": _url(request, "blastkit:api_databases"),
                "jobs": _url(request, "blastkit:api_jobs"),
            },
            "options": {
                "programs": {
                    p.name: {
                        "query_type": p.query_type,
                        "db_type": p.db_type,
                        "tasks": [t.name for t in p.tasks if t.name],
                    }
                    for p in PROGRAMS.values()
                },
                "evalue": list(settings.EVALUE_CHOICES),
                "max_target_seqs": list(settings.MAX_TARGET_SEQS_CHOICES),
                "preset": list(PRESETS),
                "matrix": list(MATRICES),
            },
            "limits": {
                "max_queries": settings.MAX_QUERIES,
                "min_query_length": settings.MIN_QUERY_LENGTH,
                "max_query_length": settings.MAX_QUERY_LENGTH,
                "max_total_length": settings.MAX_TOTAL_LENGTH,
            },
        }
    )


@api_view("GET")
def databases(request):
    items = []
    for db in load_databases():
        items.append(
            {
                "key": db.key,
                "title": db.title,
                "type": db.type,
                "description": db.description,
                "default": db.default,
                "programs": [p.name for p in PROGRAMS.values() if p.db_type == db.type],
                "sequences": downloads.sequence_mode(db) != downloads.NONE,
            }
        )
    return JsonResponse({"databases": items})


# -- jobs -------------------------------------------------------------------------------


class BadRequest(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "bad_request"):
        super().__init__(message)
        self.status = status
        self.code = code


def max_body_bytes() -> int:
    return 2 * (settings.MAX_TOTAL_LENGTH + settings.MAX_SUBJECT_LENGTH) + BODY_OVERHEAD


def read_body(request) -> dict[str, Any]:
    """The JSON object in the request body."""
    content_type = request.content_type or ""
    if content_type.lower() != "application/json":
        raise BadRequest(_("Send the search as JSON (Content-Type: application/json)."))
    limit = max_body_bytes()
    try:
        length = int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        length = 0
    too_large = BadRequest(
        _("The request is too large (at most %(count)d bytes).") % {"count": limit},
        413,
        "too_large",
    )
    if length > limit:
        raise too_large
    body = request.read(limit + 1)
    if len(body) > limit:
        raise too_large
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise BadRequest(_("The request body is not valid JSON.")) from None
    if not isinstance(data, dict):
        raise BadRequest(_("The request body must be a JSON object."))
    return data


def form_data(data: dict[str, Any]) -> dict[str, Any]:
    """Turn a JSON submission into the values the search form would post."""
    unknown = sorted(set(data) - set(FIELDS))
    if unknown:
        raise BadRequest(_("Unknown fields: %(names)s.") % {"names": ", ".join(unknown)})
    values: dict[str, Any] = {}
    wrong = []
    for name, value in data.items():
        if value is None:
            continue
        if name == "databases":
            if (
                not isinstance(value, list)
                or not value
                or not all(isinstance(key, str) for key in value)
            ):
                wrong.append(name)
            continue
        if name == "low_complexity":
            if not isinstance(value, bool):
                wrong.append(name)
            elif value:
                values[name] = "on"
            continue
        if isinstance(value, bool) or not isinstance(value, str | int | float):
            wrong.append(name)
            continue
        if name == "evalue":
            with suppress(ValueError):  # the form reports it
                value = evalue_label(float(value))
        values[name] = str(value)
    if wrong:
        raise BadRequest(
            _("Wrong type of value for: %(names)s.") % {"names": ", ".join(sorted(wrong))}
        )
    if data.get("databases") is not None:
        # Several databases (spec v0.3 section 7): the first, and the others.
        if "database" in values or "subject" in values:
            raise BadRequest(_('Give only one of "database", "databases" and "subject".'))
        first, *others = data["databases"]
        values["database"] = first
        values["extra_databases"] = others
    if "subject" in values:
        # Target sequences instead of a database (spec v0.3 section 6).
        if "database" in values:
            raise BadRequest(_('Give either "database" or "subject", not both.'))
        values["database"] = SUBJECT_CHOICE
    elif values.get("database") == SUBJECT_CHOICE:
        raise BadRequest(_('Send target sequences as "subject".'))
    # The page always sends these; the API lets them be left out.
    values.setdefault("evalue", evalue_label(settings.DEFAULT_EVALUE))
    values.setdefault("max_target_seqs", str(settings.DEFAULT_MAX_TARGET_SEQS))
    return values


def _form_errors(form: SearchForm) -> dict[str, list[str]]:
    return {field: [str(m) for m in messages] for field, messages in form.errors.items()}


@api_view("POST")
def submit(request):
    try:
        data = read_body(request)
        values = form_data(data)
    except BadRequest as exc:
        return error(str(exc), exc.status, exc.code)
    form = SearchForm(values)
    if not form.is_valid():
        return error(_("Invalid request."), 400, "invalid", fields=_form_errors(form))
    parameters = form.parameters
    if data.get("low_complexity") is None:
        # Unlike an unticked box on the page, a missing value means the program's default.
        parameters = replace(parameters, low_complexity=None).validate()
    client = ratelimit.client_id(request)
    try:
        ratelimit.check(client)
    except ratelimit.Limited as exc:
        response = error(exc.message, 429, "rate_limited")
        response["Retry-After"] = str(exc.retry_after)
        return response
    job = jobs.submit(
        form.parsed,
        parameters,
        form.selected_databases or None,
        client=client,
        subjects=form.subjects if form.is_subject_search else None,
    )
    response = JsonResponse(job_data(request, job), status=200 if job.is_finished else 202)
    response["Location"] = _url(request, "blastkit:api_job", job.pk)
    return response


def queue_position(job: Job) -> int | None:
    """1 for the next job to run; None when *job* is not waiting."""
    if job.status != Job.Status.QUEUED:
        return None
    return Job.objects.filter(status=Job.Status.QUEUED, created_at__lt=job.created_at).count() + 1


def _time(value) -> str | None:
    return value.isoformat() if value else None


def job_data(request, job: Job) -> dict[str, Any]:
    urls: dict[str, Any] = {
        "self": _url(request, "blastkit:api_job", job.pk),
        "page": _url(request, "blastkit:job", job.pk),
    }
    if job.status == Job.Status.DONE:
        urls["report"] = _url(request, "blastkit:job_report", job.pk)
        downloads_urls: dict[str, Any] = {}
        for fmt in runner.DOWNLOAD_FORMATS:
            url = _url(request, "blastkit:download", job.pk, fmt)
            if job.is_multi_database and fmt not in jobs.MERGED_FORMATS:
                # BLAST's own formats, one file per database
                downloads_urls[fmt] = {key: f"{url}?db={quote(key)}" for key in job.keys}
            else:
                downloads_urls[fmt] = url
        urls["downloads"] = downloads_urls
        urls["sequences"] = {
            "full": _url(request, "blastkit:sequences", job.pk, "full"),
            "aligned": _url(request, "blastkit:sequences", job.pk, "aligned"),
            "alignments": _url(request, "blastkit:alignment_fasta", job.pk),
        }
        if export.available(job):
            urls["hsps"] = {
                fmt: _url(request, "blastkit:hsps", job.pk, fmt) for fmt in export.FORMATS
            }
    return {
        "id": str(job.pk),
        "status": job.status,
        "program": job.program,
        "task": job.task or None,
        "database": job.database_key or None,
        "databases": job.keys,
        "subject_count": job.subject_count,
        "query_count": job.query_count,
        "created": _time(job.created_at),
        "started": _time(job.started_at),
        "finished": _time(job.finished_at),
        "expires": _time(job.expires_at),
        "error": job.error_message or None,
        "queue_position": queue_position(job),
        "urls": urls,
    }


@api_view("GET")
def job(request, job_id):
    try:
        found = Job.objects.get(pk=job_id)
    except Job.DoesNotExist:
        found = None
    if found is None or found.is_expired:
        return error(_("This search does not exist or has expired."), 404, "not_found")
    return JsonResponse(job_data(request, found))
