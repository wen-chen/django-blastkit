"""Access to the ``BLASTKIT`` settings dictionary, with defaults filled in.

Values are read from ``django.conf.settings`` on every access, so tests can use
``override_settings(BLASTKIT=...)``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from django.conf import settings as django_settings

DEFAULTS: dict[str, Any] = {
    "BLAST_BIN_DIR": "",
    "DATABASES": [],
    "JOB_BACKEND": "worker",
    "JOB_DIR": None,  # BASE_DIR / "blastkit_jobs"
    "TIMEOUT": 600,
    "THREADS": 1,
    "MAX_QUERIES": 10,
    "MIN_QUERY_LENGTH": 10,
    "MAX_QUERY_LENGTH": 100_000,
    "MAX_TOTAL_LENGTH": 1_000_000,
    # Sequences entered as the target instead of a database (spec v0.3 section 6)
    "MAX_SUBJECTS": 100,
    "MAX_SUBJECT_LENGTH": 1_000_000,  # all target sequences together
    "MAX_DATABASES_PER_SEARCH": 5,  # spec v0.3 section 7
    "MAX_TARGET_SEQS_CHOICES": [10, 50, 100, 250, 500],
    "DEFAULT_MAX_TARGET_SEQS": 50,
    "EVALUE_CHOICES": [10, 1, 1e-3, 1e-5, 1e-10, 1e-20, 1e-50, 1e-100],
    "DEFAULT_EVALUE": 1e-3,
    "DEFAULT_PRESET": "normal",
    "DEFAULT_WORD_SIZE": {},  # task name (program name without -task) -> word size
    "RESULT_RETENTION_DAYS": 30,
    "BASE_TEMPLATE": "blastkit/base.html",
    "CONTENT_BLOCK": "content",
    "LOAD_BOOTSTRAP": None,
    "WORKER_POLL_INTERVAL": 2,
    # Result page (spec v0.2)
    "RESULT_TABLE_ROWS": 50,  # hit table rows rendered by the server, per query
    "RESULT_ALIGNMENTS": 10,  # hits whose alignments the server renders, per query
    "OVERVIEW_HITS": 100,  # hits drawn in a graphic summary before "Show all"
    "CHORD_TOP_HITS": 5,
    "MAX_RESULT_BYTES": 100_000_000,  # larger BLAST JSON results are offered as downloads only
    # Hit sequences (spec v0.2 section 9)
    "SEQUENCE_SCAN_MAX_BASES": 50_000_000,
    "MAX_DOWNLOAD_SEQUENCES": 5000,
    "SEQUENCE_TIMEOUT": 30,
    "SEQUENCE_VIEW_MAX_LENGTH": 10_000,
    # Rate limits (spec v0.3 section 4); a missing key keeps its default, None turns it off.
    "RATE_LIMIT": {
        "SUBMISSIONS_PER_MINUTE": 10,
        "SUBMISSIONS_PER_DAY": 500,
        "QUEUED_PER_CLIENT": 3,
    },
    "CLIENT_IP_HEADER": None,  # e.g. "HTTP_X_FORWARDED_FOR", only behind a trusted proxy
    "API_ENABLED": True,  # JSON API (spec v0.3 section 5)
    # hit_annotator (spec v0.3 section 8)
    "MAX_EXTRA_COLUMNS": 5,
    "ANNOTATOR_TIMEOUT": 10,
    "HISTORY_SIZE": 20,  # searches kept in the browser's history (spec v0.3 10); 0: off
}

# Settings that must be positive whole numbers (check blastkit.E008).
POSITIVE_INT_SETTINGS = (
    "RESULT_TABLE_ROWS",
    "RESULT_ALIGNMENTS",
    "OVERVIEW_HITS",
    "CHORD_TOP_HITS",
    "MAX_RESULT_BYTES",
    "SEQUENCE_SCAN_MAX_BASES",
    "MAX_DOWNLOAD_SEQUENCES",
    "SEQUENCE_TIMEOUT",
    "SEQUENCE_VIEW_MAX_LENGTH",
    "MAX_SUBJECTS",
    "MAX_SUBJECT_LENGTH",
    "MAX_DATABASES_PER_SEARCH",
    "MAX_EXTRA_COLUMNS",
    "ANNOTATOR_TIMEOUT",
)

JOB_BACKENDS = ("worker", "inline")


class BlastkitSettings:
    """Attribute-style access to ``settings.BLASTKIT`` with defaults."""

    @property
    def user_settings(self) -> dict[str, Any]:
        return getattr(django_settings, "BLASTKIT", None) or {}

    def __getattr__(self, name: str) -> Any:
        if name not in DEFAULTS:
            raise AttributeError(f"Unknown blastkit setting: {name}")
        value = self.user_settings.get(name, DEFAULTS[name])
        if name == "JOB_DIR":
            if value is None:
                base = getattr(django_settings, "BASE_DIR", None) or Path.cwd()
                value = Path(base) / "blastkit_jobs"
            return Path(value)
        if name == "RATE_LIMIT":
            defaults = DEFAULTS["RATE_LIMIT"]
            if value is None:  # all limits off
                return dict.fromkeys(defaults)
            return {**defaults, **value} if isinstance(value, dict) else value
        if name == "LOAD_BOOTSTRAP" and value is None:
            return self.BASE_TEMPLATE == DEFAULTS["BASE_TEMPLATE"]
        return value

    def unknown_keys(self) -> list[str]:
        return sorted(set(self.user_settings) - set(DEFAULTS))


settings = BlastkitSettings()
