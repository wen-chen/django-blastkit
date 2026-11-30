from __future__ import annotations

from django import template
from django.templatetags.static import static
from django.utils.html import format_html, format_html_join

from blastkit.conf import settings

register = template.Library()

_LOADED = "_blastkit_assets_loaded"


@register.simple_tag(takes_context=True)
def blastkit_assets(context) -> str:
    """CSS and JS links for blastkit pages. Outputs them only once per page."""
    if context.get(_LOADED):
        return ""
    # The outermost context dict survives {% extends %}/{% block %} scoping.
    context.dicts[0][_LOADED] = True
    sheets = []
    if settings.LOAD_BOOTSTRAP:
        sheets.append(static("blastkit/vendor/bootstrap.min.css"))
    sheets.append(static("blastkit/blastkit.css"))
    links = format_html_join("", '<link rel="stylesheet" href="{}">', ((s,) for s in sheets))
    script = format_html('<script type="module" src="{}"></script>', static("blastkit/blastkit.js"))
    return links + script


@register.filter
def bk_evalue(value) -> str:
    """E-values in a compact scientific notation: 0.0, 3e-45, 0.012, 4.1."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    if number == 0:
        return "0.0"
    if number < 1e-3:
        mantissa, exponent = f"{number:.1e}".split("e")
        mantissa = mantissa.rstrip("0").rstrip(".")
        return f"{mantissa}e{int(exponent)}"
    return f"{number:.2g}" if number < 1 else f"{number:.1f}"


@register.filter
def bk_percent(value, digits=1) -> str:
    try:
        return f"{float(value):.{int(digits)}f}%"
    except (TypeError, ValueError):
        return ""


@register.filter
def bk_seconds(value) -> str:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return ""
    if seconds < 0.1:
        return "< 0.1 s"
    if seconds < 60:
        return f"{seconds:.1f} s"
    minutes, seconds = divmod(round(seconds), 60)
    return f"{minutes} min {seconds} s"


@register.filter
def bk_query_cover(hit, query) -> float:
    return query.query_cover(hit)
