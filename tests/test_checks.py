import stat

import pytest

from blastkit import checks


def ids(messages):
    return [m.id for m in messages]


class TestDatabases:
    def test_empty(self, blastkit_settings):
        blastkit_settings(DATABASES=[])
        assert ids(checks.check_databases()) == ["blastkit.E001"]

    def test_invalid_entries(self, blastkit_settings):
        base = {"key": "a", "title": "A", "path": "/x", "type": "nucleotide"}
        blastkit_settings(DATABASES=[base, base, {**base, "key": "b c"}])
        messages = checks.check_databases()
        assert ids(messages).count("blastkit.E002") == 2

    def test_two_defaults(self, blastkit_settings, tmp_path):
        base = {"title": "A", "path": tmp_path / "x", "type": "nucleotide", "default": True}
        blastkit_settings(DATABASES=[{**base, "key": "a"}, {**base, "key": "b"}])
        assert "blastkit.E002" in ids(checks.check_databases())

    def test_missing_files(self, blastkit_settings, tmp_path):
        blastkit_settings(
            DATABASES=[{"key": "a", "title": "A", "path": tmp_path / "x", "type": "nucleotide"}]
        )
        messages = checks.check_databases()
        assert ids(messages) == ["blastkit.E003"]
        assert "x.nin" in messages[0].msg

    def test_hit_url_import(self, blastkit_settings, tmp_path):
        (tmp_path / "x.nin").write_text("")
        base = {"key": "a", "title": "A", "path": tmp_path / "x", "type": "nucleotide"}
        blastkit_settings(DATABASES=[{**base, "hit_url": "tests.hit_urls.nope"}])
        assert ids(checks.check_databases()) == ["blastkit.W003"]
        blastkit_settings(DATABASES=[{**base, "hit_url": "tests.broken_import.detail"}])
        assert ids(checks.check_databases()) == ["blastkit.W003"]
        blastkit_settings(DATABASES=[{**base, "hit_url": "tests.hit_urls.detail"}])
        assert checks.check_databases() == []

    @pytest.mark.blast
    def test_test_databases_ok(self):
        assert checks.check_databases() == []


class TestBlast:
    def test_not_found(self, blastkit_settings, tmp_path):
        blastkit_settings(BLAST_BIN_DIR=str(tmp_path))
        messages = checks.check_blast()
        assert ids(messages) == ["blastkit.E004"]
        assert "blast_formatter" in messages[0].msg

    def make_fake(self, tmp_path, version_output, code=0):
        for name in ("blastn", "blastp", "blastx", "tblastn", "tblastx", "blast_formatter"):
            path = tmp_path / name
            path.write_text(f"#!/bin/sh\necho '{version_output}'\nexit {code}\n")
            path.chmod(path.stat().st_mode | stat.S_IEXEC)

    def test_old_version(self, blastkit_settings, tmp_path):
        self.make_fake(tmp_path, "blastn: 2.9.0+")
        blastkit_settings(BLAST_BIN_DIR=str(tmp_path))
        assert ids(checks.check_blast()) == ["blastkit.W001"]

    def test_version_fails(self, blastkit_settings, tmp_path):
        self.make_fake(tmp_path, "oops", code=1)
        blastkit_settings(BLAST_BIN_DIR=str(tmp_path))
        assert ids(checks.check_blast()) == ["blastkit.E004"]

    def test_only_needed_programs(self, blastkit_settings, tmp_path):
        self.make_fake(tmp_path, "blastn: 2.17.0+")
        (tmp_path / "blastp").unlink()  # blastp needs a protein database; none configured
        blastkit_settings(
            BLAST_BIN_DIR=str(tmp_path),
            DATABASES=[{"key": "a", "title": "A", "path": "/x", "type": "nucleotide"}],
        )
        assert checks.check_blast() == []

    @pytest.mark.blast
    def test_real_blast_ok(self):
        assert checks.check_blast() == []


class TestSettings:
    def test_ok(self):
        assert checks.check_settings() == []

    @pytest.mark.parametrize("setting", ["STATIC_ROOT", "MEDIA_ROOT"])
    def test_job_dir_public(self, settings, blastkit_settings, tmp_path, setting):
        setattr(settings, setting, str(tmp_path))
        blastkit_settings(JOB_DIR=tmp_path / "jobs")
        assert ids(checks.check_settings()) == ["blastkit.E005"]

    def test_job_dir_in_staticfiles_dirs(self, settings, blastkit_settings, tmp_path):
        settings.STATICFILES_DIRS = [("prefix", str(tmp_path))]
        blastkit_settings(JOB_DIR=tmp_path / "jobs")
        assert ids(checks.check_settings()) == ["blastkit.E005"]

    def test_bad_backend(self, blastkit_settings):
        blastkit_settings(JOB_BACKEND="celery")
        assert ids(checks.check_settings()) == ["blastkit.E006"]

    def test_inline_long_timeout(self, blastkit_settings):
        blastkit_settings(JOB_BACKEND="inline", TIMEOUT=60)
        assert ids(checks.check_settings()) == ["blastkit.W002"]
        blastkit_settings(JOB_BACKEND="worker", TIMEOUT=600)
        assert checks.check_settings() == []

    def test_unknown_keys(self, blastkit_settings):
        blastkit_settings(TIMEOUTS=1)
        messages = checks.check_settings()
        assert ids(messages) == ["blastkit.W004"]
        assert "TIMEOUTS" in messages[0].msg

    def test_search_defaults(self, blastkit_settings):
        blastkit_settings(DEFAULT_PRESET="fast", DEFAULT_WORD_SIZE={"megablast": 8})
        assert ids(checks.check_settings()) == ["blastkit.E007", "blastkit.E007"]
