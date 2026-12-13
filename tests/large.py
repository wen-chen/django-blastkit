"""A synthetic data set that produces a large BLAST result (spec v0.2 section 5).

It mimics the reference case measured on ZFLNC (10 queries, up to 500 hits per query,
about 1,800 hits and 3,900 HSPs in total): every database sequence is random background
with one to three mutated segments copied from one query, so hits have a few local HSPs.

    python -m tests.large OUTDIR      # writes OUTDIR/large_db.fa and OUTDIR/large_query.fa
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

# Database sequences sharing segments with each query: 1,837 hits in total.
FAMILY_SIZES = (500, 400, 300, 200, 150, 100, 80, 60, 30, 17)
QUERY_LENGTH = 1300
SEED = 20261213


def _random_seq(rng: random.Random, length: int) -> str:
    return "".join(rng.choice("ACGT") for _ in range(length))


def _mutate(rng: random.Random, seq: str, rate: float) -> str:
    out = []
    for base in seq:
        roll = rng.random()
        if roll < rate * 0.9:
            out.append(rng.choice([b for b in "ACGT" if b != base]))
        elif roll < rate:
            if rng.random() < 0.5:
                out.append(base + rng.choice("ACGT"))  # insertion
            # else: deletion
        else:
            out.append(base)
    return "".join(out)


def generate(seed: int = SEED) -> tuple[str, str]:
    """(database FASTA, query FASTA)."""
    rng = random.Random(seed)
    queries = [_random_seq(rng, QUERY_LENGTH) for _ in FAMILY_SIZES]
    db_lines: list[str] = []
    number = 0
    for family, (query, size) in enumerate(zip(queries, FAMILY_SIZES, strict=True), start=1):
        for _member in range(size):
            number += 1
            parts = [_random_seq(rng, rng.randint(50, 400))]
            for _segment in range(rng.choice((1, 1, 2, 2, 3))):
                length = rng.randint(80, 220)
                start = rng.randint(0, QUERY_LENGTH - length)
                parts.append(_mutate(rng, query[start : start + length], rng.uniform(0.0, 0.2)))
                parts.append(_random_seq(rng, rng.randint(50, 400)))
            db_lines.append(f">syn{number:05d} family {family} member\n{''.join(parts)}")
    query_lines = [f">fam{i:02d} query of family {i}\n{q}" for i, q in enumerate(queries, 1)]
    return "\n".join(db_lines) + "\n", "\n".join(query_lines) + "\n"


def write(directory: Path, seed: int = SEED) -> tuple[Path, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    db_text, query_text = generate(seed)
    db_fasta, query_fasta = directory / "large_db.fa", directory / "large_query.fa"
    db_fasta.write_text(db_text)
    query_fasta.write_text(query_text)
    return db_fasta, query_fasta


if __name__ == "__main__":  # pragma: no cover
    print(*write(Path(sys.argv[1])))
