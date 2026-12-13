import json
from pathlib import Path

import pytest

from blastkit.results import Hit, Hsp, parse_report, resolve_hit_id

JSON_DIR = Path(__file__).parent / "data" / "json"


def load(name):
    return parse_report(JSON_DIR / f"{name}.json")


class TestParse:
    def test_blastn_report(self):
        report = load("blastn")
        assert report.program == "blastn"
        assert report.version == "BLASTN 2.17.0+"
        assert [q.id for q in report.queries] == ["q_exact", "q_mut", "q_rc", "q_none"]
        assert report.queries[0].description == "exact fragment of seq03"
        assert report.queries[0].blast_id == "Query_1"
        assert report.queries[0].length == 300
        assert report.hit_count == sum(len(q.hits) for q in report.queries)

    def test_no_hits(self):
        query = load("blastn").queries[3]
        assert query.hits == []
        assert query.message == "No hits found"

    def test_hit_fields_parse_seqids(self):
        hit = load("blastn").queries[0].hits[0]
        assert hit.id == "seq03"
        assert hit.raw_id == "seq03"
        assert not hit.is_local_id
        assert hit.title == "synthetic transcript seq03"
        assert hit.description == "synthetic transcript seq03"
        assert hit.title_words == ["synthetic", "transcript", "seq03"]

    def test_hit_fields_local_ids(self):
        hit = load("dup").queries[0].hits[0]
        assert hit.raw_id.startswith("gnl|BL_ORD_ID|")
        assert hit.is_local_id
        assert hit.id == "geneA"
        assert hit.title_words[1] == "geneA-Danio-rerio"
        assert hit.description == "geneA-Danio-rerio"

    def test_query_ids_mapped_by_position(self):
        report = parse_report(
            JSON_DIR / "blastn.json",
            query_ids=[("a", "A"), ("a_2", "B"), ("c", ""), ("d", "")],
        )
        assert [(q.id, q.description) for q in report.queries][:2] == [("a", "A"), ("a_2", "B")]

    def test_parse_from_text_and_dict(self):
        text = (JSON_DIR / "blastp.json").read_text()
        assert parse_report(text).program == "blastp"
        assert parse_report(json.loads(text)).program == "blastp"

    def test_single_output_object(self):
        data = json.loads((JSON_DIR / "blastp.json").read_text())
        data["BlastOutput2"] = data["BlastOutput2"][0]
        assert len(parse_report(data).queries) == 1

    def test_empty(self):
        report = parse_report({})
        assert report.queries == [] and report.hit_count == 0

    def test_db_key_on_hits(self):
        report = parse_report(JSON_DIR / "blastn.json", db_key="nucl")
        assert report.queries[0].hits[0].db_key == "nucl"


class TestHitStatistics:
    def test_scores(self):
        hit = load("blastn").queries[0].hits[0]
        assert hit.evalue < 1e-100
        assert hit.identity_percent == 100.0
        assert hit.query_cover(300) == 100.0
        assert hit.bit_score == hit.best_hsp.bit_score
        assert hit.total_score >= hit.bit_score

    def test_query_cover_union(self):
        hsps = [
            make_hsp(query_from=1, query_to=50),
            make_hsp(query_from=40, query_to=60),
            make_hsp(query_from=81, query_to=100),
            make_hsp(query_from=61, query_to=70),  # adjacent to 40-60
        ]
        hit = Hit(1, "x", "x", "x", "x", 100, hsps)
        assert hit.query_cover(100) == 90.0
        assert hit.query_cover(0) == 0.0
        assert Hit(1, "x", "x", "x", "x", 100, []).query_cover(100) == 0.0

    def test_ranges(self):
        hsp = make_hsp(query_from=50, query_to=1, hit_from=7, hit_to=90)
        assert hsp.query_range == (1, 50)
        assert hsp.hit_range == (7, 90)

    def test_query_cover_reverse_coordinates(self):
        hit = Hit(1, "x", "x", "x", "x", 100, [make_hsp(query_from=50, query_to=1)])
        assert hit.query_cover(100) == 50.0

    def test_empty_hit(self):
        hit = Hit(1, "x", "x", "x", "x", 100, [])
        assert hit.best_hsp is None and hit.bit_score == 0 and hit.identity_percent == 0


def make_hsp(**kwargs):
    defaults = dict(
        num=1, bit_score=50.0, score=25, evalue=1e-5, identity=10, align_len=10, gaps=0,
        query_from=1, query_to=10, hit_from=1, hit_to=10, qseq="A" * 10, hseq="A" * 10,
        midline="|" * 10,
    )  # fmt: skip
    defaults.update(kwargs)
    return Hsp(**defaults)


class TestHsp:
    def test_percentages(self):
        hsp = make_hsp(identity=9, positive=10, gaps=1)
        assert hsp.identity_percent == 90.0
        assert hsp.positive_percent == 100.0
        assert hsp.gaps_percent == 10.0
        assert make_hsp().positive_percent is None
        zero = make_hsp(align_len=0)
        assert zero.identity_percent == 0 and zero.gaps_percent == 0

    def test_strand_and_frame_labels(self):
        rc = load("blastn").queries[2].hits[0].hsps[0]
        assert rc.strand == "Plus/Minus"
        assert rc.frame == ""
        tx = load("tblastx").queries[0].hits[0].hsps[0]
        assert tx.frame == "-2/-2"
        assert tx.strand == ""

    def test_blocks_plain(self):
        hsp = load("blastn").queries[0].hits[0].hsps[0]  # query 1-300, hit 31-330
        blocks = hsp.blocks()
        assert len(blocks) == 5
        assert (blocks[0].query_start, blocks[0].query_end) == (1, 60)
        assert (blocks[0].hit_start, blocks[0].hit_end) == (31, 90)
        assert (blocks[-1].query_end, blocks[-1].hit_end) == (300, 330)
        assert "".join(b.query for b in blocks) == hsp.qseq

    def test_blocks_minus_strand(self):
        hsp = load("blastn").queries[2].hits[0].hsps[0]  # hit 300 -> 1
        blocks = hsp.blocks()
        assert (blocks[0].hit_start, blocks[0].hit_end) == (300, 241)
        assert blocks[-1].hit_end == 1

    def test_blocks_blastx_negative_frame(self):
        hsp = load("blastx").queries[2].hits[0].hsps[0]  # frame -1, query 1-252
        blocks = hsp.blocks()
        assert blocks[0].query_start == 252
        assert blocks[0].query_end == 252 - 60 * 3 + 1
        assert blocks[-1].query_end == 1
        assert (blocks[0].hit_start, blocks[0].hit_end) == (17, 76)

    def test_blocks_tblastn(self):
        hsp = load("tblastn").queries[0].hits[0].hsps[0]  # query 1-100, hit 31-330
        blocks = hsp.blocks()
        assert (blocks[0].hit_start, blocks[0].hit_end) == (31, 210)
        assert blocks[-1].hit_end == 330

    def test_blocks_with_gaps(self):
        hsp = make_hsp(
            qseq="AC-GT", hseq="ACTGT", midline="|| ||", query_from=10, query_to=13,
            hit_from=20, hit_to=24, align_len=5,
        )  # fmt: skip
        block = hsp.blocks(width=3)
        assert (block[0].query_start, block[0].query_end) == (10, 11)
        assert (block[1].query_start, block[1].query_end) == (12, 13)
        assert (block[0].hit_start, block[0].hit_end) == (20, 22)

    def test_block_all_gaps(self):
        hsp = make_hsp(
            qseq="A---",
            hseq="AAAA",
            midline="|   ",
            query_from=5,
            query_to=5,
            hit_from=1,
            hit_to=4,
            align_len=4,
        )
        blocks = hsp.blocks(width=1)
        assert [(b.query_start, b.query_end) for b in blocks] == [(5, 5), (6, 6), (6, 6), (6, 6)]

    def test_direction_from_coordinates(self):
        hsp = make_hsp(hit_from=10, hit_to=1)
        assert hsp.blocks()[0].hit_start == 10


@pytest.mark.parametrize(
    ("raw", "title", "expected"),
    [
        ("ZFLNCT00008", "ZFLNCT00008", "ZFLNCT00008"),
        ("gnl|BL_ORD_ID|157", "thor thor-Danio-rerio", "thor"),
        ("gnl|BL_ORD_ID|3", "", "gnl|BL_ORD_ID|3"),
        ("ref|XM_087251236.1|", "PREDICTED: tp53", "XM_087251236.1"),
        ("gb|AB123456.1|", "", "AB123456.1"),
        ("lcl|seq1|", "", "seq1"),
        ("sp|P04637|P53_HUMAN", "Cellular tumor antigen p53", "sp|P04637|P53_HUMAN"),
        ("pdb|1ABC|A", "", "pdb|1ABC|A"),
        ("gnl|db|", "", "db"),
        ("|x|", "", "|x|"),
        ("a|b|c|", "", "a|b|c|"),
    ],
)
def test_resolve_hit_id(raw, title, expected):
    assert resolve_hit_id(raw, title) == expected


def test_alignment_text():
    hsp = make_hsp(
        qseq="ACGTA", hseq="ACGAA", midline="||| |", query_from=8, query_to=12,
        hit_from=105, hit_to=101, align_len=5, hit_strand="Minus", query_strand="Plus",
    )  # fmt: skip
    assert hsp.alignment_text(width=3) == (
        "Query  8    ACG  10\n"
        "            |||\n"
        "Sbjct  105  ACG  103\n"
        "\n"
        "Query  11   TA  12\n"
        "             |\n"
        "Sbjct  102  AA  101"
    )
