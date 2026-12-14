"""Scanning FASTA files before building BLAST databases (``blastkit_checkdb``, ``makedb``)."""

from __future__ import annotations

import gzip
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

from .databases import NUCLEOTIDE
from .sequences import NUCLEOTIDE_LETTERS, PROTEIN_LETTERS, detect_type

FASTA_SUFFIXES = (".fa", ".fasta", ".fna", ".faa", ".fas", ".ffn", ".fsa", ".seq")

MAX_LOCAL_ID = 50  # makeblastdb -parse_seqids rejects longer IDs


@dataclass
class FastaReport:
    sequences: int = 0
    letters: int = 0
    types: Counter = field(default_factory=Counter)
    ids: Counter = field(default_factory=Counter)
    empty: list[str] = field(default_factory=list)
    invalid: dict[str, Counter] = field(default_factory=dict)
    long_ids: list[str] = field(default_factory=list)
    pipe_ids: list[str] = field(default_factory=list)
    sequence_like_ids: list[str] = field(default_factory=list)
    text_before_header: bool = False

    @property
    def duplicates(self) -> dict[str, int]:
        return {i: n for i, n in self.ids.items() if n > 1}

    @property
    def main_type(self) -> str:
        return self.types.most_common(1)[0][0] if self.types else NUCLEOTIDE


def scan_fasta(path: Path) -> FastaReport:
    report = FastaReport()
    current_id: str | None = None
    chunks: list[str] = []

    def finish():
        if current_id is None:
            return
        sequence = "".join(chunks).upper()
        report.sequences += 1
        report.letters += len(sequence)
        if not sequence:
            report.empty.append(current_id)
            return
        seq_type = detect_type(sequence)
        report.types[seq_type] += 1
        allowed = NUCLEOTIDE_LETTERS if seq_type == NUCLEOTIDE else PROTEIN_LETTERS
        bad = Counter(c for c in sequence if c not in allowed and c != "-")
        if bad:
            report.invalid[current_id] = bad

    with open_text(path) as handle:
        for line in handle:
            line = line.strip()
            if line.startswith(">"):
                finish()
                words = line[1:].split()
                current_id = words[0] if words else ""
                chunks = []
                report.ids[current_id] += 1
                if len(current_id) > MAX_LOCAL_ID:
                    report.long_ids.append(current_id)
                if "|" in current_id:
                    report.pipe_ids.append(current_id)
                if len(current_id) >= 10 and set(current_id.upper()) <= set("ACGTN"):
                    report.sequence_like_ids.append(current_id)
            elif current_id is None:
                if line:
                    report.text_before_header = True
            else:
                chunks.append("".join(line.split()))
    finish()
    return report


def open_text(path: Path) -> IO[str]:
    """Open a FASTA file for reading, gzip-compressed (``.gz``) or not."""
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return path.open(encoding="utf-8", errors="replace")


def is_fasta_name(path: Path) -> bool:
    """True for names like ``x.fa``, ``x.fasta.gz``."""
    name = path.name.lower()
    if name.endswith(".gz"):
        name = name[:-3]
    return name.endswith(FASTA_SUFFIXES)


def parse_seqids_problems(report: FastaReport) -> list[str]:
    """Why ``makeblastdb -parse_seqids`` cannot be used for this file (empty: it can)."""
    reasons = []
    if report.duplicates:
        reasons.append(f"{len(report.duplicates)} duplicate IDs")
    if report.long_ids:
        reasons.append(f"{len(report.long_ids)} IDs longer than {MAX_LOCAL_ID} characters")
    if report.sequence_like_ids:
        reasons.append(f"{len(report.sequence_like_ids)} IDs that look like sequence")
    return reasons
