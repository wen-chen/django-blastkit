"""hit_annotator callables used by the tests."""

import time

from blastkit.annotate import Annotations

CALLS = []


def genes(hits, database):
    """Gene name, a number, a link column and a genome browser link for every HSP."""
    CALLS.append((database.key, [hit.ref for hit in hits]))
    columns = [
        {"key": "gene", "label": "Gene", "type": "text"},
        {"key": "expr", "label": "Expression", "type": "number"},
        {"key": "site", "label": "Site", "type": "link"},
    ]
    values = {
        hit.id: {
            "gene": f"<b>{hit.id}</b>",
            "expr": hit.length / 8,
            "site": {"text": f"{hit.id} page", "url": f"https://example.org/{hit.id}"},
        }
        for hit in hits
    }
    hsp_links = {
        hit.ref: [
            [
                {
                    "text": "Browser",
                    "url": f"https://genome.example.org/?loc={hit.id}:{h.hit_start}..{h.hit_end}"
                    f"&strand={h.strand}",
                }
            ]
            for h in hit.hsps
        ]
        for hit in hits
    }
    return Annotations(columns=columns, hits=values, hsp_links=hsp_links)


def as_dict(hits, database):
    """A plain dict, keyed by hit ID only; one unsafe link."""
    return {
        "columns": [{"key": "gene", "label": "Gene"}, {"key": "site", "type": "link"}],
        "hits": {hit.id: {"gene": hit.id.upper(), "site": {"url": "javascript:x"}} for hit in hits},
        "hsp_links": {hit.id: [[{"url": "/local/"}]] for hit in hits},
    }


def gene_links(hits, database):
    """The "gene" key as a link column (genes() declares it as text)."""
    return {
        "columns": [{"key": "gene", "label": "Gene", "type": "link"}],
        "hits": {hit.id: {"gene": {"text": hit.id.upper(), "url": "/g/"}} for hit in hits},
    }


def links_only(hits, database):
    """A number column without valid numbers, and HSP links."""
    return {
        "columns": [{"key": "n", "type": "number"}],
        "hits": {hit.id: {"n": "not a number"} for hit in hits},
        "hsp_links": {hit.ref: [[{"text": "L", "url": "/l"}]] for hit in hits},
    }


def by_ref(hits, database):
    """A value by ref for the first query, by ID for the others."""
    return {
        "columns": [{"key": "where", "label": "Where"}],
        "hits": {
            **{hit.id: {"where": "by id"} for hit in hits},
            **{hit.ref: {"where": "by ref"} for hit in hits if hit.ref.startswith("0.")},
        },
    }


def broken(hits, database):
    raise RuntimeError("boom")


def slow(hits, database):
    time.sleep(3)
    return {"columns": [{"key": "late"}]}


def nothing(hits, database):
    return None
