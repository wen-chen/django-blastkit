"""HSPs as GFF3 and BED, for genome browsers (spec v0.3 section 9).

Coordinates are those of the hit (database) sequence. Only searches whose targets are
nucleotide sequences (blastn, tblastn, tblastx) are offered. The data come from the
job's prepared ``report.json``, through :func:`blastkit.downloads.select`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import Any

from .databases import NUCLEOTIDE
from .downloads import Selected
from .models import Job
from .programs import PROGRAMS

FORMATS = {"gff3": "gff3", "bed": "bed"}  # format -> file extension
SOURCE = "blastkit"

# report.json HSP array positions (spec v0.2 4.2)
_BITS, _EVALUE, _IDENTITY, _ALIGN_LEN = 0, 1, 2, 5
_QUERY_FROM, _QUERY_TO, _HIT_FROM, _HIT_TO = 6, 7, 8, 9
_QUERY_FRAME, _HIT_FRAME = 10, 11

_LETTERS = "abcdefghijklmnopqrstuvwxyz"
# GFF3: characters allowed unescaped in column 1
_SEQID_SAFE = re.compile(r"[^a-zA-Z0-9.:^*$@!+_?|-]")
# GFF3: characters that must be escaped in attribute values (column 9)
_ATTRIBUTE_UNSAFE = re.compile(r"[;=&,%\t\n\r\x00-\x1f\x7f]")


def available(job: Job) -> bool:
    """True when the job's targets are nucleotide sequences."""
    program = PROGRAMS.get(job.program)
    return program is not None and program.db_type == NUCLEOTIDE


def hsp_label(index: int) -> str:
    """a, b, ... z, aa, ab, ... (0-based; as the page's labels.js)."""
    if index < 26:
        return _LETTERS[index]
    return _LETTERS[index // 26 - 1] + _LETTERS[index % 26]


def _percent_escape(match: re.Match) -> str:
    return "".join(f"%{byte:02X}" for byte in match.group().encode())


def escape_seqid(value: str) -> str:
    return _SEQID_SAFE.sub(_percent_escape, value)


def escape_attribute(value: str) -> str:
    return _ATTRIBUTE_UNSAFE.sub(_percent_escape, value)


def _reverse(frame: Any, start: int, end: int) -> bool:
    if frame is not None:
        return frame < 0
    return start > end


def hit_strand(hsp: list[Any]) -> str:
    return "-" if _reverse(hsp[_HIT_FRAME], hsp[_HIT_FROM], hsp[_HIT_TO]) else "+"


def query_reversed(hsp: list[Any]) -> bool:
    return _reverse(hsp[_QUERY_FRAME], hsp[_QUERY_FROM], hsp[_QUERY_TO])


def _span(start: int, end: int) -> tuple[int, int]:
    return min(start, end), max(start, end)


def _evalue(value: float) -> str:
    return f"{value:.3g}"


def _identity(hsp: list[Any]) -> str:
    length = hsp[_ALIGN_LEN]
    return f"{100 * hsp[_IDENTITY] / length:.1f}" if length else "0.0"


def _bits(value: float) -> str:
    return f"{value:g}"


def _attributes(pairs: Iterable[tuple[str, str]]) -> str:
    return ";".join(f"{key}={value}" for key, value in pairs)


def gff3(job: Job, selected: Iterable[Selected]) -> Iterator[str]:
    """``##gff-version 3``: a ``match`` line per hit, a ``match_part`` line per HSP."""
    several = job.is_multi_database
    yield "##gff-version 3\n"
    for item in selected:
        hit = item.hit
        hsps = hit["hsps"]
        if not hsps:
            continue
        seqid = escape_seqid(hit["id"])
        name = escape_attribute(item.query_id)
        target_id = name.replace(" ", "%20")
        db = [("db", escape_attribute(hit.get("db") or ""))] if several else []
        match_id = f"q{item.query + 1}.hit{hit['num']}"
        spans = [_span(h[_HIT_FROM], h[_HIT_TO]) for h in hsps]
        strands = {hit_strand(h) for h in hsps}
        columns = [
            seqid,
            SOURCE,
            "match",
            str(min(start for start, _end in spans)),
            str(max(end for _start, end in spans)),
            _bits(max(h[_BITS] for h in hsps)),
            strands.pop() if len(strands) == 1 else ".",
            ".",
            _attributes([("ID", match_id), ("Name", name), *db]),
        ]
        yield "\t".join(columns) + "\n"
        for index, hsp in enumerate(hsps):
            start, end = _span(hsp[_HIT_FROM], hsp[_HIT_TO])
            q_start, q_end = _span(hsp[_QUERY_FROM], hsp[_QUERY_TO])
            target = f"{target_id} {q_start} {q_end}"
            if query_reversed(hsp):
                target += " -"
            attributes = [
                ("ID", f"{match_id}.{hsp_label(index)}"),
                ("Parent", match_id),
                ("Name", name),
                ("Target", target),
                ("evalue", _evalue(hsp[_EVALUE])),
                ("identity", _identity(hsp)),
                *db,
            ]
            columns = [
                seqid,
                SOURCE,
                "match_part",
                str(start),
                str(end),
                _bits(hsp[_BITS]),
                hit_strand(hsp),
                ".",
                _attributes(attributes),
            ]
            yield "\t".join(columns) + "\n"


def _bed_text(value: str) -> str:
    return " ".join(value.split())


def bed(job: Job, selected: Iterable[Selected]) -> Iterator[str]:
    """BED6 and e-value, identity (and database): one line per HSP, 0-based starts."""
    several = job.is_multi_database
    names = ["#chrom", "chromStart", "chromEnd", "name", "score", "strand", "evalue", "identity"]
    yield "\t".join([*names, *(["db"] if several else [])]) + "\n"
    for item in selected:
        hit = item.hit
        query = _bed_text(item.query_id)
        for index, hsp in enumerate(hit["hsps"]):
            start, end = _span(hsp[_HIT_FROM], hsp[_HIT_TO])
            columns = [
                _bed_text(hit["id"]),
                str(start - 1),
                str(end),
                f"{query}|{hit['num']}{hsp_label(index)}",
                str(min(1000, round(hsp[_BITS]))),
                hit_strand(hsp),
                _evalue(hsp[_EVALUE]),
                _identity(hsp),
            ]
            if several:
                columns.append(hit.get("db") or "")
            yield "\t".join(columns) + "\n"


WRITERS = {"gff3": gff3, "bed": bed}
