"""Delete expired BLAST jobs and their files; optionally rebuild the result page data."""

from __future__ import annotations

import shutil

from django.core.management.base import BaseCommand, CommandError

from blastkit import jobs, viewdata
from blastkit.conf import settings
from blastkit.models import Job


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
        parser.add_argument(
            "--refresh-views",
            action="store_true",
            help="Also rebuild the result page data of the remaining finished jobs, for "
            "example to pick up changed hit_annotator data.",
        )

    def handle(self, *args, days=None, dry_run=False, refresh_views=False, **options):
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
        if refresh_views:
            self.refresh_views({job.pk for job in expired}, dry_run)

    def refresh_views(self, deleted: set, dry_run: bool) -> None:
        finished = Job.objects.filter(status=Job.Status.DONE).exclude(pk__in=deleted)
        if dry_run:
            self.stdout.write(f"Would rebuild the result page data of {finished.count()} job(s).")
            return
        rebuilt = failed = 0
        for job in finished.iterator():
            try:
                viewdata.prepare(job)
            except viewdata.ResultTooLarge:
                continue
            except viewdata.PrepareError as exc:
                failed += 1
                self.stderr.write(f"Job {job.pk}: {exc}")
                continue
            rebuilt += 1
        self.stdout.write(
            f"Rebuilt the result page data of {rebuilt} job(s)"
            + (f"; {failed} failed." if failed else ".")
        )
