# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The outage check of a campus whose connection is normally open: no case is judged, since the check does not run
on the island load flow. Only ``pcc.tie_normally_open`` decides; a closed connection is checked as before.
"""

import json

import pandas as pd
import pytest
import yaml

from gridspine.drivers.campus_study import (
    CAMPUS_MANIFEST,
    CAMPUS_YAML,
    LF_PCC_CSV,
    OPEN_TIE_PLANNING,
    PLANNING_CSV,
    UNSTATED,
    load_run_campus,
    planning_campus,
)
from gridspine.ingest.contingency_list import read_contingency_list
from gridspine.static import planning_criteria
from tests.gridspine.test_campus_planning_strength import (  # noqa: F401 - the fixture
    _GHOST_CON,
    sized,
)

NO_SOLUTION = (
    "The load flow with the connection closed found no solution in period {}; the site does not run "
    "that way."
)
LEAD = ["period", "hour_kind", "contingency_id", "kind", "hour", "verdict"]


def set_open(run, value=True):
    spec = yaml.safe_load((run / CAMPUS_YAML).read_text())
    spec["campus"]["pcc"].update(
        tie_normally_open=value, p_connection_mw={"value": 60.0, "source": "assumed"}
    )
    (run / CAMPUS_YAML).write_text(yaml.safe_dump(spec, sort_keys=False))


def table_of(run):
    return pd.read_csv(run / PLANNING_CSV)


def unsolved(run, period):
    pcc = pd.read_csv(run / LF_PCC_CSV)
    pcc.loc[pcc["period"] == period, "converged"] = False
    pcc.to_csv(run / LF_PCC_CSV, index=False)


def test_no_case_of_an_open_connection_is_judged(sized, monkeypatch):  # noqa: F811
    before, closed = planning_campus(sized), table_of(sized)
    assert (
        before["failures"]
        and {"pass", "fail"} == set(closed["verdict"])
        and {"branch", "unit"} == set(closed["kind"])
    )
    set_open(sized)

    def never(*a, **k):
        raise AssertionError(
            "the screen ran on the load flow with the connection closed"
        )

    monkeypatch.setattr(planning_criteria, "screen_planning", never)
    s, t = planning_campus(sized), table_of(sized)
    # the same cases, listed without a result: no fail, no pass and no figure
    pd.testing.assert_frame_equal(t[LEAD[:-1]], closed[LEAD[:-1]])
    assert set(t["verdict"]) == {"not_judged"} and list(t.columns) == [*LEAD, "note"]
    assert set(t["note"]) == {f"Not judged: {OPEN_TIE_PLANNING}"}
    assert (s["verdict"], s["cases"], s["failures"], s["not_judged"]) == (
        "incomplete",
        len(t),
        0,
        len(t),
    )
    assert s["not_judged_reason"] == OPEN_TIE_PLANNING and UNSTATED not in s
    assert (s["not_converged"], s["unscreened"], s["excluded"], s["notes"]) == (
        [],
        [],
        [],
        [],
    )
    json.dumps(s)


def test_the_flag_alone_decides(sized):  # noqa: F811
    """The same campus file with the rating stated and the flag false reads as without the flag."""
    want, table = planning_campus(sized), (sized / PLANNING_CSV).read_bytes()
    set_open(sized, False)
    assert (
        planning_campus(sized) == want and (sized / PLANNING_CSV).read_bytes() == table
    )
    assert not {"not_judged", "not_judged_reason"} & set(want)


def test_an_imported_list_is_not_judged_and_keeps_what_it_left_out(sized):  # noqa: F811
    set_open(sized)
    listed = read_contingency_list(_GHOST_CON, load_run_campus(sized).net, fmt="con")
    s, t = (
        planning_campus(sized, contingencies=listed, source="tso.con"),
        table_of(sized),
    )
    assert set(t["contingency_id"]) == {"PV_OUT"} and set(t["verdict"]) == {
        "not_judged"
    }
    assert s["verdict"] == "incomplete" and s["not_judged"] == s["cases"] == len(t)
    assert s["excluded"] == ["GHOST"] and s["unmatched"][0]["contingency_id"] == "GHOST"
    assert s["source"] == "TSO list tso.con"


def test_a_load_flow_without_a_solution_is_no_fail_of_an_open_connection(sized):  # noqa: F811
    unsolved(sized, 2030)
    assert planning_campus(sized)["not_converged"] == ["period 2030"]
    set_open(sized)
    s = planning_campus(sized)
    assert (
        s["verdict"] == "incomplete" and s["not_converged"] == [] and s["failures"] == 0
    )
    assert s["notes"] == [NO_SOLUTION.format(2030)] and set(
        table_of(sized)["period"]
    ) == {2040}


@pytest.mark.parametrize("why", ["no solution", "empty list"])
def test_with_no_case_at_all_the_reason_is_still_there(sized, why):  # noqa: F811
    set_open(sized)
    if why == "no solution":
        unsolved(sized, 2030), unsolved(sized, 2040)
        s = planning_campus(sized)
        assert (
            s["notes"] == [NO_SOLUTION.format(p) for p in (2030, 2040)]
            and s["unscreened"] == []
        )
    else:
        s = planning_campus(
            sized,
            contingencies=pd.DataFrame(
                columns=["contingency_id", "kind", "element_ids", "order"]
            ),
        )
        assert s["unscreened"] and s["not_converged"] == []
    assert (s["verdict"], s["cases"], s["not_judged"]) == ("not_evaluated", 0, 0)
    assert s["not_judged_reason"] == OPEN_TIE_PLANNING


def test_the_open_connection_is_the_reason_beside_two_links_that_may_be_one(sized):  # noqa: F811
    set_open(sized)
    m = json.loads((sized / CAMPUS_MANIFEST).read_text())
    m[UNSTATED] = {"GRID-MV-1": ["a", "b"]}
    (sized / CAMPUS_MANIFEST).write_text(json.dumps(m))
    s = planning_campus(sized)
    assert set(table_of(sized)["note"]) == {f"Not judged: {OPEN_TIE_PLANNING}"}
    assert s["not_judged"] == s["cases"] and s["not_judged_reason"] == OPEN_TIE_PLANNING
    assert s[UNSTATED]["links"] == ["a", "b"]
