from __future__ import annotations

from django import forms
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from .conf import settings
from .databases import Database, get_database, load_databases
from .programs import (
    MATRICES,
    PRESETS,
    PROGRAMS,
    ParameterError,
    SearchParameters,
    compatible_programs,
)
from .sequences import ParsedQueries, SequenceError, parse_sequences

# The "database" choice for target sequences entered by the user (spec v0.3 section 6);
# not a valid database key, so it cannot clash with one.
SUBJECT_CHOICE = "@subject"


def evalue_label(value: float) -> str:
    return f"{float(value):g}"


class SearchForm(forms.Form):
    sequence = forms.CharField(
        label=_("Query sequences"),
        widget=forms.Textarea(
            attrs={
                "rows": 8,
                "spellcheck": "false",
                "autocomplete": "off",
                "class": "form-control font-monospace bk-sequence",
                "placeholder": _("Paste one or more sequences in FASTA format, or a raw sequence."),
            }
        ),
        strip=False,
    )
    database = forms.ChoiceField(
        label=_("Database"), widget=forms.Select(attrs={"class": "form-select"})
    )
    extra_databases = forms.MultipleChoiceField(
        label=_("Also search"),
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
        help_text=_("Databases of the same type, searched with the same settings."),
    )
    subject = forms.CharField(
        label=_("Target sequences"),
        required=False,
        widget=forms.Textarea(
            attrs={
                "rows": 6,
                "spellcheck": "false",
                "autocomplete": "off",
                "class": "form-control font-monospace bk-sequence",
                "placeholder": _("Paste the sequences to align the queries with, in FASTA format."),
            }
        ),
        help_text=_('Used when the database is "Sequences I enter".'),
        strip=False,
    )
    program = forms.ChoiceField(
        label=_("Program"),
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
        help_text=_("Leave empty to choose automatically."),
    )
    task = forms.ChoiceField(
        label=_("Task"), required=False, widget=forms.Select(attrs={"class": "form-select"})
    )
    evalue = forms.ChoiceField(
        label=_("E-value"), widget=forms.Select(attrs={"class": "form-select"})
    )
    max_target_seqs = forms.TypedChoiceField(
        label=_("Max. hits"), coerce=int, widget=forms.Select(attrs={"class": "form-select"})
    )
    preset = forms.ChoiceField(
        label=_("Sensitivity"),
        required=False,  # missing: DEFAULT_PRESET
        choices=[(name, preset.label) for name, preset in PRESETS.items()],
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    word_size = forms.IntegerField(
        label=_("Word size"),
        required=False,
        widget=forms.NumberInput(attrs={"class": "form-control", "placeholder": _("default")}),
    )
    matrix = forms.ChoiceField(
        label=_("Scoring matrix"),
        required=False,
        choices=[("", _("default")), *[(m, m) for m in MATRICES]],
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    low_complexity = forms.BooleanField(
        label=_("Filter low-complexity regions"),
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.databases = load_databases()
        self.fields["extra_databases"].choices = [(db.key, db.title) for db in self.databases]
        self.fields["database"].choices = [(db.key, db.title) for db in self.databases] + [
            (SUBJECT_CHOICE, _("Sequences I enter (no database)"))
        ]
        default = next((db for db in self.databases if db.default), None)
        if default is None and self.databases:
            default = self.databases[0]
        if default is not None:
            self.fields["database"].initial = default.key
        self.fields["program"].choices = [("", _("Auto"))] + [(p, p) for p in PROGRAMS]
        tasks = sorted({t.name for p in PROGRAMS.values() for t in p.tasks if t.name})
        self.fields["task"].choices = [("", _("default"))] + [(t, t) for t in tasks]
        self.fields["evalue"].choices = [
            (evalue_label(v), evalue_label(v)) for v in settings.EVALUE_CHOICES
        ]
        self.fields["evalue"].initial = evalue_label(settings.DEFAULT_EVALUE)
        self.fields["max_target_seqs"].choices = [
            (n, str(n)) for n in settings.MAX_TARGET_SEQS_CHOICES
        ]
        self.fields["max_target_seqs"].initial = settings.DEFAULT_MAX_TARGET_SEQS
        self.fields["preset"].initial = settings.DEFAULT_PRESET
        self.parsed: ParsedQueries | None = None
        self.subjects: ParsedQueries | None = None
        self.database: Database | None = None  # the first of selected_databases
        self.selected_databases: list[Database] = []
        self.parameters: SearchParameters | None = None

    def clean_sequence(self):
        text = self.cleaned_data["sequence"]
        try:
            self.parsed = parse_sequences(text)
        except SequenceError as exc:
            raise forms.ValidationError(str(exc)) from exc
        return text

    @property
    def is_subject_search(self) -> bool:
        return self.cleaned_data.get("database") == SUBJECT_CHOICE

    def clean_database(self):
        key = self.cleaned_data["database"]
        if key == SUBJECT_CHOICE:
            return key
        self.database = get_database(key)
        if self.database is None:  # pragma: no cover - ChoiceField already rejects it
            raise forms.ValidationError(gettext("Unknown database."))
        return key

    def _clean_subject(self) -> None:
        try:
            self.subjects = parse_sequences(self.cleaned_data.get("subject", ""), subject=True)
        except SequenceError as exc:
            self.add_error("subject", str(exc))

    def _clean_extra_databases(self, cleaned) -> bool:
        """Set selected_databases: the database and the extra ones (spec v0.3 section 7)."""
        selected = [self.database]
        for key in cleaned.get("extra_databases") or []:
            database = get_database(key)
            if database is not None and database not in selected:
                selected.append(database)
        others = [db for db in selected if db.type != self.database.type]
        if others:
            self.add_error(
                "extra_databases",
                gettext("%(names)s: not a %(type)s database like %(first)s.")
                % {
                    "names": ", ".join(db.title for db in others),
                    "type": gettext(self.database.type),
                    "first": self.database.title,
                },
            )
            return False
        limit = settings.MAX_DATABASES_PER_SEARCH
        if len(selected) > limit:
            self.add_error(
                "extra_databases",
                gettext("Search at most %(count)d databases at a time.") % {"count": limit},
            )
            return False
        self.selected_databases = selected
        return True

    def clean(self):
        cleaned = super().clean()
        if self.is_subject_search:
            self._clean_subject()
            if self.parsed is None or self.subjects is None:
                return cleaned
            db_type = self.subjects.type
        elif (
            self.database is None or not self._clean_extra_databases(cleaned) or self.parsed is None
        ):
            return cleaned
        else:
            db_type = self.database.type
        query_type = self.parsed.type
        suitable = compatible_programs(query_type, db_type)
        program_name = cleaned.get("program") or suitable[0].name
        program = PROGRAMS[program_name]

        if program.query_type != query_type or program.db_type != db_type:
            names = " or ".join(p.name for p in suitable)
            if self.is_subject_search:
                text = gettext(
                    "%(program)s aligns a %(qtype)s query with %(dtype)s targets, but your "
                    "query is %(query)s and the targets are %(db)s. Use %(names)s instead."
                )
            else:
                text = gettext(
                    "%(program)s searches a %(qtype)s query against a %(dtype)s database, but "
                    "your query is %(query)s and the database is %(db)s. Use %(names)s instead."
                )
            message = text % {
                "program": program.name,
                "qtype": gettext(program.query_type),
                "dtype": gettext(program.db_type),
                "query": gettext(query_type),
                "db": gettext(db_type),
                "names": names,
            }
            self.add_error("program", message)
            return cleaned

        # Values for options the chosen program does not have are ignored (they may come
        # from inputs the page hid), rather than reported as errors.
        task = cleaned.get("task") or None
        if not program.has_task_choice or task not in {t.name for t in program.tasks}:
            task = None
        task_def = program.get_task(task)
        word_size = cleaned.get("word_size") if task_def.has_word_size else None
        matrix = (cleaned.get("matrix") or None) if program.has_matrix else None
        parameters = SearchParameters(
            program=program.name,
            task=task,
            evalue=cleaned.get("evalue"),
            max_target_seqs=cleaned.get("max_target_seqs"),
            word_size=word_size,
            matrix=matrix,
            preset=cleaned.get("preset") or settings.DEFAULT_PRESET,
            low_complexity=bool(cleaned.get("low_complexity")),
        )
        try:
            self.parameters = parameters.validate()
        except ParameterError as exc:
            field = "word_size" if "word size" in str(exc).lower() else None
            self.add_error(field, str(exc))
        cleaned["program"] = program.name
        return cleaned
