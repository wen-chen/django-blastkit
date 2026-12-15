import logging

import pytest

from blastkit import links
from blastkit.databases import Database
from blastkit.results import Hit


def db(hit_url):
    return Database(key="k", title="t", path="/x", type="nucleotide", hit_url=hit_url)


def hit(raw_id="ZFLNCT00008", title="ZFLNCT00008"):
    from blastkit.results import resolve_hit_id

    return Hit(1, resolve_hit_id(raw_id, title), raw_id, "acc", title, 100, [])


@pytest.fixture(autouse=True)
def reset_warnings():
    links._warned.clear()


class TestFormatString:
    def test_id(self):
        assert links.hit_url(hit(), db("/zflnc/{id}")) == "/zflnc/ZFLNCT00008"

    def test_title_words_for_local_ids(self):
        h = hit("gnl|BL_ORD_ID|157", "thor thor-Danio-rerio")
        assert links.hit_url(h, db("/crisprlnc/detail/{title_words[1]}")) == (
            "/crisprlnc/detail/thor-Danio-rerio"
        )
        assert links.hit_url(h, db("/x/{id}")) == "/x/thor"

    def test_db_key_and_accession(self):
        assert links.hit_url(hit(), db("/{db_key}/{accession}")) == "/k/acc"

    def test_values_are_url_encoded(self):
        h = hit("a b/c?d", "x")
        assert links.hit_url(h, db("/r/{id}")) == "/r/a%20b%2Fc%3Fd"

    def test_index_error_gives_no_link_and_warns_once(self, caplog):
        caplog.set_level(logging.WARNING, logger="blastkit")
        d = db("/d/{title_words[5]}")
        assert links.hit_url(hit(), d) is None
        assert links.hit_url(hit(), d) is None
        assert len([r for r in caplog.records if "failed for hit" in r.message]) == 1

    def test_unknown_field(self):
        assert links.hit_url(hit(), db("/d/{nope}")) is None

    def test_absolute_url(self):
        assert links.hit_url(hit(), db("https://example.org/{id}")) == (
            "https://example.org/ZFLNCT00008"
        )

    def test_no_hit_url(self):
        assert links.hit_url(hit(), db(None)) is None


class TestCallable:
    def test_dotted_path(self):
        h = hit("gnl|BL_ORD_ID|157", "thor thor-Danio-rerio")
        assert links.hit_url(h, db("tests.hit_urls.detail")) == "/detail/thor-Danio-rerio/"

    def test_returns_none(self):
        assert links.hit_url(hit(), db("tests.hit_urls.detail")) is None

    def test_plain_callable(self):
        assert links.hit_url(hit(), db(lambda h, d: f"/{d.key}/{h.id}")) == "/k/ZFLNCT00008"

    def test_import_error(self, caplog):
        caplog.set_level(logging.WARNING, logger="blastkit")
        assert links.hit_url(hit(), db("tests.hit_urls.missing")) is None
        assert links.hit_url(hit(), db("tests.broken_import.detail")) is None
        assert "Cannot import" in caplog.text

    def test_exception_is_contained(self, caplog):
        caplog.set_level(logging.WARNING, logger="blastkit")
        assert links.hit_url(hit(), db("tests.hit_urls.broken")) is None
        assert "boom" in caplog.text

    def test_unsafe_scheme_rejected(self):
        assert links.hit_url(hit(), db("tests.hit_urls.javascript")) is None


def test_annotate_sets_urls():
    from blastkit.results import QueryResult, Report

    h = hit()
    report = Report("blastn", "", "", {}, [QueryResult(1, "q", "", 10, [h])])
    links.annotate(report, db("/z/{id}"))
    assert h.url == "/z/ZFLNCT00008"
    h.url = None
    links.annotate(report, db(None))
    assert h.url is None
