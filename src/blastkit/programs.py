"""Definitions of the BLAST+ programs blastkit can run, and the whitelist of parameters.

Every command-line argument that reaches BLAST+ comes from :func:`build_arguments`;
nothing the user submits is passed through without being checked against these
definitions (design decision D6).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from django.utils.translation import gettext_lazy as _

from .databases import NUCLEOTIDE, PROTEIN


class ParameterError(ValueError):
    """A search parameter is not allowed; the message is shown to the user."""


@dataclass(frozen=True)
class Task:
    name: str | None  # value for -task; None means the program has no -task choice
    word_size_default: int | None
    word_size_min: int | None = None
    word_size_max: int | None = None
    word_size_values: tuple[int, ...] = ()  # explicit list instead of a range

    @property
    def has_word_size(self) -> bool:
        return self.word_size_default is not None

    def word_size_allowed(self, value: int) -> bool:
        if not self.has_word_size:
            return False
        if self.word_size_values:
            return value in self.word_size_values
        return self.word_size_min <= value <= self.word_size_max  # type: ignore[operator]

    def word_size_hint(self) -> str:
        if self.word_size_values:
            return " or ".join(str(v) for v in self.word_size_values)
        return f"{self.word_size_min}-{self.word_size_max}"


@dataclass(frozen=True)
class Program:
    name: str
    query_type: str
    db_type: str
    tasks: tuple[Task, ...]
    has_matrix: bool
    low_complexity_option: str  # "-dust" or "-seg"
    low_complexity_default: bool  # BLAST+'s own default for this program
    supports_gap_costs: bool = True

    @property
    def default_task(self) -> Task:
        return self.tasks[0]

    @property
    def has_task_choice(self) -> bool:
        return self.tasks[0].name is not None

    def get_task(self, name: str | None) -> Task:
        if not self.has_task_choice:
            if name not in (None, ""):
                raise ParameterError(_("%(program)s has no task option.") % {"program": self.name})
            return self.tasks[0]
        if name in (None, ""):
            return self.default_task
        for task in self.tasks:
            if task.name == name:
                return task
        raise ParameterError(
            _("Unknown task %(task)s for %(program)s.") % {"task": name, "program": self.name}
        )

    def task_key(self, task: Task) -> str:
        """The key of ``task`` in ``DEFAULT_WORD_SIZE``: the task name, or the program name."""
        return task.name or self.name

    def default_word_size(self, task: Task) -> int | None:
        """The site's default word size for ``task`` (``DEFAULT_WORD_SIZE``), else BLAST+'s."""
        site = site_word_size(self, task)
        return task.word_size_default if site is None else site

    @property
    def preset_kind(self) -> str:
        """Which preset table applies: nucleotide scoring for blastn, protein otherwise."""
        return NUCLEOTIDE if self.name == "blastn" else PROTEIN


# Word size limits verified against BLAST+ 2.17.0 (see 04-spec-v0.1.md, section 3).
_PROTEIN_WORD = {"word_size_min": 2, "word_size_max": 7}

PROGRAMS: dict[str, Program] = {
    p.name: p
    for p in (
        Program(
            name="blastn",
            query_type=NUCLEOTIDE,
            db_type=NUCLEOTIDE,
            tasks=(
                Task("megablast", 28, 11, 64),
                Task("dc-megablast", 11, word_size_values=(11, 12)),
                Task("blastn", 11, 7, 64),
                Task("blastn-short", 7, 4, 16),
            ),
            has_matrix=False,
            low_complexity_option="-dust",
            low_complexity_default=True,
        ),
        Program(
            name="blastp",
            query_type=PROTEIN,
            db_type=PROTEIN,
            tasks=(
                Task("blastp", 3, **_PROTEIN_WORD),
                Task("blastp-short", 2, **_PROTEIN_WORD),
                Task("blastp-fast", 3, **_PROTEIN_WORD),
            ),
            has_matrix=True,
            low_complexity_option="-seg",
            low_complexity_default=False,
        ),
        Program(
            name="blastx",
            query_type=NUCLEOTIDE,
            db_type=PROTEIN,
            tasks=(Task(None, 3, **_PROTEIN_WORD),),
            has_matrix=True,
            low_complexity_option="-seg",
            low_complexity_default=True,
        ),
        Program(
            name="tblastn",
            query_type=PROTEIN,
            db_type=NUCLEOTIDE,
            tasks=(Task(None, 3, **_PROTEIN_WORD),),
            has_matrix=True,
            low_complexity_option="-seg",
            low_complexity_default=True,
        ),
        Program(
            name="tblastx",
            query_type=NUCLEOTIDE,
            db_type=NUCLEOTIDE,
            tasks=(Task(None, None),),
            has_matrix=True,
            low_complexity_option="-seg",
            low_complexity_default=True,
            supports_gap_costs=False,  # tblastx is ungapped; -gapopen is rejected
        ),
    )
}

MATRICES = ("BLOSUM45", "BLOSUM50", "BLOSUM62", "BLOSUM80", "BLOSUM90", "PAM30", "PAM70", "PAM250")
DEFAULT_MATRIX = "BLOSUM62"


@dataclass(frozen=True)
class Preset:
    name: str
    label: Any
    nucleotide: dict[str, Any] = field(default_factory=dict)
    protein: dict[str, Any] = field(default_factory=dict)

    def params_for(self, program: Program) -> dict[str, Any]:
        params = dict(self.nucleotide if program.preset_kind == NUCLEOTIDE else self.protein)
        if not program.supports_gap_costs:
            params.pop("gapopen", None)
            params.pop("gapextend", None)
        return params


PRESETS: dict[str, Preset] = {
    p.name: p
    for p in (
        Preset(
            "normal",
            _("Normal"),
            nucleotide={"reward": 2, "penalty": -3, "gapopen": 5, "gapextend": 2},
            protein={"matrix": "BLOSUM62", "gapopen": 11, "gapextend": 1},
        ),
        Preset(
            "near",
            _("Near match"),
            nucleotide={"reward": 1, "penalty": -3, "gapopen": 5, "gapextend": 2, "word_size": 15},
            protein={"matrix": "BLOSUM90", "gapopen": 10, "gapextend": 1},
        ),
        Preset(
            "distant",
            _("Distant"),
            nucleotide={"reward": 1, "penalty": -1, "gapopen": 2, "gapextend": 1, "word_size": 9},
            protein={"matrix": "BLOSUM45", "gapopen": 14, "gapextend": 2},
        ),
        Preset("custom", _("Custom (BLAST+ defaults)")),
    )
}
DEFAULT_PRESET = "normal"


def get_program(name: str) -> Program:
    try:
        return PROGRAMS[name]
    except KeyError:
        raise ParameterError(_("Unknown program %(program)s.") % {"program": name}) from None


def site_word_size(program: Program, task: Task) -> int | None:
    """The word size set for ``task`` in ``DEFAULT_WORD_SIZE``, if it is a valid one."""
    from .conf import settings

    value = (settings.DEFAULT_WORD_SIZE or {}).get(program.task_key(task))
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if task.word_size_allowed(value) else None


def search_default_errors() -> list[str]:
    """Problems with ``DEFAULT_PRESET`` and ``DEFAULT_WORD_SIZE`` (system check E007)."""
    from .conf import settings

    errors: list[str] = []
    if settings.DEFAULT_PRESET not in PRESETS:
        errors.append(
            f'BLASTKIT["DEFAULT_PRESET"] is {settings.DEFAULT_PRESET!r}; expected one of '
            f"{', '.join(PRESETS)}."
        )
    word_sizes = settings.DEFAULT_WORD_SIZE
    if not isinstance(word_sizes, dict):
        return [*errors, 'BLASTKIT["DEFAULT_WORD_SIZE"] must be a dictionary.']
    tasks = {
        program.task_key(task): task
        for program in PROGRAMS.values()
        for task in program.tasks
        if task.has_word_size
    }
    for key, value in word_sizes.items():
        task = tasks.get(key)
        if task is None:
            errors.append(
                f'BLASTKIT["DEFAULT_WORD_SIZE"] has an unknown task {key!r}; expected one of '
                f"{', '.join(tasks)}."
            )
        elif isinstance(value, bool) or not isinstance(value, int):
            errors.append(f'BLASTKIT["DEFAULT_WORD_SIZE"][{key!r}] must be a whole number.')
        elif not task.word_size_allowed(value):
            errors.append(
                f'BLASTKIT["DEFAULT_WORD_SIZE"][{key!r}] is {value}; it must be '
                f"{task.word_size_hint()}."
            )
    return errors


def compatible_programs(query_type: str | None, db_type: str | None) -> list[Program]:
    return [
        p
        for p in PROGRAMS.values()
        if (query_type is None or p.query_type == query_type)
        and (db_type is None or p.db_type == db_type)
    ]


@dataclass
class SearchParameters:
    """User-chosen parameters. Call :meth:`validate` before :meth:`build_arguments`."""

    program: str
    task: str | None = None
    evalue: float = 1e-3
    max_target_seqs: int = 50
    word_size: int | None = None
    matrix: str | None = None
    preset: str = DEFAULT_PRESET
    low_complexity: bool | None = None  # None: the program's BLAST+ default

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SearchParameters:
        known = {k: data[k] for k in cls.__dataclass_fields__ if k in data}
        return cls(**known)

    def validate(
        self, evalue_choices: list[float] | None = None, max_target_choices: list[int] | None = None
    ) -> SearchParameters:
        """Check every value against the whitelist. Returns a normalised copy."""
        from .conf import settings

        evalue_choices = settings.EVALUE_CHOICES if evalue_choices is None else evalue_choices
        max_target_choices = (
            settings.MAX_TARGET_SEQS_CHOICES if max_target_choices is None else max_target_choices
        )
        program = get_program(self.program)
        task = program.get_task(self.task)

        try:
            evalue = float(self.evalue)
        except (TypeError, ValueError):
            raise ParameterError(_("Invalid e-value.")) from None
        if not any(_same_float(evalue, float(c)) for c in evalue_choices):
            raise ParameterError(_("E-value %(value)s is not allowed.") % {"value": self.evalue})

        try:
            max_target = int(self.max_target_seqs)
        except (TypeError, ValueError):
            raise ParameterError(_("Invalid maximum number of hits.")) from None
        if max_target not in [int(c) for c in max_target_choices]:
            raise ParameterError(
                _("Maximum number of hits %(value)s is not allowed.") % {"value": max_target}
            )

        if self.preset not in PRESETS:
            raise ParameterError(_("Unknown preset %(preset)s.") % {"preset": self.preset})

        word_size: int | None = None
        if self.word_size not in (None, ""):
            if not task.has_word_size:
                raise ParameterError(
                    _("Word size cannot be set for %(program)s.") % {"program": program.name}
                )
            try:
                word_size = int(self.word_size)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                raise ParameterError(_("Word size must be a whole number.")) from None
            if not task.word_size_allowed(word_size):
                raise ParameterError(
                    _("Word size for %(task)s must be %(hint)s.")
                    % {"task": task.name or program.name, "hint": task.word_size_hint()}
                )
        elif task.has_word_size:
            # Record the site default explicitly, so the job shows the value actually used.
            word_size = site_word_size(program, task)

        matrix: str | None = None
        if self.matrix not in (None, ""):
            if not program.has_matrix:
                raise ParameterError(
                    _("A scoring matrix cannot be set for %(program)s.") % {"program": program.name}
                )
            if self.matrix not in MATRICES:
                raise ParameterError(_("Unknown scoring matrix %(m)s.") % {"m": self.matrix})
            matrix = self.matrix

        low_complexity = (
            program.low_complexity_default if self.low_complexity is None else self.low_complexity
        )
        return SearchParameters(
            program=program.name,
            task=task.name,
            evalue=evalue,
            max_target_seqs=max_target,
            word_size=word_size,
            matrix=matrix,
            preset=self.preset,
            low_complexity=bool(low_complexity),
        )

    def effective(self) -> dict[str, Any]:
        """The scoring options actually sent to BLAST+, after applying the preset."""
        program = get_program(self.program)
        task = program.get_task(self.task)
        options: dict[str, Any] = {}
        preset_params = PRESETS[self.preset].params_for(program)

        if task.has_word_size:
            preset_word = preset_params.pop("word_size", None)
            # Presets bypass the UI range (BLAST+ accepts any value >= 4), except where
            # BLAST+ itself only accepts fixed values (dc-megablast: 11 or 12).
            preset_applies = preset_word is not None and (
                not task.word_size_values or preset_word in task.word_size_values
            )
            if preset_applies:
                options["word_size"] = preset_word
            elif self.word_size is not None:
                options["word_size"] = self.word_size
        else:
            preset_params.pop("word_size", None)

        if program.has_matrix:
            matrix = preset_params.pop("matrix", None) or self.matrix
            if matrix:
                options["matrix"] = matrix
        options.update(preset_params)
        return options

    def build_arguments(self) -> list[str]:
        """BLAST+ arguments for these (validated) parameters.

        Excludes ``-query``, ``-db``, ``-out``, ``-outfmt`` and ``-num_threads``, which the
        runner adds.
        """
        program = get_program(self.program)
        args: list[str] = []
        if program.has_task_choice:
            args += ["-task", program.get_task(self.task).name]  # type: ignore[list-item]
        args += ["-evalue", _format_float(self.evalue)]
        args += ["-max_target_seqs", str(int(self.max_target_seqs))]
        for name in ("word_size", "matrix", "reward", "penalty", "gapopen", "gapextend"):
            value = self.effective().get(name)
            if value is not None:
                args += [f"-{name}", str(value)]
        if self.low_complexity is not None:
            args += [program.low_complexity_option, "yes" if self.low_complexity else "no"]
        return args


def _same_float(a: float, b: float) -> bool:
    return a == b or (b != 0 and abs(a - b) / abs(b) < 1e-9)


def _format_float(value: float) -> str:
    return f"{float(value):g}"


def programs_metadata() -> dict[str, Any]:
    """A JSON-serialisable description of programs and presets for the search page's JS."""
    return {
        "programs": {
            p.name: {
                "query_type": p.query_type,
                "db_type": p.db_type,
                "has_matrix": p.has_matrix,
                "low_complexity_default": p.low_complexity_default,
                "tasks": [
                    {
                        "name": t.name,
                        "word_size_default": p.default_word_size(t),
                        "word_size_hint": t.word_size_hint() if t.has_word_size else "",
                        "word_size_values": list(t.word_size_values),
                    }
                    for t in p.tasks
                ],
            }
            for p in PROGRAMS.values()
        },
        "presets": {
            name: {
                "fixes_matrix": "matrix" in preset.protein,
                "fixes_word_size": "word_size" in preset.nucleotide,
            }
            for name, preset in PRESETS.items()
        },
    }
