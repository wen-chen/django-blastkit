"""Resolving hit links from a database's ``hit_url`` setting (spec section 8)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from functools import lru_cache
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlsplit

from django.utils.module_loading import import_string

if TYPE_CHECKING:
    from .databases import Database
    from .results import Hit

logger = logging.getLogger("blastkit")

_SAFE_SCHEMES = ("", "http", "https")
_warned: set[tuple[str, str]] = set()


def is_format_string(hit_url: Any) -> bool:
    return isinstance(hit_url, str) and ("{" in hit_url or "/" in hit_url)


@lru_cache(maxsize=64)
def _import(path: str) -> Callable[..., Any]:
    return import_string(path)


def get_callable(hit_url: Any) -> Callable[..., Any] | None:
    """The callable for *hit_url*, or None when it is a format string or empty.

    Raises ImportError when a dotted path cannot be imported.
    """
    if callable(hit_url):
        return hit_url
    if not hit_url or is_format_string(hit_url):
        return None
    return _import(hit_url)


def _warn_once(db_key: str, message: str, *args: Any) -> None:
    marker = (db_key, message)
    if marker in _warned:
        return
    _warned.add(marker)
    logger.warning(message, *args)


def format_fields(hit: Hit, db_key: str) -> dict[str, Any]:
    def q(value: str) -> str:
        return quote(value, safe="")

    return {
        "id": q(hit.id),
        "title": q(hit.title),
        "title_words": [q(word) for word in hit.title_words],
        "accession": q(hit.accession),
        "db_key": q(db_key),
    }


def hit_url(hit: Hit, database: Database) -> str | None:
    """The link for *hit*, or None. Errors are logged, never raised."""
    spec = database.hit_url
    if not spec:
        return None
    try:
        func = get_callable(spec)
    except Exception as exc:  # ImportError, or any error raised by the module itself
        _warn_once(database.key, "Cannot import hit_url for database %r: %r", database.key, exc)
        return None

    if func is None:
        try:
            url = spec.format_map(format_fields(hit, database.key))
        except (IndexError, KeyError, ValueError, AttributeError, TypeError) as exc:
            _warn_once(
                database.key,
                "hit_url %r for database %r failed for hit %r: %s",
                spec,
                database.key,
                hit.id,
                exc,
            )
            return None
    else:
        try:
            url = func(hit, database)
        except Exception as exc:
            _warn_once(
                database.key, "hit_url callable for database %r raised: %r", database.key, exc
            )
            return None

    if not url:
        return None
    url = str(url)
    if urlsplit(url).scheme.lower() not in _SAFE_SCHEMES:
        _warn_once(database.key, "Ignoring unsafe hit_url for database %r.", database.key)
        return None
    return url


def annotate(report: Any, database: Database) -> None:
    """Set ``hit.url`` on every hit of a :class:`~blastkit.results.Report`."""
    if not database.hit_url:
        return
    for query in report.queries:
        for hit in query.hits:
            hit.url = hit_url(hit, database)
