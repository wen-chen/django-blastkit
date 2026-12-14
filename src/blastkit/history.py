"""Recent searches of a browser (spec v0.3 section 10).

The IDs of the last ``HISTORY_SIZE`` jobs submitted from the search page are kept in a
signed cookie: no login and no sessions app are needed, and a changed cookie is ignored.
Removing a search from the history only changes the cookie; the job itself stays and its
link keeps working until it expires.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from django.core import signing
from django.urls import reverse

from .conf import settings
from .models import Job

if TYPE_CHECKING:
    from django.http import HttpRequest, HttpResponse

COOKIE = "blastkit_history"
SALT = "blastkit.history"


def enabled() -> bool:
    return settings.HISTORY_SIZE > 0


def cookie_path() -> str:
    """The cookie is only sent to blastkit's own URLs."""
    return reverse("blastkit:search")


def read(request: HttpRequest) -> list[str]:
    """Job IDs in the cookie, newest first; [] when it is missing or was changed."""
    raw = request.COOKIES.get(COOKIE)
    if not raw or not enabled():
        return []
    try:
        value = signing.loads(raw, salt=SALT)
    except signing.BadSignature:
        return []
    if not isinstance(value, list):
        return []
    ids: list[str] = []
    for item in value:
        try:
            job_id = str(uuid.UUID(str(item)))
        except ValueError:
            continue
        if job_id not in ids:
            ids.append(job_id)
    return ids[: settings.HISTORY_SIZE]


def write(request: HttpRequest, response: HttpResponse, ids: list[str]) -> None:
    """Store *ids* in the cookie, or delete it when there are none."""
    if not ids:
        response.delete_cookie(COOKIE, path=cookie_path(), samesite="Lax")
        return
    response.set_cookie(
        COOKIE,
        signing.dumps(ids[: settings.HISTORY_SIZE], salt=SALT, compress=True),
        max_age=settings.RESULT_RETENTION_DAYS * 24 * 3600,
        path=cookie_path(),
        secure=request.is_secure(),
        httponly=True,
        samesite="Lax",
    )


def add(request: HttpRequest, response: HttpResponse, job: Job) -> None:
    """Put *job* first in the history of the browser that submitted it."""
    if not enabled():
        return
    job_id = str(job.pk)
    write(request, response, [job_id, *(i for i in read(request) if i != job_id)])


def remove(request: HttpRequest, response: HttpResponse, job_id: str) -> None:
    write(request, response, [i for i in read(request) if i != job_id])


def jobs(request: HttpRequest) -> tuple[list[Job], list[str]]:
    """The jobs of the history that still exist and have not expired, newest first,
    and the IDs to keep in the cookie (the others are dropped)."""
    ids = read(request)
    found = Job.objects.in_bulk(ids)
    kept = [found[uuid.UUID(i)] for i in ids if uuid.UUID(i) in found]
    kept = [job for job in kept if not job.is_expired]
    return kept, [str(job.pk) for job in kept]


def has_history(request: HttpRequest) -> bool:
    """Whether to show the "History" link (a cookie is there; it may hold expired jobs)."""
    return bool(read(request))
