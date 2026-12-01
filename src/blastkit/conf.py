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
}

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
        if name == "LOAD_BOOTSTRAP" and value is None:
            return self.BASE_TEMPLATE == DEFAULTS["BASE_TEMPLATE"]
        return value

    def unknown_keys(self) -> list[str]:
        return sorted(set(self.user_settings) - set(DEFAULTS))


settings = BlastkitSettings()
