"""Test matrix. Run all sessions with `uvx nox`, or one with
`uvx nox -s "tests(python='3.12', django='6.0')"`."""

import nox

nox.options.default_venv_backend = "uv"

PYTHONS = ["3.10", "3.11", "3.12", "3.13", "3.14"]
DJANGOS = ["5.2", "6.0", "6.1"]


def supported(python: str, django: str) -> bool:
    # Django 6.x requires Python 3.12+.
    return not (django.startswith("6.") and python in ("3.10", "3.11"))


@nox.session
@nox.parametrize(
    "python,django",
    [(p, d) for p in PYTHONS for d in DJANGOS if supported(p, d)],
)
def tests(session: nox.Session, django: str) -> None:
    session.install(f"django~={django}.0", "pytest", "pytest-django", "pytest-cov", ".")
    session.run("pytest", *session.posargs, env={"PYTHONDONTWRITEBYTECODE": "1"})


@nox.session(python="3.14")
def lint(session: nox.Session) -> None:
    session.install("ruff")
    session.run("ruff", "check", "src", "tests", "example", "noxfile.py")
    session.run("ruff", "format", "--check", "src", "tests", "example", "noxfile.py")
