"""Combining the results of one search in several databases (spec v0.3 section 7).

BLAST runs once per database; each run keeps its own files. The report and the tabular
downloads are merged: for every query, hits are ranked by e-value, then bit score, and
the best ``max_target_seqs`` are kept. E-values stay as each database computed them.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from .results import Report

DATABASE_COLUMN = "database"


def _hit_order(hit) -> tuple[float, float]:
    return hit.evalue, -hit.bit_score


def merge_reports(reports: list[Report], limit: int) -> Report:
    """One report from the reports of the same queries in different databases.

    The hits keep their ``db_key``; they are numbered again from 1.
    """
    merged = reports[0]
    for index, query in enumerate(merged.queries):
        hits = [hit for report in reports for hit in report.queries[index].hits]
        hits.sort(key=_hit_order)  # stable: ties keep the order of the databases
        query.hits = hits[:limit]
        for number, hit in enumerate(query.hits, start=1):
            hit.num = number
        if query.hits:
            query.message = ""
    return merged


def _number(value: str, default: float) -> float:
    try:
        return float(value)
    except ValueError:
        return default


def merge_tables(
    tables: Iterable[tuple[str, Path]],
    output: Path,
    *,
    columns: tuple[str, ...],
    header: bool,
    limit: int,
    query_ids: list[str],
) -> None:
    """Merge tabular BLAST output (``-outfmt 6``) of several databases into *output*.

    *tables* are ``(database key, path)``; *columns* name the fields of each row. A
    ``database`` column is added at the end. For every query, the rows of its best
    *limit* subjects are kept, best subject first; queries follow *query_ids*.
    """
    q_col, s_col = columns.index("qseqid"), columns.index("sseqid")
    e_col, b_col = columns.index("evalue"), columns.index("bitscore")
    first_line = None
    # query -> (database, subject) -> rows, in the order they were read
    by_query: dict[str, dict[tuple[str, str], list[list[str]]]] = {}
    for key, path in tables:
        with path.open(encoding="utf-8", errors="replace") as handle:
            if header:
                line = handle.readline().rstrip("\n")
                first_line = first_line or line
            for line in handle:
                fields = line.rstrip("\n").split("\t")
                if len(fields) < len(columns):
                    continue
                subjects = by_query.setdefault(fields[q_col], {})
                subjects.setdefault((key, fields[s_col]), []).append(fields)
    position = {query_id: n for n, query_id in enumerate(query_ids)}
    queries = sorted(by_query, key=lambda q: position.get(q, len(position)))

    def best(rows: list[list[str]]) -> tuple[float, float]:
        evalue = min(_number(r[e_col], float("inf")) for r in rows)
        bits = max(_number(r[b_col], 0.0) for r in rows)
        return evalue, -bits

    with output.open("w", encoding="utf-8") as out:
        if header:
            out.write(f"{first_line or chr(9).join(columns)}\t{DATABASE_COLUMN}\n")
        for query in queries:
            subjects = by_query[query]
            ranked = sorted(subjects, key=lambda s: best(subjects[s]))[:limit]
            for subject in ranked:
                for fields in subjects[subject]:
                    out.write("\t".join(fields) + f"\t{subject[0]}\n")
