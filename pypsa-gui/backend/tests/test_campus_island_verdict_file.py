"""The list of pickup blocks of a run's campus file that cannot be read is a gap, never an error."""

import pytest

from services import campus_island_verdict as V

HELD = "campus: {island: {pickup_blocks: {value: [%s]}}}"


@pytest.mark.parametrize(
    "raw",
    [
        (HELD % ("[" * 5_000 + "]" * 5_000)).encode(),
        (HELD % ("9" * 5_000)).encode(),
        (HELD % ("9" * 400)).encode(),
        HELD.encode() + b" # \xff",
    ],
    ids=["very deep", "5000 digits", "400 digits", "not UTF-8"],
)
def test_pickup_blocks_of_an_odd_campus_file_are_a_gap(tmp_path, raw):
    (tmp_path / V.cs.CAMPUS_YAML).write_bytes(raw)
    gaps = []
    assert V._pickup_blocks(tmp_path, gaps) is None
    assert gaps == [
        "the list of pickup blocks in the run's campus file is missing or cannot be read"
    ]


def test_the_pickup_blocks_are_counted(tmp_path):
    (tmp_path / V.cs.CAMPUS_YAML).write_text(HELD % "5.0, 5.0")
    gaps = []
    assert V._pickup_blocks(tmp_path, gaps) == 2 and not gaps
