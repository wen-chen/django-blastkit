"""The static files work with hashed names (docs/deployment.md, "Browser caching")."""

import re
from pathlib import Path

from django.contrib.staticfiles.storage import ManifestStaticFilesStorage
from django.core.management import call_command

STATIC = Path(__file__).resolve().parent.parent / "src" / "blastkit" / "static" / "blastkit"


class StaticStorage(ManifestStaticFilesStorage):
    support_js_module_import_aggregation = True


def test_every_module_import_is_rewritten(settings, tmp_path):
    settings.STATIC_ROOT = tmp_path
    settings.STORAGES = {
        **settings.STORAGES,
        "staticfiles": {"BACKEND": "tests.test_static.StaticStorage"},
    }
    call_command("collectstatic", interactive=False, verbosity=0)

    hashed = [
        p
        for p in (tmp_path / "blastkit").rglob("*.js")
        if re.search(r"\.[0-9a-f]{12}\.js$", p.name)
    ]
    sources = list(STATIC.rglob("*.js"))
    assert len(hashed) == len(sources)
    for path in hashed:
        text = path.read_text()
        imports = re.findall(r'(?:from |import\()"(\.[^"]+)"', text)
        for url in imports:
            assert re.search(r"\.[0-9a-f]{12}\.js$", url), f"{path.name}: {url} not hashed"
            assert (path.parent / url).resolve().is_file(), f"{path.name}: {url} missing"
    # Every source module that imports others gets rewritten.
    importing = [p for p in sources if re.search(r'from "\./|import\("\./', p.read_text())]
    assert importing


def test_imports_use_the_rewritable_form():
    """Django only rewrites `import ... from "./x.js";` and `import("./x.js")`.

    Its pattern starts at any word "import", so the word must not appear elsewhere
    (comments, strings): the match would run on to the next real import and leave it
    unrewritten.
    """
    for path in STATIC.rglob("*.js"):
        for line in path.read_text().splitlines():
            stripped = line.strip()
            if re.search(r"\bimport\b", stripped):
                assert re.match(r"(import |export \{)", stripped) or "import(" in stripped, (
                    f"{path.name}: the word 'import' outside an import statement: {line}"
                )
            if stripped.startswith("import ") and " from " in stripped:
                assert re.search(r' from "\./[\w/.-]+\.js";$', stripped), f"{path.name}: {line}"
            if "import(" in stripped and not stripped.startswith("//"):
                assert re.search(r'import\("\./[\w/.-]+\.js"\)', stripped), f"{path.name}: {line}"


def _variables(css: str) -> dict[str, str]:
    return dict(re.findall(r"(--bk-[a-z0-9-]+):\s*([^;]+);", css))


def test_documented_colours_match_the_stylesheet():
    css = (STATIC / "blastkit.css").read_text()
    light = _variables(css[css.index(".bk {\n") : css.index('[data-bs-theme="dark"] .bk')])
    dark_start = css.index('[data-bs-theme="dark"] .bk')
    dark = _variables(css[dark_start : css.index("}", dark_start)])
    doc = (STATIC.parents[3] / "docs" / "customization.md").read_text()
    row = r"^\| `(--bk-[a-z0-9-]+)` \| `([^`]+)` \| ([^|]+) \|"
    rows = {name: (a, b) for name, a, b in re.findall(row, doc, re.M)}
    assert set(light) <= set(rows)
    for name, value in light.items():
        documented_light, documented_dark = rows[name]
        assert documented_light == value, name
        expected_dark = f"`{dark[name]}`" if name in dark else "(same)"
        assert documented_dark.strip() == expected_dark, name


def test_documentation_images_exist_and_are_used():
    docs = STATIC.parents[3] / "docs"
    used = set()
    for page in [*docs.glob("*.md"), docs.parent / "README.md"]:
        for target in re.findall(r"!\[[^\]]*\]\(([^)\s]+)\)", page.read_text()):
            if "/docs/images/" in target or target.startswith("images/"):
                name = target.rsplit("/", 1)[1]
                assert (docs / "images" / name).is_file(), f"{page.name}: {target}"
                used.add(name)
    assert used == {p.name for p in (docs / "images").iterdir()}
