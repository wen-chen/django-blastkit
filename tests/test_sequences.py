import pytest

from blastkit.sequences import ParsedQueries, Query, SequenceError, detect_type, parse_sequences

NUC = "ACGTACGTACGTAGCTAGCTAGCATCGATCGA"
PROT = "MKTAYIAKQRQISFVKSHFSRQLEERLGLIEVQ"

LIMITS = {"max_queries": 3, "min_length": 10, "max_length": 100, "max_total": 150}


def parse(text, **kwargs):
    return parse_sequences(text, **{**LIMITS, **kwargs})


class TestRawInput:
    def test_raw_sequence_gets_default_id(self):
        result = parse(NUC)
        assert [q.id for q in result.queries] == ["Query_1"]
        assert result.queries[0].sequence == NUC
        assert result.type == "nucleotide"

    def test_raw_sequence_strips_digits_and_spaces(self):
        text = "1 acgtacgtac gtagctagct\n  61 agcatcgatc ga\n"
        assert (
            parse(text).queries[0].sequence
            == NUC.upper()[: len("ACGTACGTACGTAGCTAGCTAGCATCGATCGA")]
        )

    def test_lowercase_is_uppercased(self):
        assert parse(NUC.lower()).queries[0].sequence == NUC

    def test_empty_input(self):
        with pytest.raises(SequenceError, match="enter a query"):
            parse("   \n\n ")

    def test_crlf_line_endings(self):
        text = f">a desc\r\n{NUC[:16]}\r\n{NUC[16:]}\r\n"
        assert parse(text).queries[0].sequence == NUC


class TestFasta:
    def test_multiple_records(self):
        result = parse(f">a first one\n{NUC}\n>b\n{NUC}\n")
        assert [(q.id, q.description) for q in result.queries] == [("a", "first one"), ("b", "")]
        assert result.total_length == 2 * len(NUC)

    def test_sequence_lines_are_joined_and_whitespace_removed(self):
        text = f">a\n{NUC[:10]} {NUC[10:20]}\n  {NUC[20:]}  \n"
        assert parse(text).queries[0].sequence == NUC

    def test_text_before_first_header(self):
        with pytest.raises(SequenceError, match="Line 1"):
            parse(f"garbage\n>a\n{NUC}")

    def test_blank_lines_before_header_are_fine(self):
        assert parse(f"\n\n>a\n{NUC}").queries[0].id == "a"

    def test_empty_header_gets_default_id(self):
        assert parse(f">\n{NUC}").queries[0].id == "Query_1"

    def test_empty_record(self):
        with pytest.raises(SequenceError, match=r"Sequence 1 \(a\) is empty"):
            parse(f">a\n>b\n{NUC}")

    def test_control_characters_removed_from_header(self):
        assert parse(f">a\x07b desc\n{NUC}").queries[0].id == "ab"

    def test_gaps_removed(self):
        assert parse(f">a\n{NUC[:10]}---{NUC[10:]}").queries[0].sequence == NUC

    def test_protein_trailing_stop_removed(self):
        result = parse(f">p\n{PROT}*\n")
        assert result.type == "protein"
        assert result.queries[0].sequence == PROT

    def test_protein_internal_stop_allowed(self):
        assert parse(f">p\n{PROT[:10]}*{PROT[10:]}").queries[0].sequence.count("*") == 1


class TestValidation:
    def test_invalid_nucleotide_character(self):
        seq = NUC[:20] + "E" + NUC[20:]
        with pytest.raises(SequenceError, match=r"invalid character 'E' at position 21"):
            parse(seq)

    def test_invalid_protein_character_names_sequence(self):
        with pytest.raises(SequenceError, match=r"Sequence 2 \(b\).*'1'"):
            parse(f">a\n{PROT}\n>b\n{PROT[:5]}1{PROT[5:]}")

    def test_iupac_ambiguity_codes_allowed(self):
        seq = NUC * 2 + "RYSWKMBDHV"[:6]
        result = parse(seq)
        assert result.type == "nucleotide"
        assert result.queries[0].sequence.endswith("RYSWKM")

    def test_uracil_allowed(self):
        assert parse(NUC.replace("T", "U")).type == "nucleotide"

    def test_mixed_types_rejected(self):
        with pytest.raises(SequenceError, match="same type"):
            parse(f">a\n{NUC}\n>b\n{PROT}")

    def test_too_many_sequences(self):
        text = "".join(f">s{i}\n{NUC}\n" for i in range(4))
        with pytest.raises(SequenceError, match=r"Too many sequences \(4\)"):
            parse(text)

    def test_too_short(self):
        with pytest.raises(SequenceError, match="too short"):
            parse("ACGTACG")

    def test_too_long(self):
        with pytest.raises(SequenceError, match="too long"):
            parse("ACGT" * 30)

    def test_total_too_long(self):
        text = "".join(f">s{i}\n{'ACGT' * 20}\n" for i in range(2))
        with pytest.raises(SequenceError, match="total sequence length"):
            parse(text, max_total=100)

    def test_huge_input_rejected_early(self):
        with pytest.raises(SequenceError, match="too large"):
            parse("A" * 100_300, max_total=100)

    def test_defaults_come_from_settings(self, blastkit_settings):
        blastkit_settings(MAX_QUERIES=1)
        with pytest.raises(SequenceError, match="maximum is 1"):
            parse_sequences(f">a\n{NUC}\n>b\n{NUC}")


class TestDuplicates:
    def test_duplicate_ids_renamed(self):
        result = parse(f">a\n{NUC}\n>a\n{NUC}\n>a\n{NUC}")
        assert [q.id for q in result.queries] == ["a", "a_2", "a_3"]
        assert result.renamed == [("a", "a_2"), ("a", "a_3")]

    def test_rename_avoids_existing_ids(self):
        result = parse(f">a\n{NUC}\n>a\n{NUC}\n>a_2\n{NUC}")
        assert [q.id for q in result.queries] == ["a", "a_3", "a_2"]


class TestDetectType:
    @pytest.mark.parametrize(
        ("seq", "expected"),
        [
            (NUC, "nucleotide"),
            ("ACGTN" * 10, "nucleotide"),
            (PROT, "protein"),
            ("ACGT" * 9 + "RYKM", "protein"),  # exactly 90% core letters -> protein
            ("ACGT" * 10 + "R", "nucleotide"),
            ("", "nucleotide"),
        ],
    )
    def test_detect(self, seq, expected):
        assert detect_type(seq) == expected


def test_to_fasta_wraps():
    parsed = ParsedQueries(queries=[Query("a", "desc", "A" * 130)], type="nucleotide")
    assert parsed.to_fasta() == ">a desc\n" + "A" * 60 + "\n" + "A" * 60 + "\n" + "A" * 10 + "\n"
