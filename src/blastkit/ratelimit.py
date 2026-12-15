"""Limits on how often one client may submit searches (spec v0.3 section 4).

Clients are told apart by their IP address, which is never stored: jobs keep a
keyed hash of it (``Job.client``). Counting uses the jobs table, so the limits
hold across processes and need no cache.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from datetime import timedelta

from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from .conf import settings
from .models import Job

MINUTE = timedelta(minutes=1)
DAY = timedelta(days=1)
QUEUED_RETRY_SECONDS = 30


@dataclass
class Limited(Exception):
    message: str
    retry_after: int  # seconds

    def __str__(self) -> str:
        return self.message


def client_address(request) -> str:
    """The client's IP address: ``REMOTE_ADDR``, or the last address in the
    ``CLIENT_IP_HEADER`` (set by a trusted reverse proxy).

    The last one: a proxy appends the address it sees to an ``X-Forwarded-For`` the
    client sent (nginx's ``$proxy_add_x_forwarded_for``), so earlier ones can be made up.
    """
    header = settings.CLIENT_IP_HEADER
    if header:
        last = request.META.get(header, "").split(",")[-1].strip()
        if last:
            return last
    return request.META.get("REMOTE_ADDR", "") or ""


def client_id(request) -> str:
    """A keyed hash of the client's address (an IPv6 address counts as its /64 network)."""
    address = client_address(request)
    if not address:
        return ""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        pass  # not an address (a misconfigured header); hash it as it is
    else:
        if ip.version == 6 and not ip.ipv4_mapped:
            address = str(ipaddress.ip_network(f"{ip}/64", strict=False))
        elif ip.version == 6:
            address = str(ip.ipv4_mapped)
    return salted_hmac("blastkit.ratelimit", address, algorithm="sha256").hexdigest()[:16]


def _retry_after(jobs, window: timedelta, now) -> int:
    oldest = jobs.order_by("created_at").values_list("created_at", flat=True).first()
    if oldest is None:  # pragma: no cover - only if the jobs were deleted meanwhile
        return int(window.total_seconds())
    return max(1, int((oldest + window - now).total_seconds()) + 1)


def check(client: str) -> None:
    """Raise :class:`Limited` if *client* may not submit another search now."""
    if not client:
        return
    limits = settings.RATE_LIMIT
    now = timezone.now()
    mine = Job.objects.filter(client=client)
    per_minute = limits.get("SUBMISSIONS_PER_MINUTE")
    if per_minute:
        recent = mine.filter(created_at__gt=now - MINUTE)
        if recent.count() >= per_minute:
            raise Limited(
                _("Too many searches from your address. Please wait a minute and try again."),
                _retry_after(recent, MINUTE, now),
            )
    per_day = limits.get("SUBMISSIONS_PER_DAY")
    if per_day:
        today = mine.filter(created_at__gt=now - DAY)
        if today.count() >= per_day:
            raise Limited(
                _("Too many searches from your address today. Please try again later."),
                _retry_after(today, DAY, now),
            )
    queued = limits.get("QUEUED_PER_CLIENT")
    if queued:
        waiting = mine.filter(status__in=[Job.Status.QUEUED, Job.Status.RUNNING]).count()
        if waiting >= queued:
            raise Limited(
                ngettext(
                    "You already have %(count)d search waiting. Please wait for it to finish.",
                    "You already have %(count)d searches waiting. "
                    "Please wait for one of them to finish.",
                    waiting,
                )
                % {"count": waiting},
                QUEUED_RETRY_SECONDS,
            )
