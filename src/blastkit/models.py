from __future__ import annotations

import uuid
from datetime import timedelta
from pathlib import Path

from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .conf import settings


class Job(models.Model):
    """One BLAST search. Files live in ``JOB_DIR/<id>/``."""

    class Status(models.TextChoices):
        QUEUED = "queued", _("Queued")
        RUNNING = "running", _("Running")
        DONE = "done", _("Done")
        FAILED = "failed", _("Failed")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    status = models.CharField(
        _("status"), max_length=10, choices=Status.choices, default=Status.QUEUED
    )
    program = models.CharField(_("program"), max_length=20)
    task = models.CharField(_("task"), max_length=20, blank=True)
    # The first database searched; all of them, in order, are in database_keys.
    database_key = models.CharField(_("database"), max_length=64, db_index=True)
    database_keys = models.JSONField(_("databases"), default=list, blank=True)
    database_fingerprint = models.CharField(_("database fingerprint"), max_length=64, blank=True)
    # Fingerprint of each database of a search in several databases, by key
    database_fingerprints = models.JSONField(_("database fingerprints"), default=dict, blank=True)
    parameters = models.JSONField(_("parameters"), default=dict)
    query_type = models.CharField(_("query type"), max_length=12)
    queries = models.JSONField(_("queries"), default=list)
    renamed_queries = models.JSONField(_("renamed queries"), default=list, blank=True)
    query_count = models.PositiveIntegerField(_("number of queries"), default=0)
    query_length = models.PositiveIntegerField(_("total query length"), default=0)
    # Target sequences entered instead of a database (database_key is then empty)
    subject_count = models.PositiveIntegerField(_("number of target sequences"), default=0)
    subject_length = models.PositiveIntegerField(_("total target length"), default=0)
    blast_version = models.CharField(_("BLAST+ version"), max_length=32, blank=True)
    worker = models.CharField(_("worker"), max_length=255, blank=True)
    # A keyed hash of the submitter's address, for the rate limits; never the address itself.
    client = models.CharField(_("client"), max_length=16, blank=True, db_index=True)
    created_at = models.DateTimeField(_("created"), default=timezone.now, db_index=True)
    started_at = models.DateTimeField(_("started"), null=True, blank=True)
    finished_at = models.DateTimeField(_("finished"), null=True, blank=True)
    error_message = models.TextField(_("error message"), blank=True)
    error_detail = models.TextField(_("error detail"), blank=True)

    class Meta:
        verbose_name = _("BLAST job")
        verbose_name_plural = _("BLAST jobs")
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "created_at"], name="blastkit_job_status_idx")]

    def __str__(self) -> str:
        return f"{self.program} {self.database_key} {self.id}"

    # -- files -----------------------------------------------------------------

    @property
    def directory(self) -> Path:
        return settings.JOB_DIR / str(self.id)

    @property
    def query_path(self) -> Path:
        return self.directory / "query.fa"

    @property
    def keys(self) -> list[str]:
        """The keys of the databases searched (none for target sequences)."""
        if self.database_keys:
            return list(self.database_keys)
        return [self.database_key] if self.database_key else []

    @property
    def is_multi_database(self) -> bool:
        return len(self.keys) > 1

    def database_directory(self, number: int) -> Path:
        """Files of the *number*-th database (from 1) of a search in several databases."""
        return self.directory / f"db-{number}"

    @property
    def json_paths(self) -> list[Path]:
        """BLAST JSON results: one per database of a search in several databases."""
        if self.is_multi_database:
            return [
                self.database_directory(n) / self.json_path.name
                for n in range(1, len(self.keys) + 1)
            ]
        return [self.json_path]

    def fingerprint_of(self, key: str) -> str:
        if self.is_multi_database:
            return self.database_fingerprints.get(key, "")
        return self.database_fingerprint

    @property
    def subject_path(self) -> Path:
        return self.directory / "subject.fa"

    @property
    def is_subject_search(self) -> bool:
        """True when the targets were sequences entered by the user, not a database."""
        return self.subject_count > 0

    @property
    def archive_path(self) -> Path:
        return self.directory / "result.asn"

    @property
    def json_path(self) -> Path:
        return self.directory / "result.json"

    @property
    def stderr_path(self) -> Path:
        return self.directory / "stderr.txt"

    def output_path(self, extension: str) -> Path:
        return self.directory / f"result.{extension}"

    # -- state -----------------------------------------------------------------

    @property
    def is_finished(self) -> bool:
        return self.status in (self.Status.DONE, self.Status.FAILED)

    @property
    def elapsed(self) -> float | None:
        """Seconds spent running (so far, when still running)."""
        if not self.started_at:
            return None
        end = self.finished_at or timezone.now()
        return max(0.0, (end - self.started_at).total_seconds())

    @property
    def waited(self) -> float:
        """Seconds since submission."""
        return max(0.0, (timezone.now() - self.created_at).total_seconds())

    @property
    def expires_at(self):
        return self.created_at + timedelta(days=settings.RESULT_RETENTION_DAYS)

    @property
    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at

    @property
    def query_ids(self) -> list[tuple[str, str]]:
        return [(q[0], q[1]) for q in self.queries]
