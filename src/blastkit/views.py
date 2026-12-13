from __future__ import annotations

import json
import logging
import re
from functools import lru_cache

from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.template import engines
from django.template.backends.django import DjangoTemplates
from django.urls import reverse
from django.utils.cache import patch_vary_headers
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from . import jobs, runner, viewdata
from .conf import settings
from .databases import load_databases
from .forms import SearchForm, evalue_label
from .models import Job
from .programs import PRESETS, ParameterError, SearchParameters, programs_metadata

_BLOCK_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
MAX_ALIGNMENT_HITS = 200  # hits per request to the alignments endpoint (spec v0.2 4.4)
logger = logging.getLogger("blastkit")


def _engine():
    for engine in engines.all():
        if isinstance(engine, DjangoTemplates):
            return engine
    raise RuntimeError("blastkit needs the Django template engine (DjangoTemplates).")


@lru_cache(maxsize=8)
def _wrapper(block: str, engine_name: str):
    """A template that puts the page into BASE_TEMPLATE's CONTENT_BLOCK.

    Block names cannot be template variables, so the wrapper source is built here.
    """
    if not _BLOCK_RE.match(block):
        raise ValueError(f'BLASTKIT["CONTENT_BLOCK"] is not a valid block name: {block!r}')
    source = (
        "{% extends blastkit_base_template %}{% load blastkit %}"
        "{% block " + block + " %}{% blastkit_assets %}"
        "{% include blastkit_page_template %}{% endblock %}"
    )
    return engines[engine_name].from_string(source)


def render_page(request, page: str, context: dict, status: int = 200) -> HttpResponse:
    engine = _engine()
    template = _wrapper(settings.CONTENT_BLOCK, engine.name)
    context = {
        **context,
        "blastkit_base_template": settings.BASE_TEMPLATE,
        "blastkit_page_template": page,
    }
    return HttpResponse(template.render(context, request), status=status)


def _get_job(job_id) -> Job:
    try:
        job = Job.objects.get(pk=job_id)
    except Job.DoesNotExist:
        raise Http404(_("This search does not exist or has expired.")) from None
    if job.is_expired:
        raise Http404(_("This search does not exist or has expired."))
    return job


@require_http_methods(["GET", "POST"])
def search(request):
    if request.method == "POST":
        form = SearchForm(request.POST)
        if form.is_valid():
            job = jobs.submit(form.parsed, form.parameters, form.database)
            return redirect("blastkit:job", job_id=job.pk)
    else:
        form = SearchForm()
    databases = load_databases()
    page_data = {
        **programs_metadata(),
        "databases": {
            db.key: {"type": db.type, "description": db.description, "example": db.example_text()}
            for db in databases
        },
    }
    return render_page(
        request,
        "blastkit/search.html",
        {"form": form, "databases": databases, "page_data": page_data},
    )


@never_cache
@require_GET
def job(request, job_id):
    job = _get_job(job_id)
    context = {"job": job, "database": _database_title(job), "parameters": _parameters(job)}
    if job.status == Job.Status.DONE:
        context["download_formats"] = list(runner.DOWNLOAD_FORMATS)
        context["share_url"] = request.build_absolute_uri(reverse("blastkit:job", args=[job.pk]))
        try:
            interactive = viewdata.ensure(job)
        except viewdata.PrepareError:
            # The page still works from the server-rendered part.
            logger.exception("Preparing the view data of job %s failed", job.pk)
            interactive = False
        if not interactive and viewdata.is_too_large(job):
            context["too_large"] = True
            return render_page(request, "blastkit/result.html", context)
        context.update(
            report=jobs.load_report(job),
            table_rows=settings.RESULT_TABLE_ROWS,
            table_slice=f":{settings.RESULT_TABLE_ROWS}",
            alignment_slice=f":{settings.RESULT_ALIGNMENTS}",
        )
        if interactive:
            context["result_data"] = _result_page_data(job)
        return render_page(request, "blastkit/result.html", context)
    return render_page(request, "blastkit/job.html", context)


def _result_page_data(job: Job) -> dict:
    """Settings-dependent data for the result page scripts (spec v0.2 4.2)."""
    alignments = reverse("blastkit:job_alignments", args=[job.pk, 0])
    return {
        "report": reverse("blastkit:job_report", args=[job.pk]),
        "alignments": alignments[: -len("0.json")] + "{query}.json",
        "job": str(job.pk),
        "program": job.program,
        "query_type": job.query_type,
        "database": {"key": job.database_key, "title": _database_title(job)},
        "evalue_choices": [[v, evalue_label(v)] for v in settings.EVALUE_CHOICES],
        "limits": {
            "table_rows": settings.RESULT_TABLE_ROWS,
            "alignments": settings.RESULT_ALIGNMENTS,
            "overview_hits": settings.OVERVIEW_HITS,
            "chord_top_hits": settings.CHORD_TOP_HITS,
            "sequence_view_max_length": settings.SEQUENCE_VIEW_MAX_LENGTH,
            "max_download_sequences": settings.MAX_DOWNLOAD_SEQUENCES,
        },
    }


# -- data for the interactive result page (spec v0.2 section 4) ---------------------


def _json_error(message: str, status: int, code: str) -> JsonResponse:
    return JsonResponse({"error": message, "code": code}, status=status)


def _accepts_gzip(request) -> bool:
    for part in request.headers.get("Accept-Encoding", "").split(","):
        coding, _sep, params = part.strip().partition(";")
        if coding.strip().lower() not in ("gzip", "*"):
            continue
        quality = params.strip().replace(" ", "")
        return quality not in ("q=0", "q=0.0", "q=0.00", "q=0.000")
    return False


def _json_file(request, path) -> HttpResponse:
    compressed = path.with_name(path.name + ".gz")
    if _accepts_gzip(request) and compressed.is_file():
        response = HttpResponse(compressed.read_bytes(), content_type="application/json")
        response["Content-Encoding"] = "gzip"
    else:
        response = HttpResponse(path.read_bytes(), content_type="application/json")
    return _cacheable(response)


def _cacheable(response: HttpResponse) -> HttpResponse:
    # A finished job's results never change.
    response["Cache-Control"] = "private, max-age=3600"
    patch_vary_headers(response, ["Accept-Encoding"])
    return response


def _ready_job(job_id) -> Job | JsonResponse:
    """The job, prepared for the data endpoints, or a JSON error response."""
    try:
        job = _get_job(job_id)
    except Http404:
        return _json_error(_("This search does not exist or has expired."), 404, "not_found")
    if job.status != Job.Status.DONE:
        return _json_error(_("This search has no results yet."), 409, "not_ready")
    try:
        interactive = viewdata.ensure(job)
    except viewdata.PrepareError:
        logger.exception("Preparing the view data of job %s failed", job.pk)
        return _json_error(_("The results could not be processed."), 500, "error")
    if not interactive:
        return _json_error(
            _("This result is too large to display. Please download it."), 409, "too_large"
        )
    return job


@require_GET
def job_report(request, job_id):
    job = _ready_job(job_id)
    if isinstance(job, JsonResponse):
        return job
    return _json_file(request, viewdata.report_path(job))


def _int_param(request, name: str) -> int | None:
    value = request.GET.get(name)
    if value is None:
        return None
    if not value.isdigit():
        raise ValueError(name)
    return int(value)


@require_GET
def job_alignments(request, job_id, query):
    job = _ready_job(job_id)
    if isinstance(job, JsonResponse):
        return job
    path = viewdata.alignments_path(job, query)
    if not path.is_file():
        return _json_error(_("There is no such query in this search."), 404, "not_found")
    try:
        first, last = _int_param(request, "from"), _int_param(request, "to")
    except ValueError as exc:
        return _json_error(_("Invalid value for %(name)s.") % {"name": exc}, 400, "bad_request")
    if first is None and last is None:
        return _json_file(request, path)
    first = 1 if first is None else first
    last = first + MAX_ALIGNMENT_HITS - 1 if last is None else last
    if last < first or last - first + 1 > MAX_ALIGNMENT_HITS:
        return _json_error(
            _("Request at most %(count)d hits at a time.") % {"count": MAX_ALIGNMENT_HITS},
            400,
            "bad_request",
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    data["hits"] = [hit for hit in data["hits"] if first <= hit["num"] <= last]
    return _cacheable(JsonResponse(data))


@never_cache
@require_GET
def job_status(request, job_id):
    job = _get_job(job_id)
    return JsonResponse({"status": job.status, "elapsed": round(job.waited, 1)})


@require_GET
def download(request, job_id, fmt):
    if fmt not in runner.DOWNLOAD_FORMATS:
        raise Http404
    job = _get_job(job_id)
    try:
        path = jobs.output_file(job, fmt)
    except jobs.JobError as exc:
        return render_page(
            request,
            "blastkit/message.html",
            {"job": job, "title": _("Download not available"), "message": str(exc)},
            status=409,
        )
    _outfmt, extension, content_type = runner.DOWNLOAD_FORMATS[fmt]
    filename = f"blast-{job.program}-{str(job.pk)[:8]}.{extension}"
    response = FileResponse(
        path.open("rb"), as_attachment=True, filename=filename, content_type=content_type
    )
    return response


def _database_title(job: Job) -> str:
    for db in load_databases():
        if db.key == job.database_key:
            return db.title
    return job.database_key


def _parameters(job: Job) -> list[tuple[str, str]]:
    """Parameter summary for the job and result pages."""
    p = job.parameters
    rows = [(_("Program"), job.program + (f" ({job.task})" if job.task else ""))]
    rows.append((_("E-value"), f"{float(p.get('evalue', 0)):g}"))
    rows.append((_("Max. hits"), str(p.get("max_target_seqs", ""))))
    preset = PRESETS.get(p.get("preset", ""))
    if preset is not None:
        rows.append((_("Sensitivity"), str(preset.label)))
    try:
        effective = SearchParameters.from_dict(p).effective()
    except (ParameterError, KeyError, TypeError):
        effective = {}
    names = {
        "word_size": _("word size"),
        "matrix": _("matrix"),
        "reward": _("reward"),
        "penalty": _("penalty"),
        "gapopen": _("gap open"),
        "gapextend": _("gap extend"),
    }
    scoring = [f"{names[k]} {effective[k]}" for k in names if effective.get(k) is not None]
    if scoring:
        rows.append((_("Scoring"), ", ".join(scoring)))
    if p.get("low_complexity") is not None:
        rows.append((_("Low-complexity filter"), _("on") if p["low_complexity"] else _("off")))
    return rows
