# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Reactive compensation does not give a board a supply requirement."""

import pandapower as pp
import pandas as pd
from pandas.testing import assert_frame_equal

from gridspine.ingest.campus import build_campus
from gridspine.static import frequency as F
from gridspine.static import island_flow as IF
from gridspine.static import island_hours as IH
from tests.gridspine.test_campus import t
from tests.gridspine.test_campus_branch_years import (
    both_periods,
    island_spec,
    later_feeder,
)

HOURS = [(2030, 0), (2040, 0)]


def add_compensation(spec, bus, kind="statcom"):
    entry = {"name": "R_SUPPORT", "kind": kind, "bus": bus, "q_mvar": t(3.0)}
    if kind == "capacitor_bank":
        entry["steps"] = 2
    spec["campus"]["compensation"] = [entry]
    return spec


def period_rows(frame, period=2030):
    return frame.loc[frame["period"] == period].reset_index(drop=True)


def test_a_statcom_does_not_judge_the_unsupplied_board_in_the_static_study():
    spec = add_compensation(later_feeder(), "MV3")
    periods = both_periods()
    got = IH.island_static_study(build_campus(spec), periods, HOURS)
    original = IH.island_static_study(build_campus(island_spec()), periods, HOURS[:1])

    assert not got.flow.empty
    assert got.flow.groupby("period").viable.all().to_dict() == {
        2030: True,
        2040: True,
    }, got.flow[["period", "reason"]].to_dict("records")
    for name, _ in IH.TABLES:
        actual = period_rows(getattr(got, name))
        if name in ("sc", "unbalanced", "earth"):
            assert "MV3" in set(actual["bus"])
            actual = actual.loc[actual["bus"] != "MV3"].reset_index(drop=True)
        if name == "flow_branch":
            # The inactive cable still has a row, with no loading result.
            inactive_cable = actual["branch"] == "NEWC"
            assert actual.loc[inactive_cable, "kind"].tolist() == ["cable"]
            assert actual.loc[inactive_cable, "loading_pct"].isna().all()
            actual = actual.loc[~inactive_cable].reset_index(drop=True)
        if "assumed" in actual:
            # The dormant cable can add provenance, but no changes elsewhere.
            actual["assumed"] = actual["assumed"].map(
                lambda fields: "; ".join(
                    field
                    for field in fields.split("; ")
                    if not field.startswith("NEWC.")
                )
            )
        assert_frame_equal(
            actual,
            period_rows(getattr(original, name)),
            check_dtype=False,
            check_exact=True,
        )
    assert "MV3" not in set(period_rows(got.flow_bus)["bus"])
    assert "MV3" in set(period_rows(got.flow_bus, 2040)["bus"])


def test_a_statcom_does_not_refuse_the_frequency_study():
    spec = add_compensation(later_feeder(), "MV3")
    periods = both_periods()
    got = F.campus_frequency_study(build_campus(spec), periods, HOURS, t_end=3.0)
    original = F.campus_frequency_study(
        build_campus(island_spec()), periods, HOURS[:1], t_end=3.0
    )

    assert got.losses.groupby("period").i4_viable.all().to_dict() == {
        2030: True,
        2040: True,
    }
    assert_frame_equal(
        period_rows(got.losses),
        period_rows(original.losses),
        check_dtype=False,
        check_exact=True,
    )
    assert_frame_equal(
        period_rows(got.events),
        period_rows(original.events),
        check_dtype=False,
        check_exact=True,
    )


def test_a_statcom_does_not_hide_a_load_behind_the_later_feeder():
    spec = later_feeder("DC_LOAD")
    periods = both_periods()
    added = periods.loc[periods["unit_id"] == "DC_LOAD"].assign(
        unit_id="NEW1", p_mw=-2.0
    )
    periods = pd.concat([periods, added], ignore_index=True)
    original = IH.island_static_study(build_campus(spec), periods, HOURS)
    got = IH.island_static_study(
        build_campus(add_compensation(spec, "MV3")), periods, HOURS
    )

    assert got.flow.groupby("period").viable.all().to_dict() == {
        2030: False,
        2040: True,
    }
    assert (
        period_rows(got.flow)["reason"]
        .str.contains("NEWC (from 2040)", regex=False)
        .all()
    )
    assert_frame_equal(got.flow, original.flow, check_dtype=False, check_exact=True)


def open_feeder(spec):
    cable = spec["campus"]["cables"]["NEWC"]
    for key in ("build_year", "lifetime"):
        cable.pop(key, None)
    campus = build_campus(spec)
    line = campus.net.line.index[campus.net.line["name"] == "NEWC"][0]
    pp.create_switch(
        campus.net,
        int(campus.net.line.at[line, "from_bus"]),
        line,
        et="l",
        closed=False,
    )
    return campus


def test_a_battery_named_like_a_statcom_still_counts_behind_an_open_switch():
    spec = later_feeder("BESS1")
    battery = spec["campus"]["units"].pop("NEW1")
    # Keep a grid-following battery in service as an sgen even at zero dispatch.
    battery["island"] = {"control": "gfl_pq", "pf_rated": t(0.95)}
    spec["campus"]["units"]["STATCOM_BESS"] = battery
    periods = both_periods()
    added = periods.loc[periods["unit_id"] == "BESS1"].assign(unit_id="STATCOM_BESS")
    periods = pd.concat([periods, added], ignore_index=True)
    original = IH.island_static_study(open_feeder(spec), periods, HOURS[:1])
    got = IH.island_static_study(
        open_feeder(add_compensation(spec, "MV3")), periods, HOURS[:1]
    )

    assert len(got.flow) and not got.flow.viable.any()
    assert got.flow["reason"].str.contains("voltage out of band at MV3").all()
    assert_frame_equal(got.flow, original.flow, check_dtype=False, check_exact=True)


def test_a_supplied_statcom_keeps_the_existing_flow_and_bus_judgement():
    spec = island_spec()
    periods = both_periods()
    original = IH.island_static_study(build_campus(spec), periods, HOURS[:1])
    got = IH.island_static_study(
        build_campus(add_compensation(spec, "MV1")), periods, HOURS[:1]
    )

    assert original.flow.viable.all()
    for name in ("flow", "flow_units", "flow_bus", "flow_branch"):
        assert_frame_equal(
            getattr(got, name), getattr(original, name), check_exact=True
        )


def test_an_open_switch_leaves_a_statcom_only_board_out_of_voltage_judgement():
    spec = add_compensation(later_feeder(), "MV3")
    got = IH.island_static_study(open_feeder(spec), both_periods(), HOURS[:1])

    assert len(got.flow) and got.flow.viable.all()
    assert "MV3" not in set(got.flow_bus["bus"])


def test_a_capacitor_bank_does_not_make_an_unsupplied_board_need_voltage():
    spec = add_compensation(later_feeder(), "MV3", kind="capacitor_bank")
    got = IH.island_static_study(build_campus(spec), both_periods(), HOURS)

    assert got.flow.groupby("period").viable.all().to_dict() == {2030: True, 2040: True}
    assert "MV3" not in set(period_rows(got.flow_bus)["bus"])
    assert "MV3" in set(period_rows(got.flow_bus, 2040)["bus"])


def test_a_result_without_compensation_context_keeps_the_previous_judgement(
    monkeypatch,
):
    finish = IF._result

    def without_context(*args, **kwargs):
        kwargs.pop("statcom_names", None)
        return finish(*args, **kwargs)

    monkeypatch.setattr(IF, "_result", without_context)
    spec = add_compensation(later_feeder(), "MV3")
    got = IH.island_static_study(build_campus(spec), both_periods(), HOURS)

    assert got.flow.groupby("period").viable.all().to_dict() == {
        2030: False,
        2040: True,
    }
    assert (
        period_rows(got.flow)["reason"].str.contains("voltage out of band at MV3").all()
    )
    assert "MV3" in set(period_rows(got.flow_bus)["bus"])
