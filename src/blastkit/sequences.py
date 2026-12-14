"""FASTA parsing, cleaning, sequence type detection and validation (spec section 4)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from django.utils.translation import gettext as _

from .databases import NUCLEOTIDE, PROTEIN

NUCLEOTIDE_LETTERS = frozenset("ACGTURYSWKMBDHVN")
PROTEIN_LETTERS = frozenset("ACDEFGHIKLMNPQRSTVWY" + "BZXJUO*")
_NUCLEOTIDE_CORE = frozenset("ACGTUN")
NUCLEOTIDE_THRESHOLD = 0.9

_WHITESPACE_RE = re.compile(r"\s+")
_RAW_JUNK_RE = re.compile(r"[\s\d]+")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
MAX_HEADER_LENGTH = 1000


class SequenceError(ValueError):
    """The submitted sequence text is invalid; the message is shown to the user."""


@dataclass
class Query:
    id: str
    description: str
    sequence: str

    @property
    def length(self) -> int:
        return len(self.sequence)

    @property
    def defline(self) -> str:
        return f"{self.id} {self.description}".strip()


@dataclass
class ParsedQueries:
    queries: list[Query]
    type: str  # NUCLEOTIDE or PROTEIN
    renamed: list[tuple[str, str]] = field(default_factory=list)  # (original id, new id)

    @property
    def total_length(self) -> int:
        return sum(q.length for q in self.queries)

    def to_fasta(self, width: int = 60) -> str:
        lines: list[str] = []
        for query in self.queries:
            lines.append(f">{query.defline}")
            seq = query.sequence
            lines.extend(seq[i : i + width] for i in range(0, len(seq), width))
        return "\n".join(lines) + "\n"


def detect_type(sequence: str) -> str:
    """``nucleotide`` when ACGTUN make up more than 90% of the letters, otherwise ``protein``."""
    letters = sequence.upper().replace("*", "")
    if not letters:
        return NUCLEOTIDE
    core = sum(1 for c in letters if c in _NUCLEOTIDE_CORE)
    return NUCLEOTIDE if core / len(letters) > NUCLEOTIDE_THRESHOLD else PROTEIN


def _split_records(text: str) -> list[tuple[str | None, str]]:
    """Split into ``(header, sequence)`` records. ``header`` is None for raw input."""
    lines = [line.strip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    if not any(line.startswith(">") for line in lines):
        raw = _RAW_JUNK_RE.sub("", "".join(lines))
        return [(None, raw)] if raw else []

    records: list[tuple[str | None, str]] = []
    header: str | None = None
    chunks: list[str] = []
    for number, line in enumerate(lines, start=1):
        if line.startswith(">"):
            if header is not None:
                records.append((header, "".join(chunks)))
            header, chunks = line[1:].strip(), []
        elif header is None:
            if line:
                raise SequenceError(
                    _("Line %(line)d: text before the first FASTA header ('>').") % {"line": number}
                )
        else:
            chunks.append(_WHITESPACE_RE.sub("", line))
    records.append((header, "".join(chunks)))  # a '>' line exists, so header is set
    return records


def _parse_header(header: str | None, index: int, prefix: str = "Query") -> tuple[str, str]:
    default_id = f"{prefix}_{index}"
    if header is None:
        return default_id, ""
    header = _CONTROL_RE.sub("", header)[:MAX_HEADER_LENGTH]
    parts = header.split(None, 1)
    if not parts:
        return default_id, ""
    return parts[0], parts[1] if len(parts) > 1 else ""


def _describe(query_id: str, index: int, count: int, subject: bool = False) -> str:
    if subject:
        if count == 1:
            return _("The target sequence")
        return _("Target sequence %(index)d (%(id)s)") % {"index": index, "id": query_id}
    if count == 1:
        return _("The sequence")
    return _("Sequence %(index)d (%(id)s)") % {"index": index, "id": query_id}


def parse_sequences(
    text: str,
    *,
    max_queries: int | None = None,
    min_length: int | None = None,
    max_length: int | None = None,
    max_total: int | None = None,
    subject: bool = False,
) -> ParsedQueries:
    """Parse and validate query text. Raises :class:`SequenceError` with a user-facing message.

    Limits default to the ``BLASTKIT`` settings. With *subject*, the text holds target
    sequences (spec v0.3 section 6): other limits and messages, and IDs ``Subject_N``.
    """
    from .conf import settings

    if subject:
        max_queries = settings.MAX_SUBJECTS if max_queries is None else max_queries
        min_length = 1 if min_length is None else min_length
        max_total = settings.MAX_SUBJECT_LENGTH if max_total is None else max_total
        max_length = max_total if max_length is None else max_length
    max_queries = settings.MAX_QUERIES if max_queries is None else max_queries
    min_length = settings.MIN_QUERY_LENGTH if min_length is None else min_length
    max_length = settings.MAX_QUERY_LENGTH if max_length is None else max_length
    max_total = settings.MAX_TOTAL_LENGTH if max_total is None else max_total

    # Cheap guard against huge submissions before doing any per-character work.
    if len(text) > 2 * max_total + 100_000:
        raise SequenceError(
            _("The input is too large. The total sequence length limit is %(limit)d.")
            % {"limit": max_total}
        )

    records = _split_records(text or "")
    if not records:
        if subject:
            raise SequenceError(_("Please enter the target sequences."))
        raise SequenceError(_("Please enter a query sequence."))
    if len(records) > max_queries:
        raise SequenceError(
            _("Too many sequences (%(count)d). The maximum is %(limit)d.")
            % {"count": len(records), "limit": max_queries}
        )

    queries: list[Query] = []
    types: list[str] = []
    count = len(records)
    for index, (header, raw) in enumerate(records, start=1):
        query_id, description = _parse_header(header, index, "Subject" if subject else "Query")
        label = _describe(query_id, index, count, subject)
        sequence = raw.replace("-", "").upper()
        if not sequence:
            raise SequenceError(_("%(label)s is empty.") % {"label": label})
        seq_type = detect_type(sequence)
        if seq_type == PROTEIN:
            sequence = sequence.rstrip("*")
        allowed = NUCLEOTIDE_LETTERS if seq_type == NUCLEOTIDE else PROTEIN_LETTERS
        for position, char in enumerate(sequence, start=1):
            if char not in allowed:
                kind = _("nucleotide") if seq_type == NUCLEOTIDE else _("protein")
                raise SequenceError(
                    _(
                        "%(label)s contains an invalid character '%(char)s' at position "
                        "%(position)d (not allowed in a %(kind)s sequence)."
                    )
                    % {"label": label, "char": char, "position": position, "kind": kind}
                )
        if len(sequence) < min_length:
            raise SequenceError(
                _("%(label)s is too short (%(length)d). The minimum length is %(limit)d.")
                % {"label": label, "length": len(sequence), "limit": min_length}
            )
        if len(sequence) > max_length:
            raise SequenceError(
                _("%(label)s is too long (%(length)d). The maximum length is %(limit)d.")
                % {"label": label, "length": len(sequence), "limit": max_length}
            )
        queries.append(Query(id=query_id, description=description, sequence=sequence))
        types.append(seq_type)

    if len(set(types)) > 1:
        raise SequenceError(
            _(
                "All sequences must be of the same type. Found both nucleotide and protein "
                "sequences; please submit them separately."
            )
        )
    total = sum(q.length for q in queries)
    if total > max_total:
        raise SequenceError(
            _("The total sequence length (%(length)d) exceeds the limit of %(limit)d.")
            % {"length": total, "limit": max_total}
        )

    renamed = _deduplicate_ids(queries)
    return ParsedQueries(queries=queries, type=types[0], renamed=renamed)


def _deduplicate_ids(queries: list[Query]) -> list[tuple[str, str]]:
    used = {q.id for q in queries}
    seen: set[str] = set()
    renamed: list[tuple[str, str]] = []
    for query in queries:
        if query.id not in seen:
            seen.add(query.id)
            continue
        suffix = 2
        while f"{query.id}_{suffix}" in used or f"{query.id}_{suffix}" in seen:
            suffix += 1
        new_id = f"{query.id}_{suffix}"
        renamed.append((query.id, new_id))
        query.id = new_id
        seen.add(new_id)
        used.add(new_id)
    return renamed
