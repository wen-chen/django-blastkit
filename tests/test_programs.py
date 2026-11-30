import pytest

from blastkit.programs import (
    MATRICES,
    PRESETS,
    PROGRAMS,
    ParameterError,
    SearchParameters,
    compatible_programs,
    get_program,
    programs_metadata,
)


def build(**kwargs):
    return SearchParameters(**kwargs).validate().build_arguments()


def opt(args, name):
    """Value following -name in an argument list, or None."""
    return args[args.index(name) + 1] if name in args else None


class TestCompatibility:
    @pytest.mark.parametrize(
        ("query", "db", "expected"),
        [
            ("nucleotide", "nucleotide", ["blastn", "tblastx"]),
            ("nucleotide", "protein", ["blastx"]),
            ("protein", "protein", ["blastp"]),
            ("protein", "nucleotide", ["tblastn"]),
        ],
    )
    def test_compatible(self, query, db, expected):
        assert [p.name for p in compatible_programs(query, db)] == expected

    def test_none_means_any(self):
        assert len(compatible_programs(None, None)) == 5

    def test_unknown_program(self):
        with pytest.raises(ParameterError):
            get_program("rm")


class TestValidate:
    def test_defaults(self):
        params = SearchParameters(program="blastn").validate()
        assert params.task == "megablast"
        assert params.preset == "normal"
        assert params.low_complexity is True

    def test_blastp_default_low_complexity_off(self):
        assert SearchParameters(program="blastp").validate().low_complexity is False

    def test_evalue_must_be_a_choice(self):
        with pytest.raises(ParameterError, match="E-value"):
            SearchParameters(program="blastn", evalue=0.5).validate()

    def test_evalue_string_accepted(self):
        assert SearchParameters(program="blastn", evalue="1e-05").validate().evalue == 1e-5

    @pytest.mark.parametrize("value", ["abc", None])
    def test_evalue_invalid(self, value):
        with pytest.raises(ParameterError):
            SearchParameters(program="blastn", evalue=value).validate()

    def test_max_target_seqs_must_be_a_choice(self):
        with pytest.raises(ParameterError, match="Maximum number"):
            SearchParameters(program="blastn", max_target_seqs=7).validate()

    def test_max_target_seqs_invalid(self):
        with pytest.raises(ParameterError):
            SearchParameters(program="blastn", max_target_seqs="x").validate()

    def test_unknown_task(self):
        with pytest.raises(ParameterError, match="Unknown task"):
            SearchParameters(program="blastn", task="blastp").validate()

    def test_task_on_program_without_tasks(self):
        with pytest.raises(ParameterError, match="no task"):
            SearchParameters(program="blastx", task="blastx-fast").validate()

    def test_unknown_preset(self):
        with pytest.raises(ParameterError, match="preset"):
            SearchParameters(program="blastn", preset="fast").validate()

    @pytest.mark.parametrize(
        ("program", "task", "ok", "bad"),
        [
            ("blastn", "megablast", [11, 28, 64], [10, 65]),
            ("blastn", "dc-megablast", [11, 12], [10, 13, 28]),
            ("blastn", "blastn", [7, 64], [6, 65]),
            ("blastn", "blastn-short", [4, 16], [3, 17]),
            ("blastp", "blastp", [2, 7], [1, 8]),
            ("blastx", None, [2, 7], [1, 8]),
            ("tblastn", None, [2, 7], [1, 8]),
        ],
    )
    def test_word_size_ranges(self, program, task, ok, bad):
        for value in ok:
            params = SearchParameters(program=program, task=task, word_size=value).validate()
            assert params.word_size == value
        for value in bad:
            with pytest.raises(ParameterError, match="Word size"):
                SearchParameters(program=program, task=task, word_size=value).validate()

    def test_word_size_not_a_number(self):
        with pytest.raises(ParameterError, match="whole number"):
            SearchParameters(program="blastn", word_size="11; rm").validate()

    def test_word_size_not_for_tblastx(self):
        with pytest.raises(ParameterError, match="cannot be set"):
            SearchParameters(program="tblastx", word_size=3).validate()

    def test_empty_word_size_means_default(self):
        assert SearchParameters(program="blastn", word_size="").validate().word_size is None

    def test_matrix_whitelist(self):
        with pytest.raises(ParameterError, match="Unknown scoring matrix"):
            SearchParameters(program="blastp", matrix="BLOSUM99").validate()

    def test_matrix_not_for_blastn(self):
        with pytest.raises(ParameterError, match="cannot be set"):
            SearchParameters(program="blastn", matrix="BLOSUM62").validate()

    def test_round_trip_dict(self):
        params = SearchParameters(program="blastp", matrix="PAM30", preset="custom").validate()
        assert SearchParameters.from_dict({**params.to_dict(), "junk": 1}) == params


class TestBuildArguments:
    def test_blastn_normal(self):
        args = build(program="blastn", word_size=11)
        assert args == [
            "-task", "megablast", "-evalue", "0.001", "-max_target_seqs", "50",
            "-word_size", "11", "-reward", "2", "-penalty", "-3",
            "-gapopen", "5", "-gapextend", "2", "-dust", "yes",
        ]  # fmt: skip

    def test_near_match_preset_overrides_word_size(self):
        args = build(program="blastn", task="blastn", preset="near", word_size=11)
        assert opt(args, "-word_size") == "15"
        assert opt(args, "-reward") == "1"

    def test_distant_preset_word_size_outside_ui_range_still_applies(self):
        args = build(program="blastn", task="megablast", preset="distant")
        assert opt(args, "-word_size") == "9"

    @pytest.mark.parametrize("preset", ["near", "distant"])
    def test_dc_megablast_ignores_preset_word_size(self, preset):
        args = build(program="blastn", task="dc-megablast", preset=preset, word_size=12)
        assert opt(args, "-word_size") == "12"
        args = build(program="blastn", task="dc-megablast", preset=preset)
        assert "-word_size" not in args

    def test_custom_preset_adds_no_scoring(self):
        args = build(program="blastn", preset="custom")
        for name in ("-reward", "-penalty", "-gapopen", "-gapextend", "-word_size"):
            assert name not in args

    def test_protein_preset_fixes_matrix(self):
        args = build(program="blastp", preset="distant", matrix="PAM30")
        assert opt(args, "-matrix") == "BLOSUM45"
        assert opt(args, "-gapopen") == "14"

    def test_custom_protein_uses_user_matrix(self):
        args = build(program="blastp", preset="custom", matrix="PAM30")
        assert opt(args, "-matrix") == "PAM30"
        assert "-gapopen" not in args

    def test_tblastx_preset_has_no_gap_costs(self):
        args = build(program="tblastx", preset="near")
        assert opt(args, "-matrix") == "BLOSUM90"
        assert "-gapopen" not in args and "-gapextend" not in args
        assert "-task" not in args

    def test_low_complexity_option_per_program(self):
        assert opt(build(program="blastn", low_complexity=False), "-dust") == "no"
        assert opt(build(program="blastx", low_complexity=False), "-seg") == "no"
        assert opt(build(program="blastp", low_complexity=True), "-seg") == "yes"

    def test_evalue_formatting(self):
        assert opt(build(program="blastn", evalue=1e-100), "-evalue") == "1e-100"
        assert opt(build(program="blastn", evalue=10), "-evalue") == "10"

    @pytest.mark.parametrize("program", sorted(PROGRAMS))
    @pytest.mark.parametrize("preset", sorted(PRESETS))
    def test_every_program_and_preset_builds(self, program, preset):
        p = PROGRAMS[program]
        for task in p.tasks:
            args = build(program=program, task=task.name, preset=preset)
            assert all(isinstance(a, str) for a in args)
            assert not {"-query", "-db", "-out", "-outfmt", "-num_threads"} & set(args)


def test_metadata_is_serialisable():
    import json

    data = json.loads(json.dumps(programs_metadata()))
    assert data["programs"]["blastn"]["tasks"][0]["name"] == "megablast"
    assert data["presets"]["distant"]["fixes_matrix"] is True
    assert data["presets"]["custom"]["fixes_matrix"] is False


def test_matrix_list():
    assert "BLOSUM62" in MATRICES and len(MATRICES) == 8
