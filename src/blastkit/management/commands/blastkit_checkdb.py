"""Check a FASTA file or a BLAST database before using it with blastkit."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from blastkit import downloads, runner
from blastkit.conf import settings
from blastkit.databases import NUCLEOTIDE, PROTEIN, Database
from blastkit.fasta import MAX_LOCAL_ID, scan_fasta

SHOW = 5


def _examples(items) -> str:
    items = list(items)
    shown = ", ".join(items[:SHOW])
    return shown + (f", ... ({len(items)} in total)" if len(items) > SHOW else "")


class Command(BaseCommand):
    help = (
        "Check a FASTA file (duplicate IDs, invalid characters, empty sequences) or a BLAST "
        "database (can it be opened, number of sequences, sequence ID index)."
    )

    def add_arguments(self, parser):
        parser.add_argument("path", help="A FASTA file, or a BLAST database path (no extension).")

    def handle(self, *args, path, **options):
        target = Path(path)
        if target.is_file():
            if not _is_database_file(target):
                self.check_fasta(target)
                return
            target = target.with_suffix("")
        db_type = _database_type(target)
        if db_type is None:
            raise CommandError(
                f"{path} is neither a FASTA file nor a BLAST database "
                "(expected e.g. NAME.nin / NAME.pin / NAME.nal next to the given path)."
            )
        self.check_database(target, db_type)

    # -- FASTA -------------------------------------------------------------------

    def check_fasta(self, path: Path) -> None:
        report = scan_fasta(path)
        write = self.stdout.write
        if report.sequences == 0:
            raise CommandError(f"{path}: no FASTA records found.")
        kind = report.main_type
        write(f"{path}: {report.sequences} sequences, {report.letters:,} letters ({kind}).")
        problems = 0
        if report.text_before_header:
            problems += 1
            write(self.style.WARNING("Text before the first '>' header is ignored by makeblastdb."))
        if len(report.types) > 1:
            problems += 1
            write(
                self.style.WARNING(
                    f"Mixed sequence types: {dict(report.types)}. A BLAST database holds one type."
                )
            )
        if report.empty:
            problems += 1
            write(
                self.style.WARNING(
                    f"{len(report.empty)} empty sequences: {_examples(report.empty)}"
                )
            )
        if report.invalid:
            problems += 1
            total = sum(sum(c.values()) for c in report.invalid.values())
            chars = Counter()
            for counter in report.invalid.values():
                chars.update(counter)
            write(
                self.style.WARNING(
                    f"{total} invalid characters in {len(report.invalid)} sequences "
                    f"({', '.join(repr(c) for c, _n in chars.most_common(SHOW))}); makeblastdb "
                    f"ignores them: {_examples(report.invalid)}"
                )
            )
        duplicates = report.duplicates
        reasons = []
        if duplicates:
            problems += 1
            reasons.append(f"{len(duplicates)} duplicate IDs")
            write(self.style.WARNING(f"{len(duplicates)} duplicate IDs: {_examples(duplicates)}"))
        if report.long_ids:
            problems += 1
            reasons.append(f"{len(report.long_ids)} IDs longer than {MAX_LOCAL_ID} characters")
            write(
                self.style.WARNING(
                    f"{len(report.long_ids)} IDs longer than {MAX_LOCAL_ID} characters: "
                    f"{_examples(report.long_ids)}"
                )
            )
        if report.sequence_like_ids:
            problems += 1
            reasons.append(f"{len(report.sequence_like_ids)} IDs that look like sequence")
            write(
                self.style.WARNING(
                    f"{len(report.sequence_like_ids)} IDs look like nucleotide sequence: "
                    f"{_examples(report.sequence_like_ids)}"
                )
            )
        if report.pipe_ids:
            write(
                self.style.WARNING(
                    f"{len(report.pipe_ids)} IDs contain '|' and will be read as NCBI-style "
                    f"IDs with -parse_seqids: {_examples(report.pipe_ids)}"
                )
            )

        dbtype = "nucl" if kind == NUCLEOTIDE else "prot"
        name = path.with_suffix("").name
        write("")
        if reasons:
            write(
                self.style.NOTICE(
                    f"Cannot use -parse_seqids ({'; '.join(reasons)}). Build without it:"
                )
            )
            write(f"  makeblastdb -in {path} -dbtype {dbtype} -out {name}")
            write(
                "Hit IDs are then taken from the first word of each title, so "
                "'hit_url': '.../{id}' still works."
            )
        else:
            write(self.style.SUCCESS("Suggested command:"))
            write(f"  makeblastdb -in {path} -dbtype {dbtype} -parse_seqids -out {name}")
        if not problems:
            write(self.style.SUCCESS("No problems found."))

    # -- database ----------------------------------------------------------------

    def check_database(self, path: Path, db_type: str) -> None:
        try:
            info = runner.database_info(path, db_type)
        except runner.BlastError as exc:
            raise CommandError(f"Cannot open the BLAST database {path}:\n{exc.detail}") from exc
        write = self.stdout.write
        write(f"{path}: {db_type} database '{info.title}', BLAST database version {info.version}.")
        write(f"{info.sequences:,} sequences, {info.letters:,} letters.")
        if info.has_seqids:
            write(
                self.style.SUCCESS(
                    f"Built with -parse_seqids (first ID: {info.first_id}); "
                    "hits report the original IDs."
                )
            )
        else:
            write(
                "Built without -parse_seqids; blastkit takes hit IDs from the first word of each "
                "title."
            )
        mode = downloads.mode_for(info)
        if mode == downloads.DIRECT:
            write("Full sequence download: direct (blastdbcmd fetches the hits by ID).")
        elif mode == downloads.SCAN:
            write(
                "Full sequence download: scan (no ID index; blastdbcmd reads the whole "
                f"database, which is within SEQUENCE_SCAN_MAX_BASES = "
                f"{settings.SEQUENCE_SCAN_MAX_BASES:,})."
            )
        else:
            write(
                self.style.WARNING(
                    "Full sequence download: none (no ID index and larger than "
                    f"SEQUENCE_SCAN_MAX_BASES = {settings.SEQUENCE_SCAN_MAX_BASES:,}). Users can "
                    "still download the aligned regions. Rebuild with -parse_seqids to offer "
                    "full sequences."
                )
            )
        write(self.style.SUCCESS("The database can be opened."))


def _is_database_file(path: Path) -> bool:
    return (
        len(path.suffix) == 4
        and path.suffix[1] in "np"
        and path.suffix[2:].isalpha()
        and (_database_type(path.with_suffix("")) is not None)
    )


def _database_type(path: Path) -> str | None:
    for db_type in (NUCLEOTIDE, PROTEIN):
        db = Database(key="check", title="check", path=path, type=db_type)
        if db.exists():
            return db_type
    return None
