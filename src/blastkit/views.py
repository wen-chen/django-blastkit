from __future__ import annotations

import re
from functools import lru_cache

from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.template import engines
from django.template.backends.django import DjangoTemplates
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from . import jobs, runner
from .conf import settings
from .databases import load_databases
from .forms import SearchForm
from .models import Job
from .programs import PRESETS, ParameterError, SearchParameters, programs_metadata

_BLOCK_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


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
        context["report"] = jobs.load_report(job)
        context["download_formats"] = list(runner.DOWNLOAD_FORMATS)
        return render_page(request, "blastkit/result.html", context)
    return render_page(request, "blastkit/job.html", context)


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
