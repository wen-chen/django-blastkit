"""Generate the synthetic FASTA files used by the tests.

Run from the repository root:  python tests/data/make_data.py
The output is deterministic (fixed random seed) and committed to the repository.
"""

import random
from pathlib import Path

HERE = Path(__file__).parent
CODONS = {}
_bases = "TCAG"
_aas = "FFLLSSSSYY**CC*WLLLLPPPPHHQQRRRRIIIMTTTTNNKKSSRRVVVVAAAADDEEGGGG"
for i, a in enumerate(_bases):
    for j, b in enumerate(_bases):
        for k, c in enumerate(_bases):
            CODONS[a + b + c] = _aas[16 * i + 4 * j + k]
STOPS = [c for c, aa in CODONS.items() if aa == "*"]
SENSE = [c for c, aa in CODONS.items() if aa != "*"]


def wrap(seq, width=60):
    return "\n".join(seq[i : i + width] for i in range(0, len(seq), width))


def translate(seq):
    return "".join(CODONS[seq[i : i + 3]] for i in range(0, len(seq) - 2, 3))


def revcomp(seq):
    return seq[::-1].translate(str.maketrans("ACGT", "TGCA"))


def mutate(rng, seq, rate):
    return "".join(rng.choice("ACGT".replace(c, "")) if rng.random() < rate else c for c in seq)


def main():
    rng = random.Random(20261130)
    # Open reading frames without stop codons, so frame-1 translations are clean proteins.
    nucl = {
        f"seq{i:02d}": "ATG" + "".join(rng.choice(SENSE) for _ in range(rng.randint(150, 400)))
        for i in range(1, 31)
    }
    with open(HERE / "nucl.fa", "w") as f:
        for name, seq in nucl.items():
            f.write(f">{name} synthetic transcript {name}\n{wrap(seq)}\n")
    with open(HERE / "prot.fa", "w") as f:
        for name, seq in nucl.items():
            f.write(f">{name}_p synthetic protein {name}\n{wrap(translate(seq))}\n")
    # Duplicate IDs (like CRISPRlnc): cannot be built with -parse_seqids.
    with open(HERE / "dup.fa", "w") as f:
        for i, seq in enumerate(list(nucl.values())[:10]):
            label = "geneA" if i in (2, 5) else f"gene{i}"
            f.write(f">{label} {label}-Danio-rerio\n{wrap(seq)}\n")

    s3, s7, s12 = nucl["seq03"], nucl["seq07"], nucl["seq12"]
    with open(HERE / "query_nucl.fa", "w") as f:
        f.write(f">q_exact exact fragment of seq03\n{wrap(s3[30:330])}\n")
        f.write(
            f">q_mut fragment of seq07 with 5% mutations\n{wrap(mutate(rng, s7[60:460], 0.05))}\n"
        )
        f.write(f">q_rc reverse complement of seq12\n{wrap(revcomp(s12[0:300]))}\n")
        f.write(
            ">q_none random sequence without hits\n"
            f"{wrap(''.join(rng.choice('ACGT') for _ in range(200)))}\n"
        )
    with open(HERE / "query_prot.fa", "w") as f:
        f.write(f">p_exact protein fragment of seq03\n{wrap(translate(s3)[10:110])}\n")
    with open(HERE / "query_dup.fa", "w") as f:
        f.write(f">dq fragment of the second geneA\n{wrap(list(nucl.values())[5][0:250])}\n")


if __name__ == "__main__":
    main()
