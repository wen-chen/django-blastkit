"""Registry of the BLAST databases declared in ``BLASTKIT["DATABASES"]``.

Users only ever submit a database ``key``; the path is looked up here, so user
input never becomes a file path (design decision D4).
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .conf import settings

logger = logging.getLogger("blastkit")

NUCLEOTIDE = "nucleotide"
PROTEIN = "protein"
DATABASE_TYPES = (NUCLEOTIDE, PROTEIN)

KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")

_REQUIRED = ("key", "title", "path", "type")
_ALLOWED = (
    *_REQUIRED,
    *("description", "hit_url", "hit_annotator", "example", "default", "sequences"),
)
SEQUENCES_AUTO = "auto"


class DatabaseConfigError(ValueError):
    """A database entry in ``BLASTKIT["DATABASES"]`` is invalid."""


@dataclass(frozen=True)
class Database:
    key: str
    title: str
    path: Path
    type: str
    description: str = ""
    hit_url: Any = None
    example: Any = None
    default: bool = False
    sequences: str | bool = SEQUENCES_AUTO  # "auto", or False: no full sequence downloads
    hit_annotator: Any = None  # spec v0.3 section 8
    extra: dict = field(default_factory=dict, compare=False, repr=False)

    @classmethod
    def from_config(cls, config: Any) -> Database:
        if not isinstance(config, dict):
            raise DatabaseConfigError(f"Each database must be a dict, got {type(config).__name__}.")
        missing = [name for name in _REQUIRED if not config.get(name)]
        if missing:
            name = config.get("key", "?")
            raise DatabaseConfigError(
                f"Database {name!r} is missing required keys: {', '.join(missing)}."
            )
        unknown = sorted(set(config) - set(_ALLOWED))
        if unknown:
            raise DatabaseConfigError(
                f"Database {config['key']!r} has unknown keys: {', '.join(unknown)}."
            )
        key = config["key"]
        if not isinstance(key, str) or not KEY_RE.match(key):
            raise DatabaseConfigError(
                f"Database key {key!r} may only contain letters, digits, '-' and '_'."
            )
        if config["type"] not in DATABASE_TYPES:
            raise DatabaseConfigError(
                f"Database {key!r} has type {config['type']!r}; expected 'nucleotide' or 'protein'."
            )
        if any(char.isspace() for char in Path(config["path"]).name):
            raise DatabaseConfigError(
                f"Database {key!r}: BLAST+ cannot use database names with spaces "
                f"({Path(config['path']).name!r}); rename its files."
            )
        sequences = config.get("sequences", SEQUENCES_AUTO)
        if sequences is not False and sequences != SEQUENCES_AUTO:
            raise DatabaseConfigError(
                f"Database {key!r} has sequences={sequences!r}; expected 'auto' or False."
            )
        return cls(
            key=key,
            title=str(config["title"]),
            path=Path(config["path"]),
            type=config["type"],
            description=str(config.get("description") or ""),
            hit_url=config.get("hit_url"),
            example=config.get("example"),
            default=bool(config.get("default", False)),
            sequences=sequences,
            hit_annotator=config.get("hit_annotator"),
        )

    # -- files -----------------------------------------------------------------

    @property
    def _letter(self) -> str:
        return "n" if self.type == NUCLEOTIDE else "p"

    def index_candidates(self) -> list[Path]:
        """Files of which at least one must exist for the database to be usable."""
        letter = self._letter
        base = str(self.path)
        return [
            Path(f"{base}.{letter}al"),  # alias (multi-volume or multi-database)
            Path(f"{base}.{letter}in"),  # single volume
            Path(f"{base}.00.{letter}in"),  # first volume of a split database
        ]

    def exists(self) -> bool:
        return any(p.is_file() for p in self.index_candidates())

    def files(self) -> list[Path]:
        """All BLAST database files belonging to this database (sorted)."""
        parent = self.path.parent
        if not parent.is_dir():
            return []
        name = re.escape(self.path.name)
        pattern = re.compile(rf"^{name}(\.\d+)?\.{self._letter}[a-z]{{2}}$")
        return sorted(p for p in parent.iterdir() if p.is_file() and pattern.match(p.name))

    def fingerprint(self) -> str:
        """A short digest of the database files' names, sizes and modification times."""
        digest = hashlib.sha256()
        for path in self.files():
            stat = path.stat()
            digest.update(f"{path.name}\0{stat.st_size}\0{stat.st_mtime_ns}\n".encode())
        return digest.hexdigest()[:16]

    # -- example ---------------------------------------------------------------

    def example_text(self) -> str:
        """The example query, or ``""`` when none is configured or it cannot be read."""
        example = self.example
        if not example:
            return ""
        if isinstance(example, Path) or _looks_like_path(example):
            try:
                return Path(example).read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                logger.warning("Cannot read the example file for database %r.", self.key)
                return ""
        return str(example).strip()


def _looks_like_path(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    return (
        bool(text)
        and "\n" not in text
        and not text.startswith(">")
        and ("/" in text or "\\" in text or Path(text).is_file())
    )


def load_databases(raise_errors: bool = False) -> list[Database]:
    """Parse ``BLASTKIT["DATABASES"]``. Invalid entries are skipped unless *raise_errors*."""
    databases: list[Database] = []
    seen: set[str] = set()
    for config in settings.DATABASES or []:
        try:
            db = Database.from_config(config)
        except DatabaseConfigError:
            if raise_errors:
                raise
            continue
        if db.key in seen:
            if raise_errors:
                raise DatabaseConfigError(f"Duplicate database key {db.key!r}.")
            continue
        seen.add(db.key)
        databases.append(db)
    return databases


def get_database(key: str) -> Database | None:
    for db in load_databases():
        if db.key == key:
            return db
    return None


def databases_of_type(db_type: str) -> list[Database]:
    return [db for db in load_databases() if db.type == db_type]
