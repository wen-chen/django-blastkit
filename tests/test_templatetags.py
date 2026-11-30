import pytest
from django.template import Context, Template

from blastkit.templatetags.blastkit import bk_evalue, bk_percent, bk_seconds


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, "0.0"),
        (0.0, "0.0"),
        (3.2e-45, "3.2e-45"),
        (1e-100, "1e-100"),
        (2.0e-4, "2e-4"),
        (0.0123, "0.012"),
        (0.5, "0.5"),
        (4.12, "4.1"),
        (12, "12.0"),
        ("x", ""),
        (None, ""),
    ],
)
def test_evalue(value, expected):
    assert bk_evalue(value) == expected


def test_percent():
    assert bk_percent(93.456) == "93.5%"
    assert bk_percent(93.456, 0) == "93%"
    assert bk_percent(None) == ""


def test_seconds():
    assert bk_seconds(3.14) == "3.1 s"
    assert bk_seconds(125.4) == "2 min 5 s"
    assert bk_seconds(0.04) == "< 0.1 s"
    assert bk_seconds(None) == ""


def test_assets_only_once(settings):
    template = Template("{% load blastkit %}{% blastkit_assets %}{% blastkit_assets %}")
    html = template.render(Context())
    assert html.count("blastkit.js") == 1
    assert "bootstrap.min.css" in html
