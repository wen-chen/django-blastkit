"""The ``django-blastkit`` command: BLAST tools without a Django project (spec v0.3).

    django-blastkit serve ./dbs/                run a BLAST server for a folder of databases
    django-blastkit makedb transcripts.fa       build a BLAST database
    django-blastkit checkdb transcripts.fa      check a FASTA file or a BLAST database
    django-blastkit version                     show the versions

Each subcommand configures a minimal Django environment in this process.
"""

from __future__ import annotations

import argparse
import os
import sys

from . import __version__

DESCRIPTION = "BLAST tools from django-blastkit that need no Django project."


def configure(blast_bin: str | None = None, **extra) -> None:
    """Configure Django for a command-line run (only once per process)."""
    from django.conf import settings

    if not settings.configured:
        _configure_fresh(blast_bin, **extra)


def _configure_fresh(blast_bin: str | None, **extra) -> None:
    # Runs only in a fresh process; tested with subprocess (tests/test_makedb.py).
    import django
    from django.conf import settings

    blastkit = {"BLAST_BIN_DIR": blast_bin or os.environ.get("BLAST_BIN_DIR", "")}
    blastkit.update(extra.pop("BLASTKIT", {}))
    settings.configure(INSTALLED_APPS=["blastkit"], USE_TZ=True, BLASTKIT=blastkit, **extra)
    django.setup()


def _run_command(name: str, subcommand: str, rest: list[str]) -> int:
    """Run blastkit's management command *name* as ``django-blastkit <subcommand>``."""
    from django.core.management import load_command_class

    command = load_command_class("blastkit", name)
    command.cli_name = f"django-blastkit {subcommand}"  # for hints that name a command
    try:
        command.run_from_argv(["django-blastkit", subcommand, *rest])
    except SystemExit as exc:
        return int(exc.code or 0)
    return 0


def _makedb(args: argparse.Namespace, rest: list[str]) -> int:
    configure(args.blast_bin)
    return _run_command("blastkit_makedb", "makedb", rest)


def _checkdb(args: argparse.Namespace, rest: list[str]) -> int:
    configure(args.blast_bin)
    # The system checks need BLASTKIT["DATABASES"], which a command-line run does not have
    return _run_command("blastkit_checkdb", "checkdb", ["--skip-checks", *rest])


def _version(args: argparse.Namespace, rest: list[str]) -> int:
    import django

    configure(args.blast_bin)
    from . import runner

    print(f"django-blastkit {__version__}")
    print(f"Django {django.get_version()}")
    print(f"Python {sys.version.split()[0]}")
    print(f"BLAST+ {runner.blast_version() or 'not found (install it or use --blast-bin)'}")
    return 0


def _serve(args: argparse.Namespace, rest: list[str]) -> int:
    from . import serve

    sub = argparse.ArgumentParser(
        prog="django-blastkit serve",
        description="Run a BLAST server for the databases in a folder.",
    )
    serve.add_arguments(sub)
    return serve.run(sub.parse_args(rest), args.blast_bin)


COMMANDS = {
    "serve": (_serve, "Run a BLAST server for the databases in a folder."),
    "makedb": (_makedb, "Build a BLAST database from a FASTA file."),
    "checkdb": (_checkdb, "Check a FASTA file or a BLAST database."),
    "version": (_version, "Show the versions of django-blastkit, Django, Python and BLAST+."),
}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="django-blastkit", description=DESCRIPTION)
    p.add_argument("--version", action="version", version=f"django-blastkit {__version__}")
    p.add_argument(
        "--blast-bin",
        metavar="DIR",
        help="Directory of the BLAST+ programs (default: $BLAST_BIN_DIR, then PATH).",
    )
    sub = p.add_subparsers(dest="command", metavar="COMMAND")
    for name, (_func, help_text) in COMMANDS.items():
        sub.add_parser(name, help=help_text, add_help=False)
    return p


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    p = parser()
    args, rest = p.parse_known_args(argv)
    if not args.command:
        p.print_help()
        return 2
    func, _help = COMMANDS[args.command]
    return func(args, rest)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
