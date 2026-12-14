"""``django-blastkit serve DIR``: a BLAST server for a folder of databases (spec v0.3 §3).

Finds the BLAST databases in DIR, configures a minimal Django site around them,
and runs it with the standard library's threading WSGI server plus a worker
thread for the queued searches. Meant for one computer or a lab network; public
sites use a normal Django deployment.
"""

from __future__ import annotations

import logging
import os
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import __version__, runner
from .fasta import is_fasta_name
from .makedb import MakeDbError, build_database, default_output

logger = logging.getLogger(__name__)

DATA_DIR_NAME = ".blastkit"
CLEANUP_INTERVAL = 24 * 3600  # seconds between removals of expired results
_VOLUME_RE = re.compile(r"\.\d{2,3}$")


@dataclass
class Found:
    key: str
    title: str
    path: Path
    type: str
    sequences: int
    letters: int
    label: str  # path relative to the folder it was found in

    def settings_entry(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "path": self.path,
            "type": self.type,
            "description": f"{self.sequences:,} sequences, {self.letters:,} letters ({self.label})",
        }


@dataclass
class Discovery:
    databases: list[Found] = field(default_factory=list)
    unbuilt: list[Path] = field(default_factory=list)  # FASTA files without a database


def database_key(label: str, taken: set[str]) -> str:
    """A unique key from a relative path: ``proteins/swissprot`` -> ``proteins-swissprot``."""
    base = re.sub(r"[^A-Za-z0-9_-]+", "-", label).strip("-") or "db"
    key, n = base, 2
    while key in taken:
        key, n = f"{base}-{n}", n + 1
    taken.add(key)
    return key


def _relative(path: Path, *roots: Path) -> str:
    for root in roots:
        try:
            return path.relative_to(root).as_posix()
        except ValueError:
            continue
    return path.name  # pragma: no cover - blastdbcmd lists paths below the folders given


def discover(root: Path, data_dir: Path) -> Discovery:
    """The databases in *root* and in ``data_dir/databases``, and the FASTA files without one."""
    root = root.resolve()
    built_dir = (data_dir / "databases").resolve()
    listed = runner.list_databases(root)
    if built_dir.is_dir() and not built_dir.is_relative_to(root):
        listed += runner.list_databases(built_dir)
    paths = {item.path.resolve() for item in listed}
    discovery = Discovery()
    taken: set[str] = set()
    seen: set[Path] = set()
    sources: set[str] = set()  # titles that name the FASTA file a database was built from
    for item in sorted(listed, key=lambda i: _relative(i.path.resolve(), built_dir, root)):
        path = item.path.resolve()
        seen.add(path)
        volume = _VOLUME_RE.search(path.name)
        if volume and path.with_name(path.name[: volume.start()]) in paths:
            continue  # one volume of a database that is listed itself
        label = _relative(path, built_dir, root)
        sources.add(Path(item.title).name)
        discovery.databases.append(
            Found(
                key=database_key(label, taken),
                title=display_title(item.title, path),
                path=path,
                type=item.type,
                sequences=item.sequences,
                letters=item.letters,
                label=label,
            )
        )
    for fasta in _fasta_files(root, data_dir):
        out = default_output(fasta)
        rebuilt = built_out(fasta, root, data_dir).resolve()
        if out.resolve() in seen or rebuilt in seen or fasta.name in sources:
            continue
        discovery.unbuilt.append(fasta)
    return discovery


def display_title(title: str, path: Path) -> str:
    """The database title, or its file name when the title is just the FASTA file's name
    (the ``makeblastdb`` default)."""
    if not title.strip() or is_fasta_name(Path(title)) or "/" in title:
        return path.name
    return title


def _fasta_files(root: Path, data_dir: Path) -> list[Path]:
    data_dir = data_dir.resolve()
    found = []
    for directory, subdirs, files in os.walk(root):
        here = Path(directory)
        subdirs[:] = sorted(
            d for d in subdirs if not d.startswith(".") and (here / d).resolve() != data_dir
        )
        found.extend(here / name for name in sorted(files) if is_fasta_name(Path(name)))
    return found


def built_out(fasta: Path, root: Path, data_dir: Path) -> Path:
    """Where ``--build`` puts the database for *fasta*."""
    relative = default_output(fasta.resolve()).relative_to(root.resolve())
    return data_dir / "databases" / relative


def build_missing(
    discovery: Discovery, root: Path, data_dir: Path, say: Callable[[str], None]
) -> int:
    """Build a database for every FASTA file without one. Returns the number built."""
    built = 0
    for fasta in discovery.unbuilt:
        out = built_out(fasta, root, data_dir)
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            result = build_database(fasta, out, title=out.name)
        except (MakeDbError, runner.BlastError) as exc:
            say(f"  could not build {fasta}: {exc}")
            continue
        note = (
            "" if result.parse_seqids else f" (without -parse_seqids: {'; '.join(result.reasons)})"
        )
        say(f"  built {out} from {fasta} ({result.report.sequences:,} sequences){note}")
        built += 1
    return built


def secret_key(data_dir: Path) -> str:
    """The site's secret key, created on first use and kept in ``data_dir/secret_key``."""
    path = data_dir / "secret_key"
    if path.exists():
        return path.read_text().strip()
    key = secrets.token_urlsafe(50)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(key + "\n")
    return key


def django_settings(
    *, data_dir: Path, blast_bin: str, threads: int, timeout: int, title: str
) -> dict[str, Any]:
    """Settings for ``settings.configure()``; the databases are added after discovery."""
    return {
        "DEBUG": False,
        "SECRET_KEY": secret_key(data_dir),
        "ALLOWED_HOSTS": ["*"],
        "INSTALLED_APPS": ["django.contrib.staticfiles", "blastkit"],
        "MIDDLEWARE": [
            "django.middleware.security.SecurityMiddleware",
            "django.middleware.common.CommonMiddleware",
            "django.middleware.csrf.CsrfViewMiddleware",
            "django.middleware.clickjacking.XFrameOptionsMiddleware",
        ],
        "ROOT_URLCONF": "blastkit.serve_urls",
        "TEMPLATES": [
            {
                "BACKEND": "django.template.backends.django.DjangoTemplates",
                "APP_DIRS": True,
                "OPTIONS": {
                    "context_processors": [
                        "django.template.context_processors.request",
                        "blastkit.serve.context",
                    ]
                },
            }
        ],
        "DATABASES": {
            "default": {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": data_dir / "blastkit.sqlite3",
                # The web threads and the worker thread write at the same time.
                "OPTIONS": {
                    "timeout": 30,
                    "transaction_mode": "IMMEDIATE",
                    "init_command": "PRAGMA journal_mode=WAL;",
                },
            }
        },
        "DEFAULT_AUTO_FIELD": "django.db.models.BigAutoField",
        "USE_TZ": True,
        "STATIC_URL": "/static/",
        "LOGGING": {
            "version": 1,
            "disable_existing_loggers": False,
            "handlers": {"console": {"class": "logging.StreamHandler"}},
            "loggers": {
                "django.request": {"handlers": ["console"], "level": "ERROR"},
                "blastkit": {"handlers": ["console"], "level": "WARNING"},
            },
        },
        "BLASTKIT": {
            "BLAST_BIN_DIR": blast_bin,
            "DATABASES": [],
            "JOB_BACKEND": "worker",
            "JOB_DIR": data_dir / "jobs",
            "THREADS": threads,
            "TIMEOUT": timeout,
            "BASE_TEMPLATE": "blastkit/serve/base.html",
            "LOAD_BOOTSTRAP": True,
            "RATE_LIMIT": None,  # one computer or a lab network
        },
        "BLASTKIT_SERVE": {
            "title": title,
            "version": __version__,
            "blast_version": None,
        },
    }


def context(request) -> dict[str, Any]:
    """Template context processor: the site title and versions for the page frame."""
    from django.conf import settings

    return {"blastkit_serve": getattr(settings, "BLASTKIT_SERVE", {})}


class Worker(threading.Thread):
    """Runs queued searches one after another, like ``manage.py blastkit_worker``."""

    def __init__(self, poll_interval: float = 1.0):
        super().__init__(name="blastkit-worker", daemon=True)
        self.poll_interval = poll_interval
        self.stopping = threading.Event()
        self.processed = 0
        self._last_cleanup = 0.0

    def run(self) -> None:
        from django.db import close_old_connections, connections

        from . import jobs

        name = jobs.worker_name()
        jobs.recover_interrupted()
        while not self.stopping.is_set():
            close_old_connections()
            try:
                self.cleanup()
                job = jobs.run_next(name)
            except Exception:  # keep serving; the next search may work
                logger.exception("The blastkit worker thread failed")
                job = None
            if job is not None:
                self.processed += 1
                continue
            self.stopping.wait(self.poll_interval)
        if threading.current_thread() is self:
            connections.close_all()  # this thread's own connections

    def cleanup(self) -> None:
        """Remove expired results once a day (``manage.py blastkit_cleanup``)."""
        from . import jobs
        from .conf import settings

        now = time.monotonic()
        if self._last_cleanup and now - self._last_cleanup < CLEANUP_INTERVAL:
            return
        self._last_cleanup = now
        for job in jobs.expired_jobs(settings.RESULT_RETENTION_DAYS).exclude(status="running"):
            jobs.delete_job(job)

    def stop(self) -> None:
        self.stopping.set()


def application():
    """The WSGI application, with static files served from the installed apps."""
    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from django.core.wsgi import get_wsgi_application

    return StaticFilesHandler(get_wsgi_application())


# -- running ---------------------------------------------------------------------------


def add_arguments(parser) -> None:
    parser.add_argument("folder", help="Folder with BLAST databases (searched recursively).")
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Address to listen on (default: 127.0.0.1, this computer only; "
        "0.0.0.0 for every network interface).",
    )
    parser.add_argument("--port", type=int, default=8000, help="Port (default: 8000).")
    parser.add_argument(
        "--data",
        metavar="DIR",
        help=f"Folder for results, the site's database and built BLAST databases "
        f"(default: FOLDER/{DATA_DIR_NAME}).",
    )
    parser.add_argument(
        "--build", action="store_true", help="Build databases for FASTA files that have none."
    )
    parser.add_argument("--threads", type=int, default=1, help="Threads per search (default: 1).")
    parser.add_argument(
        "--timeout",
        type=int,
        default=600,
        help="Seconds before a search is stopped (default: 600).",
    )
    parser.add_argument("--title", help="Site title (default: 'BLAST' and the folder name).")
    parser.add_argument("--open", action="store_true", help="Open the site in a web browser.")
    parser.add_argument("--verbose", action="store_true", help="Log every request.")


def run(args, blast_bin: str | None) -> int:
    import sys

    def say(text: str = "") -> None:
        print(text, flush=True)

    def fail(text: str) -> int:
        print(f"Error: {text}", file=sys.stderr, flush=True)
        return 2

    root = Path(args.folder).expanduser()
    if not root.is_dir():
        return fail(f"{root} is not a folder.")
    if args.threads < 1 or args.timeout < 1:
        return fail("--threads and --timeout must be at least 1.")
    data_dir = Path(args.data).expanduser() if args.data else root / DATA_DIR_NAME
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        (data_dir / "jobs").mkdir(exist_ok=True)
    except OSError as exc:
        return fail(f"cannot create {data_dir} ({exc.strerror}); choose a folder with --data.")
    data_dir = data_dir.resolve()

    import django
    from django.conf import settings

    settings.configure(
        **django_settings(
            data_dir=data_dir,
            blast_bin=blast_bin or os.environ.get("BLAST_BIN_DIR", ""),
            threads=args.threads,
            timeout=args.timeout,
            title=args.title or f"BLAST · {root.resolve().name}",
        )
    )
    django.setup()

    version = runner.blast_version()
    if version is None:
        return fail(
            "BLAST+ was not found. Install it (see the installation guide) and put it on PATH, "
            "or give its folder with --blast-bin."
        )
    settings.BLASTKIT_SERVE["blast_version"] = version
    say(f"django-blastkit {__version__} with BLAST+ {version}")

    try:
        discovery = discover(root, data_dir)
        if args.build and discovery.unbuilt:
            say(f"Building {len(discovery.unbuilt)} database(s) in {data_dir / 'databases'}:")
            if build_missing(discovery, root, data_dir, say):
                discovery = discover(root, data_dir)
    except runner.BlastError as exc:
        return fail(f"{exc}\n{exc.stderr.strip()}")
    _print_databases(root, discovery, say)
    if not discovery.databases:
        return fail(
            f"no BLAST databases in {root}. Build one with 'django-blastkit makedb FILE.fa', "
            "or start with --build to build one for each FASTA file."
        )
    settings.BLASTKIT["DATABASES"] = [found.settings_entry() for found in discovery.databases]

    from django.core import checks
    from django.core.management import call_command

    call_command("migrate", interactive=False, verbosity=0)
    problems = [m for m in checks.run_checks() if m.level >= checks.WARNING]
    for message in problems:
        say(f"{'Error' if message.is_serious() else 'Warning'}: {message.msg}")
    if any(message.is_serious() for message in problems):
        return 1

    server = _make_server(args.host, args.port, args.verbose)
    if isinstance(server, str):
        return fail(server)
    worker = Worker()
    worker.start()
    shown = "localhost" if args.host in ("127.0.0.1", "localhost") else args.host
    url = f"http://{'[' + shown + ']' if ':' in shown else shown}:{args.port}/"
    say(f"Results are kept in {data_dir} for 30 days.")
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        say(
            "Anyone who can reach this computer can use the server. "
            "For a public site, follow the deployment guide."
        )
    say(f"Serving on {url}  (press Ctrl+C to stop)")
    if args.open:
        import webbrowser

        webbrowser.open(url.replace("0.0.0.0", "localhost"))  # noqa: S104
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        say("\nStopping...")
    finally:
        server.server_close()
        worker.stop()
        worker.join(5)
    return 0


def _print_databases(root: Path, discovery: Discovery, say: Callable[[str], None]) -> None:
    if discovery.databases:
        say(f"Databases in {root}:")
        width = max(len(found.key) for found in discovery.databases)
        for found in discovery.databases:
            say(
                f"  {found.key:<{width}}  {found.type:<10}  {found.sequences:>12,} sequences  "
                f"{found.title}"
            )
    if discovery.unbuilt:
        say("FASTA files without a database (start with --build to build them):")
        for fasta in discovery.unbuilt:
            say(f"  {fasta}")


def _make_server(host: str, port: int, verbose: bool):
    import socket
    from socketserver import ThreadingMixIn
    from wsgiref.simple_server import WSGIRequestHandler, WSGIServer

    class Server(ThreadingMixIn, WSGIServer):
        daemon_threads = True
        allow_reuse_address = True
        address_family = socket.AF_INET6 if ":" in host else socket.AF_INET

    class Handler(WSGIRequestHandler):
        def log_message(self, format, *args):
            if verbose:
                super().log_message(format, *args)

    try:
        server = Server((host, port), Handler)
    except OSError as exc:
        if exc.errno == 98 or "in use" in str(exc):
            return f"port {port} is already in use; choose another with --port."
        return f"cannot listen on {host}:{port} ({exc.strerror or exc})."
    server.set_app(application())
    return server
