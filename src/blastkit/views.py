from __future__ import annotations

import json
import logging
import re
import uuid
from functools import lru_cache

from django.http import FileResponse, Http404, HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import redirect
from django.template import engines
from django.template.backends.django import DjangoTemplates
from django.urls import reverse
from django.utils.cache import patch_vary_headers
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from . import annotate, downloads, export, history, jobs, ratelimit, runner, viewdata
from .conf import settings
from .databases import get_database, load_databases
from .forms import SUBJECT_CHOICE, SearchForm, evalue_label
from .models import Job
from .programs import PRESETS, PROGRAMS, ParameterError, SearchParameters, programs_metadata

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


def _edited_job(request) -> tuple[Job | None, bool]:
    """The job named by ``?job=<uuid>`` (Edit search), and whether one was asked for."""
    value = request.GET.get("job")
    if not value:
        return None, False
    try:
        job = Job.objects.get(pk=uuid.UUID(value))
    except (ValueError, Job.DoesNotExist):
        return None, True
    if job.is_expired or not job.query_path.is_file():
        return None, True
    return job, True


def _edit_initial(job: Job) -> dict:
    """Form values that repeat *job*'s search (spec v0.2 section 11)."""
    params = job.parameters
    program = PROGRAMS.get(job.program)
    low_complexity = params.get("low_complexity")
    if low_complexity is None:
        low_complexity = program.low_complexity_default if program else True
    initial = {
        "sequence": job.query_path.read_text(encoding="utf-8"),
        "database": job.database_key or SUBJECT_CHOICE,
        "extra_databases": job.keys[1:],
        "program": job.program,
        "task": job.task,
        "low_complexity": low_complexity,
    }
    if job.is_subject_search and job.subject_path.is_file():
        initial["subject"] = job.subject_path.read_text(encoding="utf-8")
    if params.get("evalue") is not None:
        initial["evalue"] = evalue_label(params["evalue"])
    for name in ("max_target_seqs", "preset", "word_size", "matrix"):
        if params.get(name) is not None:
            initial[name] = params[name]
    return initial


@require_http_methods(["GET", "POST"])
def search(request):
    edit_job, edit_asked = None, False
    limited = None
    if request.method == "POST":
        form = SearchForm(request.POST)
        if form.is_valid():
            client = ratelimit.client_id(request)
            try:
                ratelimit.check(client)
            except ratelimit.Limited as exc:
                limited = exc
                form.add_error(None, exc.message)
            else:
                job = jobs.submit(
                    form.parsed,
                    form.parameters,
                    form.selected_databases or None,
                    client=client,
                    subjects=form.subjects if form.is_subject_search else None,
                )
                response = redirect("blastkit:job", job_id=job.pk)
                history.add(request, response, job)
                return response
    else:
        edit_job, edit_asked = _edited_job(request)
        form = SearchForm(initial=_edit_initial(edit_job) if edit_job else None)
    databases = load_databases()
    page_data = {
        **programs_metadata(),
        "max_file_bytes": 2 * settings.MAX_TOTAL_LENGTH + 100_000,
        "max_subject_file_bytes": 2 * settings.MAX_SUBJECT_LENGTH + 100_000,
        "subject_choice": SUBJECT_CHOICE,
        "databases": {
            db.key: {"type": db.type, "description": db.description, "example": db.example_text()}
            for db in databases
        },
    }
    response = render_page(
        request,
        "blastkit/search.html",
        {
            "form": form,
            "databases": databases,
            "page_data": page_data,
            "show_history": history.has_history(request),
            "edit_job": edit_job,
            "edit_missing": edit_asked and edit_job is None,
            "edit_database_missing": bool(
                edit_job
                and not edit_job.is_subject_search
                and not set(edit_job.keys) <= {db.key for db in databases}
            ),
        },
        status=429 if limited else 200,
    )
    if limited:
        response["Retry-After"] = str(limited.retry_after)
    return response


@never_cache
@require_GET
def job(request, job_id):
    job = _get_job(job_id)
    context = {"job": job, "database": _database_title(job), "parameters": _parameters(job)}
    if job.status == Job.Status.DONE:
        context["download_formats"] = list(runner.DOWNLOAD_FORMATS)
        context["hsp_export"] = export.available(job)
        context["show_history"] = history.has_history(request)
        if job.is_multi_database:
            context["report_databases"] = _database_titles(job)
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
        mode, reason, modes = _sequence_mode(job)
        report = jobs.load_report(job)
        if modes:
            for query in report.queries:
                for hit in query.hits:
                    hit.full_sequence = modes.get(hit.db_key) != downloads.NONE
        stored = annotate.stored(viewdata.view_dir(job)) if interactive else None
        context.update(
            report=report,
            report_columns=annotate.apply(report, stored),
            sequence_mode=mode,
            sequence_reason=reason,
            table_rows=settings.RESULT_TABLE_ROWS,
            table_slice=f":{settings.RESULT_TABLE_ROWS}",
            alignment_slice=f":{settings.RESULT_ALIGNMENTS}",
        )
        if interactive:
            context["result_data"] = _result_page_data(job, mode, reason, modes)
        return render_page(request, "blastkit/result.html", context)
    return render_page(request, "blastkit/job.html", context)


@never_cache
@require_http_methods(["GET", "POST"])
def history_page(request):
    """The browser's recent searches (spec v0.3 section 10)."""
    if not history.enabled():
        raise Http404
    if request.method == "POST":
        response = redirect("blastkit:history")
        if request.POST.get("clear"):
            history.write(request, response, [])
        else:
            history.remove(request, response, request.POST.get("remove", ""))
        return response
    found, ids = history.jobs(request)
    rows = [
        {
            "job": job,
            "database": _database_title(job),
            "first_query": job.query_ids[0][0] if job.queries else "",
        }
        for job in found
    ]
    response = render_page(request, "blastkit/history.html", {"rows": rows})
    if ids != history.read(request):  # expired or deleted searches leave the history
        history.write(request, response, ids)
    return response


def _sequence_mode(job: Job) -> tuple[str, str, dict[str, str]]:
    """Whether full hit sequences can be downloaded for *job*, and why not.

    For a search in several databases, they can when one of the databases can give them;
    the third value is then the mode of each database, for the buttons of each hit.
    """
    if job.is_subject_search:
        return downloads.SUBJECT, "", {}
    if job.is_multi_database:
        modes = {key: _database_sequence_mode(job, key) for key in job.keys}
        available = [mode for mode, _reason in modes.values() if mode != downloads.NONE]
        mode, reason = (available[0], "") if available else modes[job.keys[0]]
        return mode, reason, {key: mode for key, (mode, _reason) in modes.items()}
    return (*_database_sequence_mode(job, job.database_key), {})


def _database_sequence_mode(job: Job, key: str) -> tuple[str, str]:
    database = get_database(key)
    if (
        database is None
        or not database.exists()
        or database.fingerprint() != job.fingerprint_of(key)
    ):
        return downloads.NONE, _(
            "The database has changed since this search was run, so full sequences are no "
            "longer available."
        )
    mode = downloads.sequence_mode(database)
    return mode, downloads.mode_reason(database, mode)


def _result_page_data(job: Job, mode: str, reason: str, modes: dict[str, str]) -> dict:
    """Settings-dependent data for the result page scripts (spec v0.2 4.2)."""
    alignments = reverse("blastkit:job_alignments", args=[job.pk, 0])
    single = reverse("blastkit:sequence", args=[job.pk, 0, 0])
    return {
        "report": reverse("blastkit:job_report", args=[job.pk]),
        "alignments": alignments[: -len("0.json")] + "{query}.json",
        "job": str(job.pk),
        "program": job.program,
        "query_type": job.query_type,
        "database": {"key": job.database_key, "title": _database_title(job)},
        "databases": [{"key": key, "title": title} for key, title in _database_titles(job)],
        "evalue_choices": [[v, evalue_label(v)] for v in settings.EVALUE_CHOICES],
        "sequences": {
            "mode": mode,
            "reason": reason,
            **({"modes": modes} if modes else {}),
            "full": reverse("blastkit:sequences", args=[job.pk, "full"]),
            "aligned": reverse("blastkit:sequences", args=[job.pk, "aligned"]),
            "alignments": reverse("blastkit:alignment_fasta", args=[job.pk]),
            "single": single[: -len("0/0/")] + "{query}/{hit}/",
            **(
                {fmt: reverse("blastkit:hsps", args=[job.pk, fmt]) for fmt in export.FORMATS}
                if export.available(job)
                else {}
            ),
        },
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
    database = request.GET.get("db") or None
    try:
        path = jobs.output_file(job, fmt, database)
    except jobs.JobError as exc:
        return render_page(
            request,
            "blastkit/message.html",
            {"job": job, "title": _("Download not available"), "message": str(exc)},
            status=409,
        )
    _outfmt, extension, content_type = runner.DOWNLOAD_FORMATS[fmt]
    kind, _dot, suffix = extension.rpartition(".")  # "full.tsv" -> "-full.tsv"
    part = f"-{database}" if job.is_multi_database and database in job.keys else ""
    filename = f"blast-{job.program}-{str(job.pk)[:8]}{part}{'-' + kind if kind else ''}.{suffix}"
    response = FileResponse(
        path.open("rb"), as_attachment=True, filename=filename, content_type=content_type
    )
    return response


# -- sequences and alignments as FASTA (spec v0.2 section 9) ---------------------------

SEQUENCE_KINDS = {"full": "sequences", "aligned": "aligned"}


def _download_error(request, job: Job, exc: downloads.DownloadError):
    return render_page(
        request,
        "blastkit/message.html",
        {"job": job, "title": _("Download not available"), "message": str(exc)},
        status=exc.status,
    )


def _selection(request, job: Job):
    """The hits named by the request and a file name part for them."""
    params = request.POST if request.method == "POST" else request.GET
    report = downloads.load_report(job)
    selected = downloads.select(
        report, scope=params.get("scope"), query=params.get("query"), hits=params.get("hits")
    )
    if params.get("hits") and len(selected) == 1:
        part = f"-q{selected[0].query + 1}-hit{selected[0].hit['num']}"
    elif params.get("hits"):
        part = "-selected"
    elif params.get("scope") == "query":
        part = f"-q{selected[0].query + 1}"
    else:
        part = ""
    return selected, part


def _fasta_response(lines, filename: str, attachment: bool = True) -> StreamingHttpResponse:
    response = StreamingHttpResponse(lines, content_type="text/plain; charset=utf-8")
    if attachment:
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _done_job(job_id) -> Job:
    job = _get_job(job_id)
    if job.status != Job.Status.DONE:
        raise downloads.DownloadError(_("This search has no results."), 409)
    return job


@require_http_methods(["GET", "POST"])
def sequences(request, job_id, kind):
    if kind not in SEQUENCE_KINDS:
        raise Http404
    job = _get_job(job_id)
    try:
        _done_job(job_id)
        selected, part = _selection(request, job)
        if kind == "full":
            lines = downloads.full_sequences(job, selected)
        else:
            lines = downloads.aligned_regions(job, selected)
    except downloads.DownloadError as exc:
        return _download_error(request, job, exc)
    name = f"blast-{job.program}-{str(job.pk)[:8]}{part}-{SEQUENCE_KINDS[kind]}.fa"
    return _fasta_response(lines, name)


@require_http_methods(["GET", "POST"])
def alignment_fasta(request, job_id):
    job = _get_job(job_id)
    try:
        _done_job(job_id)
        selected, part = _selection(request, job)
    except downloads.DownloadError as exc:
        return _download_error(request, job, exc)
    name = f"blast-{job.program}-{str(job.pk)[:8]}{part}-alignments.fa"
    return _fasta_response(downloads.alignment_fasta(job, selected), name)


@require_http_methods(["GET", "POST"])
def hsps(request, job_id, fmt):
    """HSPs as GFF3 or BED (spec v0.3 section 9)."""
    if fmt not in export.FORMATS:
        raise Http404
    job = _get_job(job_id)
    try:
        _done_job(job_id)
        if not export.available(job):
            raise downloads.DownloadError(
                _("GFF3 and BED are only offered for searches of nucleotide sequences."), 404
            )
        selected, part = _selection(request, job)
    except downloads.DownloadError as exc:
        return _download_error(request, job, exc)
    name = f"blast-{job.program}-{str(job.pk)[:8]}{part}-hsps.{export.FORMATS[fmt]}"
    return _fasta_response(export.WRITERS[fmt](job, selected), name)


@require_GET
def sequence(request, job_id, query, hit):
    """One hit's full sequence: plain text for the "Sequence" dialog, or a download."""
    job = _get_job(job_id)
    try:
        _done_job(job_id)
        report = downloads.load_report(job)
        selected = downloads.select(report, hits=f"{query}.{hit}")
        lines = downloads.full_sequences(job, selected)
    except downloads.DownloadError as exc:
        return HttpResponse(str(exc), status=exc.status, content_type="text/plain; charset=utf-8")
    name = f"blast-{job.program}-{str(job.pk)[:8]}-q{query + 1}-hit{hit}.fa"
    return _fasta_response(lines, name, attachment=request.GET.get("download") == "1")


def _database_title(job: Job) -> str:
    if job.is_subject_search:
        return ngettext(
            "Sequence entered by the user (%(count)d)",
            "Sequences entered by the user (%(count)d)",
            job.subject_count,
        ) % {"count": job.subject_count}
    return ", ".join(title for _key, title in _database_titles(job))


def _database_titles(job: Job) -> list[tuple[str, str]]:
    titles = {db.key: db.title for db in load_databases()}
    return [(key, titles.get(key, key)) for key in job.keys]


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
