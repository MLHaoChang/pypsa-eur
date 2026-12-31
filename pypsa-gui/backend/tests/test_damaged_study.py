"""A stored reliability study can come from an imported project: the review and the grid readiness answer whatever its
report holds, and one that can't be read is never taken for one without a problem."""

import copy
import json

import pytest

from services import run_gates
from services.adequacy import grid_readiness as G
from services.adequacy.eh_review import review_latest, review_report
from services.adequacy.lole_verdict import STUDY_UNREADABLE
from tests.test_grid_readiness import PROFILE, _project, _rows, _study

ODD = [
    10**400,
    float("inf"),
    float("nan"),
    "\ud800",
    [],
    {},
    "",
    "x" * 200_000,
    -1,
    0,
    True,
    [1],
    ["a"],
    {"a": 1},
]
ODD += ["3", 5, [None], [[1]]]
HOLDERS = [
    ("pipeline",),
    ("sections",),
    ("sections", "certification"),
    ("sections", "certification", "payload"),
]
FIELDS = [
    "target_lole_h",
    "horizon_years",
    "lole_h_per_year",
    "lole_ci",
    "stages",
    "verdict",
    "draws",
    "batteries",
]
FIELDS += [
    "feeder_bound",
    "no_failure_data",
    "rare_outages",
    "critical_pocket_bound_h_per_year",
]
WHERE = [
    (),
    *HOLDERS,
    ("notes",),
    ("sections", "levers", "payload", "options"),
    ("sections", "frontier", "payload"),
]
WHERE += [("pipeline", "budget_solves"), ("sections", "fmea_top", "payload", "rows")]
WHERE += [("sections", "certification", "payload", field) for field in FIELDS]


def _record(where=(), value=None):
    record = _study(1.0, [0.0, 2.0], target=3.0)
    record.update(study="eh_study", status="done", network_revision=0)
    if where or value is not None:
        at, *path = record, "report", *where
        for key in path[:-1]:
            at = at.setdefault(key, {})
        at[path[-1]] = value
    return record


def _encodes(answer):
    json.dumps(answer, ensure_ascii=False, allow_nan=False, default=str).encode()


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    return _project(tmp_path_factory.mktemp("study"), "eh_datacenter")


def _lole(project, record):
    folder, network = project
    out = G.grid_readiness(
        folder, network, PROFILE, eh_study=record, study_edited=False
    )
    _encodes(out)
    return _rows(out)["lole"]


@pytest.mark.parametrize("where", WHERE, ids=lambda w: ".".join(("report", *w)))
def test_a_damaged_report_is_answered(project, where):
    raised = {}
    for value in ODD:
        for reader in (
            lambda record: review_latest({}, record),
            lambda record: _lole(project, record),
        ):
            try:
                _encodes(reader(copy.deepcopy(_record(where, value))))
            except Exception as exc:  # noqa: BLE001 - every kind of failure is listed
                raised.setdefault(repr(exc)[:80], []).append(repr(value)[:12])
    assert not raised, raised


@pytest.mark.parametrize("where", HOLDERS, ids=".".join)
@pytest.mark.parametrize("value", [5, "text", [1], True], ids=repr)
def test_an_unreadable_report_says_so_and_blocks_the_run(
    project, monkeypatch, where, value
):
    record = _record(where, value)
    out = review_report(record["report"], record)
    assert [(f["severity"], f["recommendation"]) for f in out["findings"]] == [
        ("high", STUDY_UNREADABLE)
    ]
    assert (
        out["next_steps"] == ["The stored study cannot be read"]
        and out["summary"]["verdict"] is None
    )
    monkeypatch.setattr(run_gates, "_eh_record", lambda env: record)
    assert run_gates._eh_review_blockers(None) == ["study_unreadable"]
    row = _lole(project, record)
    assert (row["verdict"], row["note"]) == ("unknown", STUDY_UNREADABLE)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("horizon_years", 10**400),
        ("lole_h_per_year", "x"),
        ("lole_ci", 5),
        ("lole_ci", [1]),
        ("lole_ci", [0, "x"]),
    ]
    + [("target_lole_h", [1]), ("verdict", "met"), ("verdict", [1])],
    ids=repr,
)
def test_a_result_that_no_study_gives_cannot_be_read(project, field, value):
    record = _record(("sections", "certification", "payload", field), value)
    assert [f["id"] for f in review_report(record["report"], record)["findings"]] == [
        "study_unreadable"
    ]
    row = _lole(project, record)
    assert (row["verdict"], row["note"]) == ("unknown", STUDY_UNREADABLE)


def test_a_study_that_reads_is_judged_by_its_result(project):
    record = _record()
    assert _lole(project, record)["verdict"] == "pass"
    assert "study_unreadable" not in [
        f["id"] for f in review_report(record["report"], record)["findings"]
    ]
