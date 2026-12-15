"""Django system checks for the blastkit configuration (spec section 11)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from django.conf import settings as django_settings
from django.core.checks import Error, Warning, register

from . import runner
from .annotate import get_annotator
from .conf import DEFAULTS, JOB_BACKENDS, POSITIVE_INT_SETTINGS, settings
from .databases import DATABASE_TYPES, Database, DatabaseConfigError
from .links import get_callable

MIN_BLAST_VERSION = (2, 12, 0)
INLINE_TIMEOUT_LIMIT = 25


def _databases() -> tuple[list[Database], list[Error]]:
    errors: list[Error] = []
    databases: list[Database] = []
    seen: set[str] = set()
    for config in settings.DATABASES or []:
        try:
            db = Database.from_config(config)
        except DatabaseConfigError as exc:
            errors.append(Error(str(exc), id="blastkit.E002"))
            continue
        if db.key in seen:
            errors.append(Error(f"Duplicate database key {db.key!r}.", id="blastkit.E002"))
            continue
        seen.add(db.key)
        databases.append(db)
    for db_type in DATABASE_TYPES:
        defaults = [db.key for db in databases if db.type == db_type and db.default]
        if len(defaults) > 1:
            errors.append(
                Error(
                    f"More than one {db_type} database is marked as default: "
                    f"{', '.join(defaults)}.",
                    id="blastkit.E002",
                )
            )
    return databases, errors


@register()
def check_databases(app_configs: Any = None, **kwargs: Any) -> list[Any]:
    if not settings.DATABASES:
        return [
            Error(
                'BLASTKIT["DATABASES"] is empty; declare at least one BLAST database.',
                id="blastkit.E001",
            )
        ]
    databases, messages = _databases()
    for db in databases:
        if not db.exists():
            names = " or ".join(p.name for p in db.index_candidates())
            messages.append(
                Error(
                    f"BLAST database {db.key!r} not found: expected {names} in {db.path.parent}.",
                    hint="Check 'path' (the makeblastdb -out value, without extension) and 'type'.",
                    id="blastkit.E003",
                )
            )
        if db.hit_url:
            try:
                get_callable(db.hit_url)
            except Exception as exc:  # ImportError, or an error raised by the module
                messages.append(
                    Warning(
                        f"hit_url of database {db.key!r} cannot be imported: {exc}",
                        id="blastkit.W003",
                    )
                )
        if db.hit_annotator:
            try:
                get_annotator(db.hit_annotator)
            except Exception as exc:  # ImportError, or an error raised by the module
                messages.append(
                    Warning(
                        f"hit_annotator of database {db.key!r} cannot be imported: {exc}",
                        id="blastkit.W003",
                    )
                )
    return messages


@register()
def check_blast(app_configs: Any = None, **kwargs: Any) -> list[Any]:
    messages: list[Any] = []
    bin_dir = settings.BLAST_BIN_DIR
    where = f"in {bin_dir}" if bin_dir else "on PATH"
    needed = {"blast_formatter"}
    databases, _errors = _databases()
    types = {db.type for db in databases} or set(DATABASE_TYPES)
    from .programs import PROGRAMS

    needed |= {p.name for p in PROGRAMS.values() if p.db_type in types}
    missing = sorted(name for name in needed if runner.find_executable(name) is None)
    if missing:
        return [
            Error(
                f"BLAST+ programs not found {where}: {', '.join(missing)}.",
                hint='Install NCBI BLAST+ and set BLASTKIT["BLAST_BIN_DIR"] to its bin directory.',
                id="blastkit.E004",
            )
        ]
    version = runner.blast_version()
    if version is None:
        messages.append(
            Error(f"BLAST+ found {where} but 'blastn -version' failed.", id="blastkit.E004")
        )
    elif runner.parse_version(version) < MIN_BLAST_VERSION:
        minimum = ".".join(str(v) for v in MIN_BLAST_VERSION)
        messages.append(
            Warning(
                f"BLAST+ {version} is older than the minimum supported version {minimum}.",
                id="blastkit.W001",
            )
        )
    return messages


def _is_within(path: Path, parent: Any) -> bool:
    if not parent:
        return False
    try:
        path.resolve().relative_to(Path(parent).resolve())
    except ValueError:
        return False
    return True


@register()
def check_settings(app_configs: Any = None, **kwargs: Any) -> list[Any]:
    messages: list[Any] = []
    job_dir = settings.JOB_DIR
    public_dirs = [
        getattr(django_settings, "STATIC_ROOT", None),
        getattr(django_settings, "MEDIA_ROOT", None),
    ]
    for entry in getattr(django_settings, "STATICFILES_DIRS", []) or []:
        public_dirs.append(entry[1] if isinstance(entry, (list, tuple)) else entry)
    for public in public_dirs:
        if _is_within(job_dir, public):
            messages.append(
                Error(
                    f'BLASTKIT["JOB_DIR"] ({job_dir}) is inside a publicly served directory '
                    f"({public}).",
                    hint="Results must only be reachable through blastkit's views.",
                    id="blastkit.E005",
                )
            )
            break
    backend = settings.JOB_BACKEND
    if backend not in JOB_BACKENDS:
        messages.append(
            Error(
                f'BLASTKIT["JOB_BACKEND"] is {backend!r}; expected "worker" or "inline".',
                id="blastkit.E006",
            )
        )
    elif backend == "inline" and settings.TIMEOUT > INLINE_TIMEOUT_LIMIT:
        messages.append(
            Warning(
                f'BLASTKIT["TIMEOUT"] is {settings.TIMEOUT} seconds with the inline backend.',
                hint="Inline searches run inside the web request; keep TIMEOUT below the web "
                "server's timeout (gunicorn's default is 30 seconds), or use the worker backend.",
                id="blastkit.W002",
            )
        )
    from .programs import search_default_errors

    for message in search_default_errors():
        messages.append(Error(message, id="blastkit.E007"))
    history_size = settings.HISTORY_SIZE
    if isinstance(history_size, bool) or not isinstance(history_size, int) or history_size < 0:
        messages.append(
            Error(
                f'BLASTKIT["HISTORY_SIZE"] is {history_size!r}; it must be a whole number '
                "(0 turns the search history off).",
                id="blastkit.E008",
            )
        )
    for name in POSITIVE_INT_SETTINGS:
        value = getattr(settings, name)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            messages.append(
                Error(
                    f'BLASTKIT["{name}"] is {value!r}; it must be a positive whole number.',
                    id="blastkit.E008",
                )
            )
    messages.extend(_rate_limit_errors())
    unknown = settings.unknown_keys()
    if unknown:
        messages.append(
            Warning(f"Unknown BLASTKIT settings: {', '.join(unknown)}.", id="blastkit.W004")
        )
    return messages


def _rate_limit_errors() -> list[Any]:
    errors: list[Any] = []
    limits = settings.RATE_LIMIT
    known = DEFAULTS["RATE_LIMIT"]
    if not isinstance(limits, dict):
        return [
            Error(
                f'BLASTKIT["RATE_LIMIT"] is {limits!r}; expected a dictionary or None.',
                id="blastkit.E009",
            )
        ]
    unknown = sorted(set(limits) - set(known))
    if unknown:
        errors.append(
            Error(
                f'Unknown keys in BLASTKIT["RATE_LIMIT"]: {", ".join(unknown)}.',
                hint=f"Expected: {', '.join(known)}.",
                id="blastkit.E009",
            )
        )
    for name in known:
        value = limits[name]
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int) or value < 1
        ):
            errors.append(
                Error(
                    f'BLASTKIT["RATE_LIMIT"]["{name}"] is {value!r}; it must be a positive '
                    "whole number, or None for no limit.",
                    id="blastkit.E009",
                )
            )
    header = settings.CLIENT_IP_HEADER
    if header is not None and (
        not isinstance(header, str) or not header.isupper() or "-" in header
    ):
        errors.append(
            Error(
                f'BLASTKIT["CLIENT_IP_HEADER"] is {header!r}; expected a request.META key such as '
                '"HTTP_X_FORWARDED_FOR" or "HTTP_X_REAL_IP".',
                id="blastkit.E010",
            )
        )
    return errors
