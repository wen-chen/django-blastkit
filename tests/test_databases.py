import os
from pathlib import Path

import pytest

from blastkit.databases import (
    Database,
    DatabaseConfigError,
    databases_of_type,
    get_database,
    load_databases,
)

BASE = {"key": "k", "title": "T", "path": "/data/db", "type": "nucleotide"}


class TestFromConfig:
    def test_minimal(self):
        db = Database.from_config(BASE)
        assert db.path == Path("/data/db") and db.description == "" and db.default is False

    @pytest.mark.parametrize("missing", ["key", "title", "path", "type"])
    def test_missing_required(self, missing):
        config = {k: v for k, v in BASE.items() if k != missing}
        with pytest.raises(DatabaseConfigError, match=missing):
            Database.from_config(config)

    @pytest.mark.parametrize("key", ["a b", "../x", "a/b", "é"])
    def test_bad_key(self, key):
        with pytest.raises(DatabaseConfigError, match="may only contain"):
            Database.from_config({**BASE, "key": key})

    def test_bad_type(self):
        with pytest.raises(DatabaseConfigError, match="type"):
            Database.from_config({**BASE, "type": "dna"})

    def test_name_with_spaces(self):
        with pytest.raises(DatabaseConfigError, match="names with spaces"):
            Database.from_config({**BASE, "path": "/data/My Data/my genes"})
        assert Database.from_config({**BASE, "path": "/data/My Data/genes"})

    def test_unknown_keys(self):
        with pytest.raises(DatabaseConfigError, match="unknown keys: colour"):
            Database.from_config({**BASE, "colour": "red"})

    def test_not_a_dict(self):
        with pytest.raises(DatabaseConfigError, match="dict"):
            Database.from_config(["k"])


class TestFiles:
    def make(self, tmp_path, names, type_="nucleotide"):
        for name in names:
            (tmp_path / name).write_text("x")
        return Database(key="k", title="t", path=tmp_path / "db", type=type_)

    def test_single_volume(self, tmp_path):
        db = self.make(tmp_path, ["db.nin", "db.nsq", "db.nhr", "db.fa", "dbx.nin"])
        assert db.exists()
        assert [p.name for p in db.files()] == ["db.nhr", "db.nin", "db.nsq"]

    def test_alias_and_volumes(self, tmp_path):
        db = self.make(tmp_path, ["db.pal", "db.00.pin", "db.01.psq"], "protein")
        assert db.exists()
        assert [p.name for p in db.files()] == ["db.00.pin", "db.01.psq", "db.pal"]

    def test_split_without_alias(self, tmp_path):
        assert self.make(tmp_path, ["db.00.nin"]).exists()

    def test_wrong_type_does_not_exist(self, tmp_path):
        assert not self.make(tmp_path, ["db.pin"]).exists()

    def test_missing_dir(self, tmp_path):
        db = Database(key="k", title="t", path=tmp_path / "nope" / "db", type="nucleotide")
        assert not db.exists() and db.files() == []

    def test_fingerprint_changes(self, tmp_path):
        db = self.make(tmp_path, ["db.nin", "db.nsq"])
        first = db.fingerprint()
        assert first == db.fingerprint() and len(first) == 16
        (tmp_path / "db.nsq").write_text("longer content")
        os.utime(tmp_path / "db.nsq", ns=(1, 1))
        assert db.fingerprint() != first


class TestExample:
    def test_from_path(self, tmp_path):
        (tmp_path / "ex.fa").write_text(">a\nACGT\n\n")
        db = Database(key="k", title="t", path="/x", type="nucleotide", example=tmp_path / "ex.fa")
        assert db.example_text() == ">a\nACGT"

    def test_from_str_path(self, tmp_path):
        (tmp_path / "ex.fa").write_text(">a\nACGT")
        db = Database(
            key="k", title="t", path="/x", type="nucleotide", example=str(tmp_path / "ex.fa")
        )
        assert db.example_text() == ">a\nACGT"

    def test_literal(self):
        db = Database(key="k", title="t", path="/x", type="nucleotide", example=">a\nACGT\n")
        assert db.example_text() == ">a\nACGT"
        raw = Database(key="k", title="t", path="/x", type="nucleotide", example="ACGTACGT")
        assert raw.example_text() == "ACGTACGT"

    def test_missing_file(self):
        db = Database(key="k", title="t", path="/x", type="nucleotide", example="/no/such.fa")
        assert db.example_text() == ""

    def test_none(self):
        assert Database(key="k", title="t", path="/x", type="nucleotide").example_text() == ""


class TestRegistry:
    def test_load_from_settings(self):
        assert [db.key for db in load_databases()] == ["nucl", "prot", "dup"]
        assert get_database("prot").type == "protein"
        assert get_database("../etc/passwd") is None
        assert [db.key for db in databases_of_type("nucleotide")] == ["nucl", "dup"]

    def test_invalid_and_duplicates_skipped(self, blastkit_settings):
        blastkit_settings(DATABASES=[BASE, {**BASE, "title": "again"}, {"key": "bad"}])
        assert [db.title for db in load_databases()] == ["T"]

    def test_raise_errors(self, blastkit_settings):
        blastkit_settings(DATABASES=[BASE, BASE])
        with pytest.raises(DatabaseConfigError, match="Duplicate"):
            load_databases(raise_errors=True)
        blastkit_settings(DATABASES=[{"key": "bad"}])
        with pytest.raises(DatabaseConfigError):
            load_databases(raise_errors=True)
