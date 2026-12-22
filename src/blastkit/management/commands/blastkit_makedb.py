"""Build a BLAST database from a FASTA file (spec v0.3 section 2)."""

from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from blastkit import runner
from blastkit.databases import NUCLEOTIDE, PROTEIN
from blastkit.makedb import MakeDbError, build_database, settings_entry


class Command(BaseCommand):
    cli_name: str | None = None  # set when run as ``django-blastkit makedb``
    requires_system_checks = []  # also runs without a configured site (django-blastkit makedb)
    help = (
        "Build a BLAST database from a FASTA file (plain or .gz). The sequence type and "
        "whether to use -parse_seqids are chosen automatically."
    )

    def add_arguments(self, parser):
        parser.add_argument("fasta", help="FASTA file, optionally gzip-compressed (.gz).")
        parser.add_argument(
            "--out", help="Database path without extension (default: next to the FASTA file)."
        )
        parser.add_argument("--title", help="Database title (default: the output name).")
        parser.add_argument("--type", choices=[NUCLEOTIDE, PROTEIN], dest="db_type")
        parser.add_argument(
            "--no-parse-seqids",
            action="store_true",
            help="Build without -parse_seqids even if the IDs allow it.",
        )
        parser.add_argument("--force", action="store_true", help="Replace an existing database.")

    def handle(self, *args, fasta, out, title, db_type, no_parse_seqids, force, **options):
        write = self.stdout.write
        try:
            result = build_database(
                Path(fasta),
                Path(out) if out else None,
                title=title,
                db_type=db_type,
                parse_seqids=False if no_parse_seqids else None,
                force=force,
            )
        except MakeDbError as exc:
            raise CommandError(str(exc), returncode=2) from exc
        except runner.BlastError as exc:
            raise CommandError(f"{exc}\n{exc.stderr.strip()}".strip(), returncode=1) from exc
        report = result.report
        write(
            f"Built {result.db_type} database {result.path} from {report.sequences:,} "
            f"sequences ({report.letters:,} letters)."
        )
        if result.parse_seqids:
            write(
                "Sequence IDs are indexed (-parse_seqids): full sequences can be downloaded by ID."
            )
        elif no_parse_seqids:
            write("Built without -parse_seqids, as requested.")
        else:
            write(
                self.style.WARNING(
                    f"Built without -parse_seqids ({'; '.join(result.reasons)}). Hit IDs are the "
                    "first word of each title; full sequences are found by scanning the database."
                )
            )
        if report.empty or report.invalid:
            checkdb = "django-blastkit checkdb" if self.cli_name else "manage.py blastkit_checkdb"
            write(
                self.style.WARNING(
                    "Some sequences are empty or contain invalid characters; run "
                    f"'{checkdb} {fasta}' for details."
                )
            )
        write("")
        write("Add it to BLASTKIT['DATABASES'] in settings.py:")
        write(settings_entry(result))
