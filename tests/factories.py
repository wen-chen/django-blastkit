from pathlib import Path

from blastkit import jobs
from blastkit.databases import get_database
from blastkit.programs import SearchParameters
from blastkit.sequences import parse_sequences

DATA = Path(__file__).parent / "data"


def submit(program="blastn", db="nucl", query="query_nucl.fa", **params):
    text = (DATA / query).read_text() if query.endswith(".fa") else query
    parsed = parse_sequences(text)
    parameters = SearchParameters(program=program, **params)
    return jobs.submit(parsed, parameters, get_database(db))
