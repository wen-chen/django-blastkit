from pathlib import Path

import pytest

from blastkit.conf import settings


def test_defaults():
    assert settings.MAX_QUERIES == 10
    assert settings.JOB_BACKEND == "inline"  # from tests/settings.py


def test_unknown_attribute():
    with pytest.raises(AttributeError):
        settings.NOPE  # noqa: B018


def test_job_dir_default(settings):
    settings.BLASTKIT = {}
    settings.BASE_DIR = Path("/srv/site")
    from blastkit.conf import settings as bk

    assert bk.JOB_DIR == Path("/srv/site/blastkit_jobs")


def test_job_dir_without_base_dir(settings, monkeypatch, tmp_path):
    settings.BLASTKIT = {}
    del settings.BASE_DIR
    monkeypatch.chdir(tmp_path)
    from blastkit.conf import settings as bk

    assert bk.JOB_DIR == tmp_path / "blastkit_jobs"


def test_job_dir_str(blastkit_settings):
    blastkit_settings(JOB_DIR="/tmp/x")
    assert settings.JOB_DIR == Path("/tmp/x")


def test_load_bootstrap_auto(blastkit_settings):
    assert settings.LOAD_BOOTSTRAP is True
    blastkit_settings(BASE_TEMPLATE="base.html")
    assert settings.LOAD_BOOTSTRAP is False
    blastkit_settings(LOAD_BOOTSTRAP=True)
    assert settings.LOAD_BOOTSTRAP is True


def test_no_blastkit_setting(settings):
    del settings.BLASTKIT
    from blastkit.conf import settings as bk

    assert bk.DATABASES == []
    assert bk.unknown_keys() == []


def test_unknown_keys(blastkit_settings):
    blastkit_settings(TIMEOUTS=3)
    assert settings.unknown_keys() == ["TIMEOUTS"]
