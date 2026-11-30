"""Run queued BLAST jobs. Use one systemd service per worker process."""

from __future__ import annotations

import signal
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from blastkit import jobs
from blastkit.conf import settings


class Command(BaseCommand):
    help = "Execute queued BLAST jobs (the 'worker' job backend)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--once",
            action="store_true",
            help="Process the jobs currently queued, then exit.",
        )
        parser.add_argument(
            "--poll-interval",
            type=float,
            default=None,
            help="Seconds between queue checks when idle "
            '(default: BLASTKIT["WORKER_POLL_INTERVAL"]).',
        )

    def handle(self, *args, once=False, poll_interval=None, **options):
        self.stopping = False
        interval = settings.WORKER_POLL_INTERVAL if poll_interval is None else poll_interval
        previous = {sig: signal.signal(sig, self._stop) for sig in (signal.SIGTERM, signal.SIGINT)}
        name = jobs.worker_name()
        try:
            recovered = jobs.recover_interrupted()
            if recovered:
                self.stderr.write(f"Marked {recovered} interrupted job(s) as failed.")
            self.stdout.write(f"blastkit worker {name} started.")
            processed = self._loop(name, once, interval)
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)
        self.stdout.write(f"blastkit worker {name} stopped after {processed} job(s).")

    def _stop(self, signum, frame):
        if not self.stopping:
            self.stderr.write("Stopping after the current job...")
        self.stopping = True

    def _loop(self, name: str, once: bool, interval: float) -> int:
        processed = 0
        while not self.stopping:
            close_old_connections()
            job = jobs.run_next(name)
            if job is not None:
                processed += 1
                self.stdout.write(f"Job {job.pk}: {job.status}")
                continue
            if once:
                break
            self._sleep(interval)
        close_old_connections()
        return processed

    def _sleep(self, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while not self.stopping and time.monotonic() < deadline:
            time.sleep(min(0.2, max(0.0, deadline - time.monotonic())))
