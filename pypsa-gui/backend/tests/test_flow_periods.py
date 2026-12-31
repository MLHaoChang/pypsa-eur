# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""What the readers of a per-period AC power flow are told (issue 43, PR 2): which part stands in which snapshot,
which periods have no result, and the notes that are stored with the flow."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.results import flow_periods, stored_flow
from services.solver.pf_stages import BY_PERIOD
from tests.test_ac_pf_stages import ring, run, two_lines
from tests.test_stored_flow_fields import NOTES

SLACK = {
    "bus": "a",
    "generator": "g",
    "max_mw": 0.1,
    "max_mvar": 2.0,
    "over_size": False,
}
PERIODS = [
    {"period": 2030, "refused": "Nothing delivers power.", "slacks": []},
    {"period": 2040, "refused": None, "slacks": [SLACK]},
]


def test_a_line_stands_only_from_its_build_year():
    n = two_lines()
    assert run(n)[0] == ("ok", "ok")
    stands = flow_periods.standing(n, "Line")
    assert stands.loc[2030].iloc[0].to_dict() == {"old": True, "new": False}
    assert stands.loc[2040].iloc[0].to_dict() == {"old": True, "new": True}
    assert flow_periods.standing(n, "Line", n.snapshots[1:]).index.equals(
        n.snapshots[1:]
    )


def test_a_line_whose_life_has_ended_does_not_stand():
    n = two_lines(old_lifetime=10.0)
    assert run(n)[0] == ("ok", "ok")
    assert flow_periods.standing(n, "Line").loc[2040].iloc[0].to_dict() == {
        "old": False,
        "new": True,
    }


def test_a_flow_that_did_not_run_per_period_has_every_part_standing():
    n = two_lines()  # no flow yet: nothing says it ran per period
    n.add("Bus", "later", v_nom=33.0, carrier="AC")
    n.add(
        "Line",
        "to_later",
        bus0="a",
        bus1="later",
        r=0.1,
        x=1.0,
        s_nom=60.0,
        build_year=2040,
        lifetime=40,
    )
    assert flow_periods.standing(n, "Line").to_numpy().all()
    assert flow_periods.buses_standing(n).to_numpy().all()


def test_the_mark_of_a_per_period_flow_counts_only_on_a_project_built_in_stages():
    from services.solver.pf_stages import BY_PERIOD

    flat = pypsa.Network()  # hours only, and a line that comes later
    flat.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    flat.add("Bus", ["a", "b"], v_nom=33.0)
    flat.add(
        "Line",
        "new",
        bus0="a",
        bus1="b",
        r=0.1,
        x=1.0,
        s_nom=60.0,
        build_year=2040,
        lifetime=40,
    )
    flat.meta[BY_PERIOD] = 1
    assert not flow_periods.by_period(flat)
    assert flow_periods.standing(flat, "Line").to_numpy().all()
    even = two_lines(periods=[2040])  # one period in which everything stands
    even.meta[BY_PERIOD] = 1
    assert (
        not flow_periods.by_period(even) and flow_periods.out_of_service(even) is None
    )


def test_a_bus_stands_where_the_flow_gave_it_a_voltage():
    n = ring([2030, 2040])
    n.add("Bus", "later", v_nom=110.0, carrier="AC")
    n.add(
        "Line",
        "to_later",
        bus0="a",
        bus1="later",
        r=1.0,
        x=8.0,
        s_nom=100.0,
        build_year=2040,
        lifetime=40,
    )
    assert run(n)[0] == ("ok", "ok")
    stands = flow_periods.buses_standing(n)
    assert not stands.loc[2030, "later"].any() and stands.loc[2040, "later"].all()
    assert (
        stands.to_numpy() == np.isfinite(n.buses_t.v_mag_pu[stands.columns].to_numpy())
    ).all()


def test_the_pages_are_told_what_does_not_stand_in_each_period():
    n = two_lines()
    assert flow_periods.out_of_service(n) is None  # no flow per period yet
    assert run(n)[0] == ("ok", "ok")
    assert flow_periods.out_of_service(n) == {"2030": {"Line": ["new"]}}
    n = ring([2030, 2040])
    assert run(n)[0] == ("ok", "ok")
    assert flow_periods.out_of_service(n) == {"2030": {"Line": ["ca", "join"]}}
    # what stood is the flow's record: a bus added afterwards changes nothing until the flow runs again
    n.add("Bus", "later", v_nom=110.0, carrier="AC")
    assert flow_periods.out_of_service(n) == {"2030": {"Line": ["ca", "join"]}}


def test_the_periods_without_a_whole_result_are_named():
    n = two_lines()
    assert run(n)[0] == ("ok", "ok")
    assert flow_periods.summary(n) == {
        "not_calculated": [],
        "unconverged": [],
        "over_size": [],
        "without": None,
    }
    assert (
        flow_periods.status(n, broken=False) == "pass"
        and flow_periods.status(n, broken=True) == "fail"
    )
    first, second = n.meta[BY_PERIOD]["periods"]
    first["refused"] = "Nothing delivers power."
    second.update(unconverged=1, first_unconverged="2030-01-01 00:00:00")
    second["slacks"][0]["over_size"] = True
    assert flow_periods.missing(n) == [
        {"period": 2030, "reason": "Nothing delivers power."}
    ]
    assert flow_periods.without(n) == "without 2030"
    assert flow_periods.not_calculated(n) == [
        "Period 2030 was not calculated: Nothing delivers power.",
        "Period 2040 did not converge in 1 of 1 snapshots, the first at 2030-01-01 00:00:00.",
    ]
    assert flow_periods.over_size(n) == [{"period": 2040, "generator": "g", "bus": "a"}]
    assert flow_periods.named([2030, 2040]) == "2030 and 2040"
    assert flow_periods.named([2030, 2040, 2050]) == "2030, 2040 and 2050"


@pytest.mark.parametrize("fault", ["refused", "unconverged", "over_size", "unreadable"])
def test_a_plan_with_a_period_that_has_no_whole_result_is_not_judged(fault):
    n = two_lines()
    assert run(n)[0] == ("ok", "ok")
    one = n.meta[BY_PERIOD]["periods"][0]
    if fault == "refused":
        one["refused"] = "Nothing delivers power."
    elif fault == "unconverged":
        one["unconverged"] = 1
    elif fault == "over_size":
        one["slacks"][0]["over_size"] = True
    else:
        n.meta[BY_PERIOD] = 1
        assert (
            flow_periods.without(n) == flow_periods.UNKNOWN
            and flow_periods.missing(n) is None
        )
    assert flow_periods.status(n, broken=False) == "not judged"
    assert (
        flow_periods.status(n, broken=True) == "fail"
    )  # a limit broken in a calculated period stays a failure


def test_the_record_holds_what_the_flow_found_per_period():
    from tests.test_ac_pf_stages import site_fed_by_a_link

    n = site_fed_by_a_link()
    status, log = run(n)
    assert status == ("ok", "ok"), log
    refused, solved = n.meta[BY_PERIOD]["periods"]
    assert (refused["period"], solved["period"], solved["refused"]) == (
        2030,
        2040,
        None,
    )
    assert (
        refused["refused"] and refused["slacks"] == [] and refused["unconverged"] == 0
    )
    assert flow_periods.without(n) == "without 2030"
    assert flow_periods.status(n, broken=False) == "not judged"


def test_the_notes_keep_the_periods_and_the_period_of_a_part():
    part = {"bus": "b", "buses": 2, "max_mw": 1.5, "period": 2040}
    stored = {**NOTES, "periods": PERIODS, "without_generator": [part]}
    assert stored_flow.notes(stored) == stored
    assert "periods" not in stored_flow.notes(NOTES)


@pytest.mark.parametrize(
    "periods",
    [
        "2030",
        [None],
        [{"period": None, "refused": None, "slacks": []}],
        [{"period": 2030, "refused": 7, "slacks": []}],
        [{"period": 2030, "refused": None}],
        [{"period": 2030, "refused": None, "slacks": [{"bus": "a"}]}],
        [{"period": 2030, "refused": None, "slacks": [{**SLACK, "max_mw": "much"}]}],
    ],
)
def test_periods_it_cannot_read_are_no_notes(periods):
    assert stored_flow.notes({**NOTES, "periods": periods}) is None


def test_a_part_with_a_period_it_cannot_read_is_no_notes():
    part = {"bus": "b", "buses": 2, "max_mw": 1.5, "period": None}
    assert stored_flow.notes({**NOTES, "without_generator": [part]}) is None


@pytest.mark.parametrize("hours", [1, 2, 24])
def test_standing_for_one_name_is_that_column_of_the_whole_table(hours):
    from tests.test_ac_pf_stages import PERIODS as STAGES
    from tests.test_ac_pf_stages import run, two_lines

    n = two_lines()
    assert run(n)[0][0] == "ok"
    steps = pd.MultiIndex.from_product([STAGES, range(hours)])
    whole = flow_periods.standing(n, "Line", steps)
    one = flow_periods.standing(n, "Line", steps, names=["new"])
    assert list(one.columns) == ["new"] and len(one) == hours * len(STAGES)
    assert one["new"].equals(whole["new"]) and not one["new"].all() and one["new"].any()
    bus = flow_periods.buses_standing(n, steps, names=["a"])
    assert list(bus.columns) == ["a"] and bus["a"].all()
