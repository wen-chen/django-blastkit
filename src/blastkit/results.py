"""Parsing BLAST+ JSON output (``-outfmt 15``) into plain Python objects.

Only the standard library is used (design decision D1). The parsed objects are what
templates and ``hit_url`` callables see, so their attribute names are public API.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

LOCAL_ID_PREFIX = "gnl|BL_ORD_ID|"
TRANSLATED_QUERY = ("blastx", "tblastx")
TRANSLATED_HIT = ("tblastn", "tblastx")


@dataclass
class AlignmentBlock:
    """One wrapped block of an alignment: three lines with start and end coordinates."""

    query: str
    midline: str
    hit: str
    query_start: int
    query_end: int
    hit_start: int
    hit_end: int


@dataclass
class Hsp:
    num: int
    bit_score: float
    score: float
    evalue: float
    identity: int
    align_len: int
    gaps: int
    query_from: int
    query_to: int
    hit_from: int
    hit_to: int
    qseq: str
    hseq: str
    midline: str
    positive: int | None = None
    query_strand: str | None = None
    hit_strand: str | None = None
    query_frame: int | None = None
    hit_frame: int | None = None
    program: str = ""
    links: list[dict[str, str]] = field(default_factory=list)  # from a hit_annotator

    @classmethod
    def from_json(cls, data: dict[str, Any], program: str = "") -> Hsp:
        return cls(
            num=int(data.get("num", 0)),
            bit_score=float(data.get("bit_score", 0)),
            score=float(data.get("score", 0)),
            evalue=float(data.get("evalue", 0)),
            identity=int(data.get("identity", 0)),
            align_len=int(data.get("align_len", 0)),
            gaps=int(data.get("gaps", 0)),
            query_from=int(data.get("query_from", 0)),
            query_to=int(data.get("query_to", 0)),
            hit_from=int(data.get("hit_from", 0)),
            hit_to=int(data.get("hit_to", 0)),
            qseq=data.get("qseq", ""),
            hseq=data.get("hseq", ""),
            midline=data.get("midline", ""),
            positive=data.get("positive"),
            query_strand=data.get("query_strand"),
            hit_strand=data.get("hit_strand"),
            query_frame=data.get("query_frame"),
            hit_frame=data.get("hit_frame"),
            program=program,
        )

    @property
    def identity_percent(self) -> float:
        return 100.0 * self.identity / self.align_len if self.align_len else 0.0

    @property
    def positive_percent(self) -> float | None:
        if self.positive is None or not self.align_len:
            return None
        return 100.0 * self.positive / self.align_len

    @property
    def gaps_percent(self) -> float:
        return 100.0 * self.gaps / self.align_len if self.align_len else 0.0

    @property
    def query_range(self) -> tuple[int, int]:
        return min(self.query_from, self.query_to), max(self.query_from, self.query_to)

    @property
    def hit_range(self) -> tuple[int, int]:
        return min(self.hit_from, self.hit_to), max(self.hit_from, self.hit_to)

    @property
    def strand(self) -> str:
        """``Plus/Minus`` style label (blastn only)."""
        if self.query_strand and self.hit_strand:
            return f"{self.query_strand}/{self.hit_strand}"
        return ""

    @property
    def frame(self) -> str:
        """Frame label for translated searches, e.g. ``+1``, ``-2/+3``."""
        parts = [f"{f:+d}" for f in (self.query_frame, self.hit_frame) if f is not None]
        return "/".join(parts)

    def _direction(self, strand: str | None, frame: int | None, start: int, end: int) -> int:
        if frame is not None:
            return -1 if frame < 0 else 1
        if strand == "Minus":
            return -1
        return -1 if start > end else 1

    def blocks(self, width: int = 60) -> list[AlignmentBlock]:
        """Split the alignment into blocks of *width* columns with coordinates."""
        q_step = 3 if self.program in TRANSLATED_QUERY else 1
        h_step = 3 if self.program in TRANSLATED_HIT else 1
        q_dir = self._direction(self.query_strand, self.query_frame, self.query_from, self.query_to)
        h_dir = self._direction(self.hit_strand, self.hit_frame, self.hit_from, self.hit_to)
        q_pos = (
            min(self.query_from, self.query_to)
            if q_dir > 0
            else max(self.query_from, self.query_to)
        )
        h_pos = min(self.hit_from, self.hit_to) if h_dir > 0 else max(self.hit_from, self.hit_to)

        blocks: list[AlignmentBlock] = []
        for i in range(0, len(self.qseq), width):
            q_chunk = self.qseq[i : i + width]
            h_chunk = self.hseq[i : i + width]
            q_count = sum(1 for c in q_chunk if c != "-") * q_step
            h_count = sum(1 for c in h_chunk if c != "-") * h_step
            q_end = q_pos + q_dir * (q_count - 1) if q_count else q_pos
            h_end = h_pos + h_dir * (h_count - 1) if h_count else h_pos
            blocks.append(
                AlignmentBlock(
                    query=q_chunk,
                    midline=self.midline[i : i + width],
                    hit=h_chunk,
                    query_start=q_pos,
                    query_end=q_end,
                    hit_start=h_pos,
                    hit_end=h_end,
                )
            )
            q_pos = q_end + q_dir if q_count else q_pos
            h_pos = h_end + h_dir if h_count else h_pos
        return blocks

    def alignment_text(self, width: int = 60) -> str:
        """The alignment as plain text: Query / midline / Sbjct lines with coordinates."""
        blocks = self.blocks(width)
        numbers = [str(n) for b in blocks for n in (b.query_start, b.hit_start)]
        pad = max((len(n) for n in numbers), default=1)
        lines: list[str] = []
        for block in blocks:
            lines.append(f"Query  {block.query_start:<{pad}}  {block.query}  {block.query_end}")
            lines.append(f"       {'':<{pad}}  {block.midline}")
            lines.append(f"Sbjct  {block.hit_start:<{pad}}  {block.hit}  {block.hit_end}")
            lines.append("")
        return "\n".join(lines).rstrip("\n")


@dataclass
class Hit:
    num: int
    id: str
    raw_id: str
    accession: str
    title: str
    length: int
    hsps: list[Hsp]
    db_key: str = ""
    url: str | None = None
    db_title: str = ""  # set for searches in several databases
    extra_cells: list[dict[str, Any]] = field(default_factory=list)  # from a hit_annotator
    full_sequence: bool = True  # whether its database can give the full sequence

    @classmethod
    def from_json(cls, data: dict[str, Any], program: str = "", db_key: str = "") -> Hit:
        descriptions = data.get("description") or [{}]
        first = descriptions[0]
        raw_id = first.get("id", "")
        title = first.get("title", "")
        return cls(
            num=int(data.get("num", 0)),
            id=resolve_hit_id(raw_id, title),
            raw_id=raw_id,
            accession=first.get("accession", ""),
            title=title,
            length=int(data.get("len", 0)),
            hsps=[Hsp.from_json(h, program) for h in data.get("hsps", [])],
            db_key=db_key,
        )

    @property
    def is_local_id(self) -> bool:
        """True when the database was built without ``-parse_seqids``."""
        return self.raw_id.startswith(LOCAL_ID_PREFIX)

    @property
    def title_words(self) -> list[str]:
        return self.title.split()

    @property
    def description(self) -> str:
        """The title without the ID part."""
        words = self.title.split(None, 1)
        # Titles start with the ID when the database was built without -parse_seqids, and
        # for target sequences entered by the user (-subject).
        if self.is_local_id or (words and words[0] == self.raw_id):
            return words[1] if len(words) > 1 else ""
        return self.title

    @property
    def best_hsp(self) -> Hsp | None:
        return max(self.hsps, key=lambda h: h.bit_score) if self.hsps else None

    @property
    def bit_score(self) -> float:
        best = self.best_hsp
        return best.bit_score if best else 0.0

    @property
    def total_score(self) -> float:
        return sum(h.bit_score for h in self.hsps)

    @property
    def evalue(self) -> float:
        return min((h.evalue for h in self.hsps), default=0.0)

    @property
    def identity_percent(self) -> float:
        best = self.best_hsp
        return best.identity_percent if best else 0.0

    def query_cover(self, query_length: int) -> float:
        """Percentage of the query covered by the union of all HSPs."""
        if not query_length or not self.hsps:
            return 0.0
        intervals = sorted(h.query_range for h in self.hsps)
        covered = 0
        current_start, current_end = intervals[0]
        for start, end in intervals[1:]:
            if start > current_end + 1:
                covered += current_end - current_start + 1
                current_start, current_end = start, end
            else:
                current_end = max(current_end, end)
        covered += current_end - current_start + 1
        return min(100.0, 100.0 * covered / query_length)


@dataclass
class QueryResult:
    index: int  # 1-based position in the submitted query
    id: str
    description: str
    length: int
    hits: list[Hit]
    message: str = ""
    blast_id: str = ""  # Query_1, Query_2, ... as named by BLAST+

    @property
    def anchor(self) -> str:
        return f"query-{self.index}"

    def query_cover(self, hit: Hit) -> float:
        return hit.query_cover(self.length)


@dataclass
class Report:
    program: str
    version: str
    reference: str
    params: dict[str, Any]
    queries: list[QueryResult] = field(default_factory=list)

    @property
    def hit_count(self) -> int:
        return sum(len(q.hits) for q in self.queries)


def resolve_hit_id(raw_id: str, title: str) -> str:
    """The original sequence ID, as shown to users.

    Databases built with ``-parse_seqids`` report it as ``id``. Without it, ``id`` is an
    internal number such as ``gnl|BL_ORD_ID|157`` and the original ID is the first word
    of the title.
    """
    if raw_id.startswith(LOCAL_ID_PREFIX):
        words = title.split()
        return words[0] if words else raw_id
    # NCBI-style IDs whose last field is empty, such as "ref|XM_087251236.1|": the
    # accession in the middle. IDs that end in a name ("sp|P04637|P53_HUMAN") are kept.
    parts = raw_id.split("|")
    if len(parts) == 3 and parts[0] and parts[1] and not parts[2]:
        return parts[1]
    return raw_id


def _best_scores(hit: dict[str, Any]) -> tuple[float, float]:
    hsps = hit.get("hsps") or [{}]
    evalue = min(float(h.get("evalue", math.inf)) for h in hsps)
    bit_score = max(float(h.get("bit_score", 0)) for h in hsps)
    return evalue, -bit_score


def _merge_bl2seq(results: dict[str, Any]) -> dict[str, Any]:
    """One query's results with target sequences (``-subject``), shaped like ``search``.

    BLAST+ reports them as ``bl2seq``: a list that may hold one entry per target. Their
    hits are merged in order and numbered again.
    """
    entries = results.get("bl2seq") or [{}]
    merged = {k: v for k, v in entries[0].items() if k not in ("hits", "message")}
    hits = [dict(hit) for entry in entries for hit in entry.get("hits", [])]
    if len(entries) > 1:
        hits.sort(key=_best_scores)
    for number, hit in enumerate(hits, start=1):
        hit["num"] = number
    merged["hits"] = hits
    if not hits:
        merged["message"] = next((e["message"] for e in entries if e.get("message")), "")
    return merged


def parse_report(
    data: dict[str, Any] | str | Path,
    query_ids: list[tuple[str, str]] | None = None,
    db_key: str = "",
) -> Report:
    """Parse BLAST JSON (a dict, JSON text or a path).

    *query_ids* is the list of ``(id, description)`` of the submitted queries, in order.
    BLAST+ renames queries to ``Query_1``... so results are matched back by position.
    """
    if isinstance(data, Path):
        data = json.loads(data.read_text(encoding="utf-8"))
    elif isinstance(data, str):
        data = json.loads(data)
    outputs = data.get("BlastOutput2", [])
    if isinstance(outputs, dict):
        outputs = [outputs]

    report: Report | None = None
    for index, output in enumerate(outputs, start=1):
        raw = output.get("report", {})
        program = raw.get("program", "")
        if report is None:
            params = dict(raw.get("params", {}))
            report = Report(
                program=program,
                version=raw.get("version", ""),
                reference=raw.get("reference", ""),
                params=params,
            )
        results = raw.get("results", {})
        search = results["search"] if "search" in results else _merge_bl2seq(results)
        title = search.get("query_title", "")
        if query_ids and index <= len(query_ids):
            query_id, description = query_ids[index - 1]
        else:
            words = title.split(None, 1)
            query_id = words[0] if words else search.get("query_id", f"Query_{index}")
            description = words[1] if len(words) > 1 else ""
        report.queries.append(
            QueryResult(
                index=index,
                id=query_id,
                description=description,
                length=int(search.get("query_len", 0)),
                hits=[Hit.from_json(h, program, db_key) for h in search.get("hits", [])],
                message=search.get("message", ""),
                blast_id=search.get("query_id", ""),
            )
        )
    if report is None:
        report = Report(program="", version="", reference="", params={})
    return report
