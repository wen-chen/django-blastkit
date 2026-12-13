"""Expected alignment layouts for the JavaScript tests (tests/js/alignment.test.mjs).

The browser lays alignments out itself; these fixtures, made by the server's code
(blastkit.results.Hsp), make sure both agree. Regenerate after changing either side:

    uv run python -m tests.js_fixtures
"""

from __future__ import annotations

import json
from pathlib import Path

from blastkit.results import parse_report

JSON_DIR = Path(__file__).parent / "data" / "json"
FIXTURE = Path(__file__).parent / "js" / "fixtures" / "alignments.json"
WIDTHS = (60, 30, 150)


def build() -> list[dict]:
    cases = []
    for path in sorted(JSON_DIR.glob("*.json")):
        report = parse_report(path)
        for query in report.queries:
            for hit in query.hits[:2]:
                for hsp in hit.hsps[:2]:
                    cases.append(
                        {
                            "name": f"{path.stem} {query.id} {hit.id} {hsp.num}",
                            "program": report.program,
                            "hsp": [
                                hsp.bit_score,
                                hsp.evalue,
                                hsp.identity,
                                hsp.positive,
                                hsp.gaps,
                                hsp.align_len,
                                hsp.query_from,
                                hsp.query_to,
                                hsp.hit_from,
                                hsp.hit_to,
                                hsp.query_frame,
                                hsp.hit_frame,
                                hsp.score,
                            ],
                            "strings": [hsp.qseq, hsp.midline, hsp.hseq],
                            "strand": hsp.strand,
                            "frame": hsp.frame,
                            "text": {str(w): hsp.alignment_text(w) for w in WIDTHS},
                        }
                    )
    return cases


def render() -> str:
    return json.dumps(build(), indent=1) + "\n"


if __name__ == "__main__":  # pragma: no cover
    FIXTURE.parent.mkdir(exist_ok=True)
    FIXTURE.write_text(render())
    print(f"wrote {FIXTURE}")
