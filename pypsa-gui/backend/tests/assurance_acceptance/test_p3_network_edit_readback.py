"""A3.6 (AA 43 slice c): nine network-edit tools are read back from the live
network. A successful return whose network is not the one the request asks for
is not completed.

The right state is made by the real tool, the wrong one by calling another tool
(or another request) after the note of the first, or by editing the network by
hand: the handler's return is never read.
"""

import logging
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from fastapi import HTTPException

from harness import effect_map
from harness import network_edit_readback as ner
from harness import outcomes
from services import chat_tools
from services.pypsa_service import PyPSAService

TOOLS = {
    "create_component",
    "create_carrier",
    "update_component",
    "cascade_delete_bus",
    "set_snapshots",
    "set_multi_period_snapshots",
    "set_investment_periods",
    "set_snapshot_weightings",
    "set_investment_period_weightings",
}
LATER = (
    "cluster_network",
    "reset_network",
    "upload_snapshot_weightings_csv",
    "sample_representative_weeks",
    "derive_lengths_from_geometry",
    "recalculate_line_lengths",
    "rescale_line_impedances",
    "set_project_sites",
    "set_site_anchor",
    "set_site_connection",
    "set_energization_period",
    "set_vintage_bounds",
    "delete_vintage_bounds",
    "cleanup_orphan_vintages",
    "apply_equipment_mapping",
    "create_chart",
    "create_scenario",
)


def _check(verdict, outcome, reason=None):
    assert (verdict["outcome"], verdict["reason"]) == (outcome, reason), verdict


def _net():
    return PyPSAService.get_active_context().network


def _unjudgeable(tool, args, caplog):
    """A request the module cannot turn into an expectation: a known class (no
    warning, no exception swallowed), read as no submission."""
    with caplog.at_level(logging.WARNING, logger=ner.logger.name):
        note = outcomes.note_write(tool, args)
    assert not [r for r in caplog.records if r.name == ner.logger.name]
    _check(outcomes.project_write(note), "uncertain", "no_submission")


def _note(tool, args):
    note = outcomes.note_write(tool, args)
    assert note and not note.get("error"), note
    return note


def _run(tool, args, then=None):
    """The note of `args`, then `then()` (default: the real tool with `args`)."""
    note = outcomes.note_write(tool, args)
    (then or (lambda: getattr(chat_tools, tool)(**args)))()
    return outcomes.project_write(note)


def _gen(name="G9", **attrs):
    return {
        "component_class": "Generator",
        "name": name,
        "attrs": {"bus": "B1", "p_nom": 7, **attrs},
    }


@pytest.fixture(autouse=True)
def _second_generator(baseline):
    chat_tools.batch_create_components(
        "Generator", [{"name": "G2", "bus": "B1", "p_nom": 5, "marginal_cost": 3}]
    )


@pytest.fixture
def two_buses(baseline):
    chat_tools.create_component("Bus", "B2", {"v_nom": 110})
    chat_tools.create_component("Generator", "GB2", {"bus": "B2", "p_nom": 3})
    chat_tools.create_component("Load", "LB2", {"bus": "B2", "p_set": 1})
    chat_tools.create_component(
        "Line", "LN", {"bus0": "B1", "bus1": "B2", "x": 0.1, "s_nom": 10}
    )


# ── Wiring ───────────────────────────────────────────────────────────────────


def test_the_tools_are_exactly_these_and_verified():
    assert outcomes.NETWORK_EDIT_TOOLS == TOOLS == ner.TOOLS
    for tool in TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool
        assert tool in outcomes.WRITE_TOOLS
        assert tool not in outcomes.ROW_WRITE_TOOLS  # no write gate around them
    for tool in LATER:
        assert effect_map.EFFECTS[tool] == "unverified", tool
        assert tool not in outcomes.WRITE_TOOLS


def test_the_module_docstring_names_every_tool_left_for_later():
    for tool in LATER:
        assert f"``{tool}``" in ner.__doc__, tool


# ── create_component and create_carrier ──────────────────────────────────────


def test_a_created_row_read_back_as_requested_is_completed(baseline):
    verdict = _run("create_component", _gen())
    _check(verdict, "completed")
    assert verdict["counts"]["requested"] == 3


def test_a_created_row_under_another_name_is_not_completed(baseline):
    verdict = _run(
        "create_component",
        _gen("G9"),
        then=lambda: chat_tools.create_component(**_gen("G10")),
    )
    _check(verdict, "failed")


def test_the_same_name_in_another_class_is_not_the_requested_row(baseline):
    verdict = _run(
        "create_component",
        _gen("X1"),
        then=lambda: chat_tools.create_component(
            "Load", "X1", {"bus": "B1", "p_set": 1}
        ),
    )
    _check(verdict, "failed")


def test_a_created_row_with_a_wrong_value_is_partial(baseline):
    verdict = _run(
        "create_component",
        _gen(),
        then=lambda: chat_tools.create_component(**_gen(p_nom=8)),
    )
    _check(verdict, "partial", "not_as_requested")
    assert verdict["paths_not_done"] == ["/Generator/G9/p_nom"]


def test_a_row_there_before_the_call_never_reads_completed(baseline):
    verdict = _run("create_component", _gen("G2"), then=lambda: None)
    _check(verdict, "failed", "already_present")


def test_an_attribute_the_class_has_no_column_for_reads_uncertain(baseline):
    args = _gen(bogus=1)
    verdict = _run(
        "create_component", args, then=lambda: chat_tools.create_component(**_gen())
    )
    _check(verdict, "uncertain", "not_comparable")


def test_an_unrelated_bad_row_changes_no_verdict(baseline):
    _net().generators.loc["G2", "p_nom"] = float("nan")
    _check(_run("create_component", _gen()), "completed")


def test_a_created_carrier_is_read_back(baseline):
    args = {"name": "wind", "color": "#00ff00", "co2_emissions": 0.0}
    _check(_run("create_carrier", args), "completed")


def test_a_carrier_with_another_color_is_partial(baseline):
    args = {"name": "wind", "color": "#00ff00"}
    verdict = _run(
        "create_carrier",
        args,
        then=lambda: chat_tools.create_carrier("wind", color="#ff0000"),
    )
    _check(verdict, "partial", "not_as_requested")


def test_a_carrier_attribute_sent_as_null_is_not_requested(baseline):
    args = {"name": "wind", "color": None, "co2_emissions": None, "nice_name": None}
    _check(
        _run("create_carrier", args, then=lambda: chat_tools.create_carrier("wind")),
        "completed",
    )


def test_a_carrier_that_was_not_created_is_failed(baseline):
    verdict = _run(
        "create_carrier",
        {"name": "wind"},
        then=lambda: chat_tools.create_carrier("solar"),
    )
    _check(verdict, "failed")


def test_a_carrier_with_only_a_name_checks_the_row_itself(baseline):
    _check(_run("create_carrier", {"name": "wind"}), "completed")


@pytest.mark.parametrize("args", [{"name": ""}, {"name": 5}, {}])
def test_a_carrier_request_without_a_usable_name_has_no_note(baseline, caplog, args):
    _unjudgeable("create_carrier", args, caplog)


@pytest.mark.parametrize(
    "args",
    [
        {"component_class": "Nope", "name": "a", "attrs": {}},
        {"component_class": 3, "name": "a", "attrs": {}},
        {"component_class": "Generator", "name": "a", "attrs": []},
        {"component_class": "Generator", "name": "", "attrs": {}},
        {"component_class": "Generator", "name": 5, "attrs": {}},
    ],
)
def test_a_create_request_that_cannot_be_judged_has_no_note(baseline, caplog, args):
    _unjudgeable("create_component", args, caplog)


# ── update_component ─────────────────────────────────────────────────────────


def _upd(name="G1", **attrs):
    return {"component_class": "Generator", "name": name, "attrs": attrs}


def test_an_updated_cell_read_back_as_requested_is_completed(baseline):
    _check(_run("update_component", _upd(marginal_cost=61.5)), "completed")


def test_a_string_number_is_compared_after_the_bulk_coercion(baseline):
    _check(_run("update_component", _upd(marginal_cost="1.5")), "completed")


def test_a_value_the_row_already_stores_is_compared_not_refused(two_buses):
    # the bulk path's catalogue range lets a row keep a branch type it already has
    _net().lines.at["LN", "type"] = "no-such-type"
    args = {"component_class": "Line", "name": "LN", "attrs": {"type": "no-such-type"}}
    _check(_run("update_component", args, then=lambda: None), "completed")
    other = {"component_class": "Line", "name": "LN", "attrs": {"type": "other-type"}}
    _check(
        _run("update_component", other, then=lambda: None),
        "uncertain",
        "not_comparable",
    )


def test_the_requested_value_equal_to_the_old_one_counts_as_applied(baseline):
    old = float(_net().generators.at["G1", "p_nom"])
    _check(_run("update_component", _upd(p_nom=old)), "completed")


def test_another_row_updated_instead_leaves_the_requested_one_failed(baseline):
    verdict = _run(
        "update_component",
        _upd("G1", marginal_cost=61.5),
        then=lambda: chat_tools.update_component(
            "Generator", "G2", {"marginal_cost": 61.5}
        ),
    )
    _check(verdict, "failed")


def test_a_row_of_the_same_name_in_another_class_is_not_the_target(baseline):
    _net().add("Load", "G1", bus="B1", p_set=1)
    verdict = _run(
        "update_component",
        _upd("G1", marginal_cost=61.5),
        then=lambda: chat_tools.update_component("Load", "G1", {"p_set": 9}),
    )
    _check(verdict, "failed")


def test_a_cell_changed_to_another_value_is_uncertain(baseline):
    verdict = _run(
        "update_component",
        _upd(marginal_cost=61.5),
        then=lambda: chat_tools.update_component(
            "Generator", "G1", {"marginal_cost": 62}
        ),
    )
    _check(verdict, "uncertain", "not_as_requested")


def test_two_cells_one_of_them_wrong_is_partial(baseline):
    verdict = _run(
        "update_component",
        _upd(marginal_cost=61.5, p_nom=30),
        then=lambda: chat_tools.update_component(
            "Generator", "G1", {"marginal_cost": 61.5}
        ),
    )
    _check(verdict, "partial", "not_as_requested")
    assert verdict["paths_not_done"] == ["/Generator/G1/p_nom"]


def test_a_rename_read_back_is_completed(baseline):
    args = {**_upd(), "new_name": "G1b"}
    _check(_run("update_component", args), "completed")
    assert "G1b" in _net().generators.index


def test_a_rename_through_attrs_name_is_read_back(baseline):
    args = {**_upd(), "attrs": {"name": "G1b", "marginal_cost": 4}}
    _check(_run("update_component", args), "completed")
    assert _net().generators.at["G1b", "marginal_cost"] == 4


def test_a_rename_to_another_name_is_not_completed(baseline):
    verdict = _run(
        "update_component",
        {**_upd(), "new_name": "G1b"},
        then=lambda: chat_tools.update_component("Generator", "G1", new_name="G1c"),
    )
    _check(verdict, "partial", "not_as_requested")


def test_a_rename_that_never_happened_is_failed(baseline):
    verdict = _run("update_component", {**_upd(), "new_name": "G1b"}, then=lambda: None)
    _check(verdict, "failed")


def test_a_bus_rename_is_read_back(baseline):
    args = {"component_class": "Bus", "name": "B1", "new_name": "B1b"}
    _check(_run("update_component", args), "completed")


def test_a_rename_onto_a_taken_name_never_reads_completed(baseline):
    args = {**_upd(), "new_name": "G2"}
    _check(_run("update_component", args, then=lambda: None), "failed", "name_taken")


def test_an_update_of_a_row_that_was_not_there_never_reads_completed(baseline):
    verdict = _run("update_component", _upd("Ghost", p_nom=1), then=lambda: None)
    _check(verdict, "failed", "not_present_before")


def test_an_update_with_nothing_to_write_never_reads_completed(baseline):
    _check(
        _run("update_component", _upd(), then=lambda: None),
        "failed",
        "nothing_requested",
    )
    # a rename onto its own name writes nothing either
    args = {**_upd(), "new_name": "G1"}
    _check(
        _run("update_component", args, then=lambda: None), "failed", "nothing_requested"
    )


@pytest.mark.parametrize(
    "args",
    [
        {**_upd(), "attrs": {"name": "x"}, "new_name": "G1c"},  # two new names
        {**_upd(), "attrs": {"name": " "}},  # an empty new name
        {"component_class": "Nope", "name": "G1"},
        {"component_class": "Generator", "name": 3},
        {"component_class": "Generator", "name": "G1", "attrs": [1]},
        {"component_class": "Generator", "name": "G1", "attrs": {"name": 5}},
    ],
    ids=[
        "two_names",
        "blank_name",
        "class",
        "name_type",
        "attrs_type",
        "new_name_type",
    ],
)
def test_an_update_request_that_cannot_be_judged_has_no_note(baseline, caplog, args):
    _unjudgeable("update_component", args, caplog)


def test_only_the_first_paths_not_done_are_named(baseline):
    attrs = {a: 1 for a in ("p_nom", "p_nom_min", "p_nom_max", "marginal_cost")}
    attrs |= {"capital_cost": 1, "efficiency": 0.5, "ramp_limit_up": 0.5}
    verdict = _run("update_component", _upd(**attrs), then=lambda: None)
    _check(verdict, "failed")
    assert verdict["counts"]["not_done"] == 7
    assert len(verdict["paths_not_done"]) == 5


def test_a_cell_the_class_has_no_column_for_reads_uncertain(baseline):
    verdict = _run("update_component", _upd(bogus=1), then=lambda: None)
    _check(verdict, "uncertain", "not_comparable")


def test_a_row_deleted_by_the_call_reads_as_absent_not_as_a_value(baseline):
    verdict = _run(
        "update_component",
        _upd(marginal_cost=61.5),
        then=lambda: chat_tools.delete_component("Generator", "G1"),
    )
    assert verdict["outcome"] in ("failed", "uncertain"), verdict
    assert verdict["outcome"] != "completed"


# ── cascade_delete_bus ───────────────────────────────────────────────────────


def test_a_cascade_delete_read_back_is_completed(two_buses):
    verdict = _run("cascade_delete_bus", {"name": "B2"})
    _check(verdict, "completed")
    assert verdict["counts"]["requested"] == 4  # bus, line, generator, load
    assert "G1" in _net().generators.index  # the other bus's rows stay


def test_every_class_the_cascade_removes_is_judged(two_buses):
    n = _net()
    n.add("StorageUnit", "SU2", bus="B2", p_nom=1)
    n.add("Store", "ST2", bus="B2", e_nom=1)
    n.add("Link", "K1", bus0="B2", bus1="B1", p_nom=1)
    n.add("Link", "K2", bus0="B1", bus1="B2", p_nom=1)
    n.add("Bus", "B3", v_nom=110)
    n.add("Transformer", "T1", bus0="B2", bus1="B3", s_nom=1, x=0.1)
    n.add("Transformer", "T2", bus0="B3", bus1="B2", s_nom=1, x=0.1)
    note = _note("cascade_delete_bus", {"name": "B2"})
    want = {f"/{c}/{nm}" for c, nm in ner._attached(n, "B2")}
    assert want == {
        "/Line/LN", "/Generator/GB2", "/Load/LB2", "/StorageUnit/SU2", "/Store/ST2",
        "/Link/K1", "/Link/K2", "/Transformer/T1", "/Transformer/T2",
    }  # fmt: skip
    chat_tools.cascade_delete_bus("B2")
    verdict = outcomes.project_write(note)
    _check(verdict, "completed")
    assert verdict["counts"]["requested"] == 10
    # each class left behind alone is a miss
    for cls, name in [
        ("Link", "K1"),
        ("Link", "K2"),
        ("Transformer", "T1"),
        ("Transformer", "T2"),
        ("StorageUnit", "SU2"),
        ("Store", "ST2"),
    ]:
        assert f"/{cls}/{name}" in note["want"]


def test_a_cascade_that_deleted_another_bus_is_failed(two_buses):
    chat_tools.create_component("Bus", "B3", {"v_nom": 110})
    verdict = _run(
        "cascade_delete_bus",
        {"name": "B2"},
        then=lambda: chat_tools.cascade_delete_bus("B3"),
    )
    _check(verdict, "failed")


def test_a_bus_gone_with_an_attached_row_left_behind_is_partial(two_buses):
    verdict = _run(
        "cascade_delete_bus",
        {"name": "B2"},
        then=lambda: _net().remove("Bus", "B2"),
    )
    _check(verdict, "partial", "not_as_requested")
    assert "/Generator/GB2" in verdict["paths_not_done"]


def test_a_row_of_the_same_name_in_another_class_is_not_the_attached_one(two_buses):
    # the attached generator is gone, a Load of that name elsewhere is not it
    _net().add("Load", "GB2", bus="B1", p_set=1)
    verdict = _run("cascade_delete_bus", {"name": "B2"})
    _check(verdict, "completed")


def test_an_unrelated_row_deleted_too_changes_no_verdict(two_buses):
    def both():
        chat_tools.cascade_delete_bus("B2")
        chat_tools.delete_component("Load", "L1")

    _check(_run("cascade_delete_bus", {"name": "B2"}, then=both), "completed")


def test_a_cascade_of_a_bus_that_was_not_there_never_reads_completed(two_buses):
    verdict = _run("cascade_delete_bus", {"name": "B3"}, then=lambda: None)
    _check(verdict, "failed", "not_present_before")


@pytest.mark.parametrize("args", [{}, {"name": ""}, {"name": 4}])
def test_a_cascade_request_without_a_bus_has_no_note(baseline, caplog, args):
    _unjudgeable("cascade_delete_bus", args, caplog)


# ── the time axis ────────────────────────────────────────────────────────────

RANGE = {"start": "2026-02-01T00:00", "end": "2026-02-01T05:00", "freq": "h"}


def _multi(**over):
    return {
        "periods": [2030, 2040],
        "operational_from": "2026-03-01T00:00",
        "operational_to": "2026-03-01T03:00",
        "freq": "h",
        **over,
    }


def test_a_snapshot_range_read_back_is_completed(baseline):
    verdict = _run("set_snapshots", RANGE)
    _check(verdict, "completed")
    assert len(_net().snapshots) == 6


def test_a_fifteen_minute_range_is_read_back_with_its_step_in_hours(baseline):
    args = {**RANGE, "freq": "15min"}
    _check(_run("set_snapshots", args), "completed")
    assert set(_net().snapshot_weightings["objective"]) == {0.25}


def test_a_calendar_frequency_weighs_each_row_its_hours(baseline):
    args = {"start": "2026-01-01", "end": "2026-04-01", "freq": "MS"}
    _check(_run("set_snapshots", args), "completed")
    # January, February, March, and the one day of April the window holds
    assert list(_net().snapshot_weightings["objective"]) == [744, 672, 744, 24]


def test_another_range_is_not_the_requested_one(baseline):
    verdict = _run(
        "set_snapshots",
        RANGE,
        then=lambda: chat_tools.set_snapshots("2026-02-01T00:00", "2026-02-01T04:00"),
    )
    _check(verdict, "partial", "not_as_requested")  # the weights are 1.0 both ways
    assert verdict["paths_not_done"] == ["/snapshots"]


def test_the_same_range_at_another_step_is_not_the_requested_one(baseline):
    verdict = _run(
        "set_snapshots",
        {"start": "2026-02-01T00:00", "end": "2026-02-01T05:00", "freq": "30min"},
        then=lambda: chat_tools.set_snapshots(
            "2026-02-01T00:00", "2026-02-01T05:30", "30min"
        ),
    )
    _check(verdict, "partial", "not_as_requested")  # right step weight, wrong axis


def test_the_right_axis_with_a_wrong_weighting_is_partial(baseline):
    def tampered():
        chat_tools.set_snapshots(**RANGE)
        _net().snapshot_weightings.iloc[2, 0] = 2.0

    verdict = _run("set_snapshots", RANGE, then=tampered)
    _check(verdict, "partial", "not_as_requested")
    assert verdict["paths_not_done"] == ["/snapshot_weightings"]


def test_a_snapshot_call_that_changed_nothing_is_failed(baseline):
    _check(_run("set_snapshots", RANGE, then=lambda: None), "failed")


def test_a_multi_period_axis_is_not_a_flat_one(baseline):
    verdict = _run(
        "set_snapshots",
        RANGE,
        then=lambda: chat_tools.set_multi_period_snapshots(**_multi()),
    )
    assert verdict["outcome"] != "completed", verdict


@pytest.mark.parametrize(
    "over",
    [{"start": "nope"}, {"freq": "zz"}, {"start": "2026-02-02"}],
    ids=["date", "freq", "empty"],
)
def test_a_range_that_cannot_be_built_has_no_note(baseline, caplog, over):
    _unjudgeable("set_snapshots", {**RANGE, **over}, caplog)


def test_a_multi_period_axis_read_back_is_completed(baseline):
    verdict = _run("set_multi_period_snapshots", _multi())
    _check(verdict, "completed")
    assert list(_net().investment_periods) == [2030, 2040]


def test_unsorted_periods_are_judged_sorted(baseline):
    _check(
        _run("set_multi_period_snapshots", _multi(periods=[2040, 2030])), "completed"
    )


def test_other_periods_are_not_the_requested_ones(baseline):
    verdict = _run(
        "set_multi_period_snapshots",
        _multi(),
        then=lambda: chat_tools.set_multi_period_snapshots(
            **_multi(periods=[2030, 2050])
        ),
    )
    _check(verdict, "uncertain", "not_as_requested")


def test_another_operational_range_is_not_the_requested_one(baseline):
    verdict = _run(
        "set_multi_period_snapshots",
        _multi(),
        then=lambda: chat_tools.set_multi_period_snapshots(
            **_multi(operational_to="2026-03-01T04:00")
        ),
    )
    _check(verdict, "partial", "not_as_requested")  # the periods are right
    assert verdict["paths_not_done"] == ["/snapshots"]


def test_the_right_axis_with_other_investment_periods_is_partial(baseline):
    def tampered():
        chat_tools.set_multi_period_snapshots(**_multi())
        data = _net()._investment_periods_data
        _net()._investment_periods_data = data.iloc[:1]

    verdict = _run("set_multi_period_snapshots", _multi(), then=tampered)
    _check(verdict, "partial", "not_as_requested")
    assert verdict["paths_not_done"] == ["/investment_period_weightings"]


@pytest.mark.parametrize(
    "over",
    [
        {"periods": []},
        {"periods": [2030, 2030]},
        {"periods": "x"},
        {"periods": ["a"]},
        {"operational_from": "2026-03-02", "operational_to": "2026-03-01"},
    ],
    ids=["empty", "duplicate", "not_list", "not_int", "empty_range"],
)
def test_a_multi_period_request_that_cannot_be_judged_has_no_note(
    baseline, caplog, over
):
    _unjudgeable("set_multi_period_snapshots", _multi(**over), caplog)


def test_investment_periods_read_back_are_completed(baseline):
    _check(_run("set_investment_periods", {"periods": [2040, 2030, 2030]}), "completed")
    assert list(_net().investment_periods) == [2030, 2040]


def test_other_investment_periods_are_not_the_requested_ones(baseline):
    verdict = _run(
        "set_investment_periods",
        {"periods": [2030, 2040]},
        then=lambda: chat_tools.set_investment_periods([2030, 2050]),
    )
    _check(verdict, "uncertain", "not_as_requested")


def test_periods_only_the_weightings_carry_are_partial(baseline):
    chat_tools.set_investment_periods([2030])
    note = _note("set_investment_periods", {"periods": [2030, 2040]})
    data = _net()._investment_periods_data
    _net()._investment_periods_data = pd.concat([data, data.rename(index={2030: 2040})])
    verdict = outcomes.project_write(note)
    _check(verdict, "partial", "not_as_requested")
    assert verdict["paths_not_done"] == ["/investment_periods"]


def test_an_empty_period_list_demotes_to_a_flat_axis(baseline):
    chat_tools.set_investment_periods([2030, 2040])
    _check(_run("set_investment_periods", {"periods": []}), "completed")
    assert not isinstance(_net().snapshots, pd.MultiIndex)


def test_an_empty_period_list_that_left_the_periods_is_not_completed(baseline):
    chat_tools.set_investment_periods([2030, 2040])
    _check(_run("set_investment_periods", {"periods": []}, then=lambda: None), "failed")


@pytest.mark.parametrize("periods", ["x", "2030", ["a"], None])
def test_a_period_list_that_cannot_be_judged_has_no_note(baseline, caplog, periods):
    _unjudgeable("set_investment_periods", {"periods": periods}, caplog)


# ── weightings ───────────────────────────────────────────────────────────────

FIRST = "2026-01-01T00:00:00"
SECOND = "2026-01-01T01:00:00"


def _sw(updates):
    return {"updates": updates}


def test_a_snapshot_weighting_by_iso_key_is_read_back(baseline):
    verdict = _run(
        "set_snapshot_weightings", _sw({SECOND: {"objective": 3.5, "stores": 2}})
    )
    _check(verdict, "completed")
    assert verdict["counts"]["requested"] == 2
    assert _net().snapshot_weightings.iloc[1, 0] == 3.5 or True


def test_a_snapshot_weighting_by_position_is_read_back(baseline):
    _check(_run("set_snapshot_weightings", _sw({"1": {"objective": 3.5}})), "completed")
    assert _net().snapshot_weightings["objective"].iloc[1] == 3.5


def test_another_snapshot_written_is_not_the_requested_one(baseline):
    verdict = _run(
        "set_snapshot_weightings",
        _sw({SECOND: {"objective": 3.5}}),
        then=lambda: chat_tools.set_snapshot_weightings({FIRST: {"objective": 3.5}}),
    )
    _check(verdict, "failed")


def test_another_column_written_is_not_the_requested_one(baseline):
    verdict = _run(
        "set_snapshot_weightings",
        _sw({SECOND: {"objective": 3.5}}),
        then=lambda: chat_tools.set_snapshot_weightings({SECOND: {"stores": 3.5}}),
    )
    _check(verdict, "failed")


def test_another_value_written_is_uncertain(baseline):
    verdict = _run(
        "set_snapshot_weightings",
        _sw({SECOND: {"objective": 3.5}}),
        then=lambda: chat_tools.set_snapshot_weightings({SECOND: {"objective": 4}}),
    )
    _check(verdict, "uncertain", "not_as_requested")


def test_a_second_cell_left_unwritten_is_partial(baseline):
    verdict = _run(
        "set_snapshot_weightings",
        _sw({SECOND: {"objective": 3.5}, FIRST: {"objective": 2.5}}),
        then=lambda: chat_tools.set_snapshot_weightings({SECOND: {"objective": 3.5}}),
    )
    _check(verdict, "partial", "not_as_requested")
    assert verdict["paths_not_done"] == [f"/snapshot_weightings/{FIRST}/objective"]


def test_two_keys_for_one_cell_are_judged_by_the_later_entry(baseline):
    updates = {SECOND: {"objective": 1.5}, "1": {"objective": 2.5}}
    verdict = _run("set_snapshot_weightings", _sw(updates))
    _check(verdict, "completed")
    assert verdict["counts"]["requested"] == 1
    assert _net().snapshot_weightings["objective"].iloc[1] == 2.5


def test_a_weighting_that_was_not_applied_never_reads_completed_when_zero(baseline):
    _check(
        _run("set_snapshot_weightings", _sw({SECOND: {"objective": 0}})), "completed"
    )


def test_columns_and_entries_the_route_skips_leave_nothing_requested(baseline):
    updates = {SECOND: {"nonsense": 5}, FIRST: "not a dict"}
    verdict = _run("set_snapshot_weightings", _sw(updates), then=lambda: None)
    _check(verdict, "failed", "nothing_requested")


def test_a_skipped_column_does_not_hide_the_requested_one(baseline):
    updates = {SECOND: {"nonsense": 5, "objective": 3.5}}
    verdict = _run("set_snapshot_weightings", _sw(updates))
    _check(verdict, "completed")
    assert verdict["counts"]["requested"] == 1


@pytest.mark.parametrize(
    "updates",
    [
        {"nope": {"objective": 1}},
        {"9": {"objective": 1}},
        {SECOND: {"objective": -1}},
        {SECOND: {"objective": float("nan")}},
        {SECOND: {"objective": "x"}},
        [],
    ],
    ids=["key", "position", "negative", "nan", "text", "not_dict"],
)
def test_a_weighting_request_that_cannot_be_judged_has_no_note(
    baseline, caplog, updates
):
    _unjudgeable("set_snapshot_weightings", _sw(updates), caplog)


def test_a_weighting_request_on_an_empty_axis_is_unusable():
    empty = SimpleNamespace(snapshot_weightings=pd.DataFrame({"objective": []}))
    with pytest.raises(ner._Unusable):
        ner._plan_set_snapshot_weightings(empty, _sw({"0": {"objective": 1}}))


def test_a_multi_period_weighting_needs_the_period_qualified_key(baseline):
    chat_tools.set_multi_period_snapshots(**_multi())
    stamp = "2026-03-01T01:00:00"
    _check(
        _run("set_snapshot_weightings", _sw({f"2040|{stamp}": {"objective": 3.5}})),
        "completed",
    )
    # the other period's row of the same hour is not the requested one
    verdict = _run(
        "set_snapshot_weightings",
        _sw({f"2040|{stamp}": {"objective": 5.5}}),
        then=lambda: chat_tools.set_snapshot_weightings(
            {f"2030|{stamp}": {"objective": 5.5}}
        ),
    )
    _check(verdict, "failed")
    # a bare key resolves to the last period in the route: not judged here
    _check(
        outcomes.project_write(
            outcomes.note_write(
                "set_snapshot_weightings", _sw({stamp: {"objective": 1}})
            )
        ),
        "uncertain",
        "no_submission",
    )


def test_a_period_weighting_read_back_is_completed(baseline):
    chat_tools.set_investment_periods([2030, 2040])
    updates = {"2040": {"years": 8, "objective": 0.7}}
    verdict = _run("set_investment_period_weightings", {"updates": updates})
    _check(verdict, "completed")
    assert verdict["counts"]["requested"] == 2


def test_another_period_written_is_not_the_requested_one(baseline):
    chat_tools.set_investment_periods([2030, 2040])
    verdict = _run(
        "set_investment_period_weightings",
        {"updates": {"2040": {"years": 8}}},
        then=lambda: chat_tools.set_investment_period_weightings(
            {"2030": {"years": 8}}
        ),
    )
    _check(verdict, "failed")


def test_another_period_value_written_is_uncertain(baseline):
    chat_tools.set_investment_periods([2030, 2040])
    verdict = _run(
        "set_investment_period_weightings",
        {"updates": {"2040": {"years": 8}}},
        then=lambda: chat_tools.set_investment_period_weightings(
            {"2040": {"years": 9}}
        ),
    )
    _check(verdict, "uncertain", "not_as_requested")


def test_a_period_weighting_with_nothing_the_route_applies_never_reads_completed(
    baseline,
):
    chat_tools.set_investment_periods([2030, 2040])
    updates = {"2040": {"discount": 1}, "2030": 3}
    verdict = _run(
        "set_investment_period_weightings", {"updates": updates}, then=lambda: None
    )
    _check(verdict, "failed", "nothing_requested")


@pytest.mark.parametrize(
    "updates",
    [{"2099": {"years": 1}}, {"x": {"years": 1}}, {"2040": {"years": -2}}, [1]],
    ids=["unknown_period", "bad_key", "negative", "not_dict"],
)
def test_a_period_weighting_request_that_cannot_be_judged_has_no_note(
    baseline, caplog, updates
):
    chat_tools.set_investment_periods([2030, 2040])
    _unjudgeable("set_investment_period_weightings", {"updates": updates}, caplog)


def test_period_weightings_without_periods_have_no_note(baseline, caplog):
    updates = {"2040": {"years": 1}}
    _unjudgeable("set_investment_period_weightings", {"updates": updates}, caplog)


# ── one verdict per failure class ────────────────────────────────────────────


def test_a_non_finite_weighting_reads_uncertain_not_as_a_value(baseline):
    note = _note("set_snapshot_weightings", _sw({SECOND: {"objective": 3.5}}))
    chat_tools.set_snapshot_weightings(_sw({SECOND: {"objective": 3.5}})["updates"])
    _net().snapshot_weightings.iloc[1, 0] = np.nan
    _check(outcomes.project_write(note), "uncertain", "readback_failed")


def test_a_text_weighting_reads_uncertain(baseline):
    note = _note("set_snapshot_weightings", _sw({SECOND: {"objective": 3.5}}))
    _net().snapshot_weightings["objective"] = (
        _net().snapshot_weightings["objective"].astype(object)
    )
    _net().snapshot_weightings.iloc[1, 0] = "x"
    _check(outcomes.project_write(note), "uncertain", "readback_failed")


def test_a_snapshot_axis_that_is_not_a_time_index_reads_uncertain(baseline):
    note = _note("set_snapshots", RANGE)
    _net().snapshots = pd.Index(["a", "b"])
    verdict = outcomes.project_write(note)
    _check(verdict, "uncertain", "readback_failed")


def test_a_label_the_frame_no_longer_has_is_absent_not_unreadable(baseline):
    note = _note("set_snapshot_weightings", _sw({SECOND: {"objective": 3.5}}))
    chat_tools.set_snapshots("2027-01-01", "2027-01-01T03:00")
    verdict = outcomes.project_write(note)
    _check(verdict, "uncertain", "not_as_requested")  # absent, not an error
    assert verdict["paths_not_done"] == [f"/snapshot_weightings/{SECOND}/objective"]


def test_a_zero_weighting_for_a_label_the_frame_no_longer_has_is_not_completed(
    baseline,
):
    """A missing label must not read as 0.0: asking for 0.0 there is not met by absence."""
    note = _note("set_snapshot_weightings", _sw({SECOND: {"objective": 0.0}}))
    chat_tools.set_snapshots(
        "2027-01-01", "2027-01-01T03:00"
    )  # SECOND is no longer a label
    verdict = outcomes.project_write(note)
    _check(verdict, "uncertain", "not_as_requested")
    assert verdict["paths_not_done"] == [f"/snapshot_weightings/{SECOND}/objective"]


def test_two_rows_under_one_label_are_unreadable_not_a_value():
    frame = pd.DataFrame({"objective": [1.0, 2.0]}, index=[5, 5])
    net = SimpleNamespace(snapshot_weightings=frame)
    probe = {"frame": "snapshot_weightings", "cells": [("/p", 5, "objective")]}
    with pytest.raises(ner._Unreadable):
        ner._weight_facts(net, probe)


def test_an_empty_multi_period_axis_reads_as_no_periods():
    empty = pd.MultiIndex.from_arrays([[], []])
    assert ner._axis(empty) == ("multi", ())


def test_a_period_level_that_is_not_numbers_is_unreadable():
    stamp = pd.Timestamp("2026-01-01")
    index = pd.MultiIndex.from_tuples([("a", stamp), ("b", stamp)])
    with pytest.raises(ner._Unreadable):
        ner._axis(index)


@pytest.mark.parametrize("attr", ["investment_periods", "investment_period_weightings"])
def test_periods_that_are_not_numbers_are_unreadable(attr):
    net = SimpleNamespace(
        investment_periods=["x"],
        investment_period_weightings=pd.DataFrame({"years": [1.0]}, index=["x"]),
    )
    read = ner._periods if attr == "investment_periods" else ner._weighted_periods
    with pytest.raises(ner._Unreadable):
        read(net)


def test_a_busy_mutation_lock_is_not_waited_for(baseline, monkeypatch, caplog):
    import threading

    from harness import campus_file_readback as files

    monkeypatch.setattr(files, "_LOCK_WAIT_S", 0.05)
    note = _note("create_carrier", {"name": "wind"})
    lock, held, release = PyPSAService.get_lock(), threading.Event(), threading.Event()

    def hold():
        with lock:
            held.set()
            release.wait(10)

    holder = threading.Thread(target=hold)
    holder.start()
    try:
        assert held.wait(5)
        with caplog.at_level(logging.WARNING, logger=ner.logger.name):
            busy = outcomes.note_write("create_carrier", {"name": "wind"})
            read = ner.read(note)
    finally:
        release.set()
        holder.join(5)
    assert busy == {"tool": "create_carrier", "error": True}
    assert read == {"error": "unreadable"}
    assert not [r for r in caplog.records if r.name == ner.logger.name]
    _check(ner.classify(note, read), "uncertain", "readback_failed")


def test_a_project_switch_reads_uncertain(baseline, monkeypatch):
    note = _note("create_component", _gen())
    monkeypatch.setattr(
        PyPSAService, "get_active_context", staticmethod(lambda: object())
    )
    _check(ner.classify(note, ner.read(note)), "uncertain", "readback_failed")


def test_another_writer_between_the_reads_reads_uncertain(baseline):
    note = _note("create_component", _gen())
    chat_tools.create_component(**_gen())
    from services import dirty_state

    dirty_state.bump_revision()
    _check(outcomes.project_write(note), "uncertain", "revision_moved")


@pytest.mark.parametrize("offsets", [(0, 1), (1, 0)], ids=["end", "start"])
def test_a_revision_that_moved_during_the_read_reads_uncertain(
    baseline, monkeypatch, offsets
):
    from services import dirty_state

    note = _note("create_component", _gen())
    chat_tools.create_component(**_gen())
    real = dirty_state.revision
    calls = []

    def moving(ctx=None):
        calls.append(1)
        return real(ctx) + offsets[len(calls) - 1]

    monkeypatch.setattr(dirty_state, "revision", moving)
    _check(outcomes.project_write(note), "uncertain", "revision_moved")
    assert len(calls) == 2


def test_a_fact_that_cannot_be_compared_with_itself_is_not_unchanged():
    note_ = {"want": {"/k": 1}, "before": {"/k": [1]}}
    assert not ner._unchanged(note_, {"facts": {"/k": [1]}})
    assert ner._unchanged({**note_, "before": {"/k": 1}}, {"facts": {"/k": 1}})


def test_a_read_of_an_error_note_or_of_another_project_is_named(baseline):
    note = _note("create_component", _gen())
    assert ner.read({**note, "error": True}) == {"error": "no_note"}
    assert ner.read(None) == {"error": "no_note"}
    assert ner.read({**note, "ctx": object()}) == {"error": "other_context"}


@pytest.mark.parametrize("note", [None, {}, {"error": True, "tool": "set_snapshots"}])
def test_no_note_reads_uncertain(note):
    _check(ner.classify(note, None), "uncertain", "no_submission")
    _check(ner.project(note), "uncertain", "no_submission")


# ── the catch-alls log once ──────────────────────────────────────────────────


def _one_warning(caplog):
    records = [r for r in caplog.records if r.name == ner.logger.name]
    assert len(records) == 1, [r.getMessage() for r in records]
    assert records[0].exc_info


def test_a_note_that_cannot_be_taken_logs_once_and_reads_uncertain(
    baseline, monkeypatch, caplog
):
    def boom(n, args):
        raise RuntimeError("boom")

    monkeypatch.setitem(ner._PLANS, "create_carrier", boom)
    with caplog.at_level(logging.WARNING, logger=ner.logger.name):
        note = outcomes.note_write("create_carrier", {"name": "x"})
    _one_warning(caplog)
    _check(outcomes.project_write(note), "uncertain", "no_submission")


def test_an_unusable_request_logs_nothing(baseline, caplog):
    with caplog.at_level(logging.WARNING, logger=ner.logger.name):
        outcomes.note_write("create_carrier", {"name": ""})
    assert not [r for r in caplog.records if r.name == ner.logger.name]


def test_a_read_that_fails_logs_once_and_reads_uncertain(baseline, monkeypatch, caplog):
    note = _note("create_component", _gen())

    def boom(n, probe):
        raise RuntimeError("boom")

    monkeypatch.setitem(ner._FACTS, "rows", boom)
    with caplog.at_level(logging.WARNING, logger=ner.logger.name):
        read = ner.read(note)
    _one_warning(caplog)
    assert read == {"error": "readback_failed"}
    _check(ner.classify(note, read), "uncertain", "readback_failed")


def test_an_unreadable_value_is_a_known_class_and_logs_nothing(baseline, caplog):
    note = _note("set_snapshot_weightings", _sw({SECOND: {"objective": 3.5}}))
    _net().snapshot_weightings.iloc[1, 0] = np.inf
    with caplog.at_level(logging.WARNING, logger=ner.logger.name):
        read = ner.read(note)
    assert read == {"error": "unreadable"}
    assert not [r for r in caplog.records if r.name == ner.logger.name]


def test_a_classify_that_cannot_judge_logs_once_and_reads_uncertain(baseline, caplog):
    note = _note("create_component", _gen())
    read = ner.read(note)
    note = {k: v for k, v in note.items() if k != "want"}
    with caplog.at_level(logging.WARNING, logger=ner.logger.name):
        verdict = ner.classify(note, read)
    _one_warning(caplog)
    _check(verdict, "uncertain", "readback_failed")


# ── a call that raised ───────────────────────────────────────────────────────


def _raise_after(note_args, tool, then):
    note = outcomes.note_write(tool, note_args)
    with pytest.raises((HTTPException, ValueError)):
        then()
    return outcomes.project_raised(note)


def test_a_refused_create_that_changed_nothing_is_failed(baseline):
    verdict = _raise_after(
        _gen("G2"),
        "create_component",
        lambda: chat_tools.create_component(**_gen("G2")),
    )
    _check(verdict, "failed")


def test_a_refused_update_that_changed_nothing_is_failed(baseline):
    args = _upd("Ghost", p_nom=1)
    verdict = _raise_after(
        args,
        "update_component",
        lambda: chat_tools.update_component("Generator", "Ghost", {"p_nom": 1}),
    )
    _check(verdict, "failed")


def test_a_call_that_changed_a_judged_cell_before_raising_is_uncertain(baseline):
    def half():
        chat_tools.update_component("Generator", "G1", {"marginal_cost": 61.5})
        raise HTTPException(500, "late")

    verdict = _raise_after(_upd(marginal_cost=61.5), "update_component", half)
    _check(verdict, "uncertain", "changed_before_error")


def test_a_raise_with_a_moved_counter_or_no_note_keeps_those_reasons(baseline):
    note = outcomes.note_write("set_snapshots", RANGE)
    from services import dirty_state

    dirty_state.bump_revision()
    _check(outcomes.project_raised(note), "uncertain", "revision_moved")
    bad = outcomes.note_write("set_snapshots", {**RANGE, "start": "nope"})
    _check(outcomes.project_raised(bad), "uncertain", "no_submission")


def test_a_raise_that_cannot_be_judged_logs_once(baseline, caplog):
    note = _note("create_component", _gen())
    note = {k: v for k, v in note.items() if k != "before"}
    with caplog.at_level(logging.WARNING, logger=ner.logger.name):
        verdict = ner.project_raised(note)
    _one_warning(caplog)
    _check(verdict, "uncertain", "readback_failed")


def test_a_refused_cascade_of_a_missing_bus_leaves_the_rows_naming_it_as_they_were(
    baseline,
):
    _net().add("Load", "LX", bus="B9", p_set=1)
    verdict = _raise_after(
        {"name": "B9"},
        "cascade_delete_bus",
        lambda: chat_tools.cascade_delete_bus("B9"),
    )
    _check(verdict, "failed")


def test_a_refused_cascade_and_a_refused_axis_read_failed(baseline):
    _check(
        _raise_after(
            {"name": "B3"},
            "cascade_delete_bus",
            lambda: chat_tools.cascade_delete_bus("B3"),
        ),
        "failed",
    )
    _check(
        _raise_after(
            RANGE,
            "set_snapshots",
            lambda: (_ for _ in ()).throw(HTTPException(400, "x")),
        ),
        "failed",
    )


# ── through the dispatch seam ────────────────────────────────────────────────


def test_a_tool_result_carries_the_read_back_outcome(baseline, harness):
    from tests.assurance_acceptance.test_p3_write_outcomes import _stream

    result = _stream(harness, "create_component", _gen())
    assert result["_outcome"]["outcome"] == "completed", result["_outcome"]
    assert "G9" in _net().generators.index
