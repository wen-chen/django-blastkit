"""Delete expired BLAST jobs and their files."""

from __future__ import annotations

import shutil

from django.core.management.base import BaseCommand, CommandError

from blastkit import jobs
from blastkit.conf import settings


class Command(BaseCommand):
    help = "Delete BLAST jobs older than RESULT_RETENTION_DAYS, and orphaned job directories."

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            default=None,
            help="Delete jobs older than this many days "
            '(default: BLASTKIT["RESULT_RETENTION_DAYS"]).',
        )
        parser.add_argument(
            "--dry-run", action="store_true", help="Show what would be deleted without deleting."
        )

    def handle(self, *args, days=None, dry_run=False, **options):
        days = settings.RESULT_RETENTION_DAYS if days is None else days
        if days < 0:
            raise CommandError("--days must not be negative.")
        expired = list(jobs.expired_jobs(days).exclude(status="running"))
        orphans = jobs.orphan_directories()
        verb = "Would delete" if dry_run else "Deleted"
        if not dry_run:
            for job in expired:
                jobs.delete_job(job)
            for directory in orphans:
                shutil.rmtree(directory, ignore_errors=True)
        self.stdout.write(
            f"{verb} {len(expired)} job(s) older than {days} day(s) "
            f"and {len(orphans)} orphaned director{'y' if len(orphans) == 1 else 'ies'}."
        )
        if dry_run and options["verbosity"] >= 2:
            for job in expired:
                self.stdout.write(f"  job {job.pk} ({job.created_at:%Y-%m-%d})")
            for directory in orphans:
                self.stdout.write(f"  directory {directory}")
