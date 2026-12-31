# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Where a value of the campus file comes from, in the app (SOURCE-FLAG-1, engine check E7-07)."""

import json
import math

import pypsa
import pytest
import yaml

from gridspine.schema.sources import is_assumed
from services import campus_electrical_service as ce
from services import campus_island_report as report
from services import project_registry
from tests.test_campus_electrical_service import hub, user_and_db  # noqa: F401 - fixtures
from tests.test_campus_scan_and_grid_code_since_run import SETTINGS


def _tags(x):
    if isinstance(x, dict):
        if set(x) == {"value", "source"}:
            yield x
        else:
            for v in x.values():
                yield from _tags(v)


def _all_assumed(text):
    spec = yaml.safe_load(text)
    for t in _tags(spec):
        t["source"] = "assumed"
    return yaml.safe_dump(spec, sort_keys=False)


def _edit_network(project, change):
    path = project_registry.project_dir(project) / ce.NETWORK_FILE
    n = pypsa.Network(str(path))
    change(n)
    path.unlink()
    n.export_to_netcdf(str(path))


def test_a_draft_through_the_app_marks_what_the_plan_gave(hub):  # noqa: F811
    spec = yaml.safe_load(ce.draft(hub)["campus_yaml"])["campus"]
    assert {u["p_mw"]["source"] for u in spec["units"].values()} <= {
        "result",
        "project",
    }
    assert {t["sn_mva"]["source"] for t in spec["transformers"].values()} == {
        "calculated"
    }


def test_an_old_file_and_its_run_stay_as_they_are(hub):  # noqa: F811
    """A file drafted before the marks says "assumed" everywhere: the marks alone make nothing out of date, and the
    study's figures and verdicts are the same with either file. The one difference is in words: the old file does not
    state the highest fault level, so its switchgear passes say they rest on it (E6-24)."""
    new = ce.draft(hub)["campus_yaml"]
    old = _all_assumed(new)
    ce.save_campus(hub, old)
    ce.run(hub, {**SETTINGS, "invest": True})
    state = ce.get_state(hub)
    assert state["stale"] is False and state["campus_yaml"] == old
    before = state["results"]
    ce.save_campus(hub, new)
    ce.run(hub, {**SETTINGS, "invest": True})
    after = ce.get_state(hub)["results"]
    assert before["requirement"].pop("assumed_fault_rule") == "assumed-fault-level-1"
    assert "assumed_fault_rule" not in after["requirement"]
    for table in (
        "selection",
        "transformers",
        "compensation",
        "short_circuit",
        "investment",
        "cost",
        "compliance",
        "compliance_invested",
    ):
        assert json.dumps(_no_condition(after[table]), default=str) == json.dumps(
            _no_condition(before[table]), default=str
        ), table


def _no_condition(rows):
    """``rows`` without what is said about an assumed highest fault level: the columns beside a verdict, and the same
    sentence first in its detail."""
    keys = ("on_assumed", "holds_to_mva", "unsettled", "on_assumed_with_measures")
    out = []
    for row in rows:
        row = dict(row)
        for said, detail in (
            (row.get("on_assumed"), "detail"),
            (row.get("on_assumed_with_measures"), "detail_with_measures"),
            (row.get("on_assumed"), "detail_with_measures"),
        ):
            if isinstance(said, str) and isinstance(row.get(detail), str):
                row[detail] = row[detail].removeprefix(said).lstrip()
        out.append({k: v for k, v in row.items() if k not in keys})
    return out


def test_the_state_says_what_the_project_gives_now(hub):  # noqa: F811
    drafted = yaml.safe_load(ce.draft(hub)["campus_yaml"])["campus"]["units"]
    unit = next(
        u
        for u in drafted.values()
        if u["kind"] == "load" and u["p_mw"]["source"] == "project"
    )
    name = unit["pypsa_name"]
    now = ce.get_state(hub)["site_values"]["units"][name]["p_mw"]
    assert now == unit["p_mw"]

    def double(n):
        for table in (n.loads_t.p, n.loads_t.p_set):
            if name in table:
                table[name] = 2 * table[name]
        n.loads.loc[name, "p_set"] = 2 * n.loads.at[name, "p_set"]

    _edit_network(hub, double)
    state = ce.get_state(hub)
    assert state["site_values"]["units"][name]["p_mw"]["value"] == pytest.approx(
        2 * now["value"]
    )
    assert "pf" not in state["site_values"]["units"][name]


def test_a_stated_power_factor_is_left_to_its_own_note(hub):  # noqa: F811
    spec = yaml.safe_load(ce.draft(hub)["campus_yaml"])["campus"]["units"]
    names = {u["pypsa_name"] for u in spec.values() if u["kind"] == "load"}
    _edit_network(hub, lambda n: n.loads.__setitem__("q_set", 2.0))
    state = ce.get_state(hub)
    assert names & set(state["site_load_demands"])
    assert all("pf" not in fields for fields in state["site_values"]["units"].values())


def test_a_deleted_unit_is_told_from_one_the_solve_no_longer_builds(hub, monkeypatch):  # noqa: F811
    units = yaml.safe_load(ce.draft(hub)["campus_yaml"])["campus"]["units"].values()
    pv = next(u["pypsa_name"] for u in units if u["kind"] == "pv")
    assert ce.get_state(hub)["site_missing"] == {}

    def unbuilt(n):
        n.generators.loc[pv, ["p_nom_extendable", "p_nom_opt"]] = [True, 0.0]

    def unsolve(n):
        for frame, series in (
            (n.generators_t, ("p",)),
            (n.storage_units_t, ("p",)),
            (n.links_t, ("p0", "p1")),
            (n.loads_t, ("p",)),
        ):
            for name in series:
                frame[name] = frame[name].iloc[:, :0]

    _edit_network(hub, unbuilt)
    assert ce.get_state(hub)["site_missing"] == {pv: "unbuilt"}
    # edited since the solve: the 0 MW may be a unit nobody has solved yet
    from services import workflow_tools
    from services.pypsa_service import PyPSAService

    monkeypatch.setitem(
        PyPSAService._contexts, project_registry.registry_key(hub), "the context"
    )
    for changed, want in (
        (True, {}),
        (False, {pv: "unbuilt"}),
        (None, {pv: "unbuilt"}),
    ):
        monkeypatch.setattr(
            workflow_tools,
            "solve_freshness",
            lambda ctx, c=changed: (
                ctx == "the context" and {"inputs_changed_since_solve": c}
            ),
        )
        assert ce.get_state(hub)["site_missing"] == want
    monkeypatch.undo()
    _edit_network(hub, unsolve)
    assert ce.get_state(hub)["site_missing"] == {}
    _edit_network(
        hub, lambda n: n.remove("Generator", pv)
    )  # gone is gone, solved or not
    assert ce.get_state(hub)["site_missing"] == {pv: "removed"}


def test_values_that_cannot_be_read_never_fail_the_state(hub, monkeypatch):  # noqa: F811
    ce.draft(hub)
    ce._read_site_values.cache_clear()
    monkeypatch.setattr(ce.cs, "draft_from_project", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(ce, "_read_site_names", lambda *a: 1 / 0)
    state = ce.get_state(hub)
    assert state["site_values"] == {} and state["site_missing"] == {}


def test_the_state_names_what_the_project_states_as_infinite(hub):  # noqa: F811
    ce.draft(hub)
    assert ce.get_state(hub)["site_infinite"] == []

    def endless(n):
        n.generators.loc["pv", "p_nom"] = math.inf
        n.generators.loc["grid_supply", "p_nom"] = (
            math.inf
        )  # the grid, no element of the file
        n.storage_units.loc["bess", "max_hours"] = math.inf
        n.buses.loc["grid", "eh_sk_mva"] = math.inf

    _edit_network(hub, endless)
    state = ce.get_state(hub)
    assert [(v["what"], v["name"]) for v in state["site_infinite"]] == [
        ("size", "pv"),
        ("hours", "bess"),
        ("fault_level", "grid"),
    ]
    assert "p_mw" not in state["site_values"]["units"].get("pv", {})
    json.dumps(state, allow_nan=False)


@pytest.mark.parametrize(
    "table, name, col, what, left",
    [
        ("lines", "feeder", "length", "length", {"max_i_ka"}),
        (
            "buses",
            "far",
            "v_nom",
            "voltage",
            {"length_km", "r_ohm_per_km", "x_ohm_per_km", "c_nf_per_km"},
        ),
    ],
)
def test_nothing_divided_by_an_infinite_value_is_compared(
    hub,  # noqa: F811
    table,
    name,
    col,
    what,
    left,
):
    """It would read 0, as if the project stated that."""

    def feeder(n):
        poc = n.buses.index[n.buses["eh_poc"].fillna(False).astype(bool)][0]
        n.add("Bus", "far", carrier="AC", v_nom=n.buses.at[poc, "v_nom"])
        n.add("Line", "feeder", bus0="far", bus1=poc, s_nom=5.0, length=2.0)
        n.lines[["r", "x", "b"]] = [0.1, 0.2, 1e-5]

    _edit_network(hub, feeder)
    ce.draft(hub)
    before = ce.get_state(hub)["site_values"]["cables"]["feeder"]
    assert set(before) == {
        "length_km",
        "r_ohm_per_km",
        "x_ohm_per_km",
        "c_nf_per_km",
        "max_i_ka",
    }
    _edit_network(hub, lambda n: getattr(n, table).__setitem__(col, math.inf))
    state = ce.get_state(hub)
    assert {"what": what, "name": name} in state["site_infinite"]
    assert set(state["site_values"]["cables"]["feeder"]) == left


def test_an_infinite_value_is_named_also_where_no_draft_can_be_made(hub):  # noqa: F811
    """The draft refuses both, and then the page has no value of the project at all."""
    ce.draft(hub)

    def endless(n):
        n.links.loc["grid_import", "p_nom"] = math.inf
        n.loads.loc["dc_load", "q_set"] = math.inf

    _edit_network(hub, endless)
    state = ce.get_state(hub)
    assert state["site_values"] == {}
    assert [(v["what"], v["name"]) for v in state["site_infinite"]] == [
        ("reactive_demand", "dc_load"),
        ("size", "grid_import"),
    ]


def test_infinite_values_that_cannot_be_read_never_fail_the_state(hub, monkeypatch):  # noqa: F811
    ce.draft(hub)
    ce._read_site_infinite.cache_clear()
    monkeypatch.setattr(ce, "infinite_values", lambda *a: 1 / 0)
    assert ce.get_state(hub)["site_infinite"] == []


def test_an_edit_in_the_app_is_the_users_own_and_never_a_datasheet():
    assert ce._merge_value("x", {"value": 4.0, "source": "assumed"}, 5.0) == {
        "value": 5.0,
        "source": "user",
    }


@pytest.mark.parametrize("word", ["assumed", "user", "datasheet", "a word of tomorrow"])
def test_the_island_report_lists_what_counts_as_assumed(word):
    island = {
        "requirements": {
            "values": {"sustained_h": 4.0},
            "sources": {"sustained_h": word},
            "frequency_limits": {},
            "scenarios": [],
            "linearised_uc": False,
            "ride_through_storage": None,
            "fuel_pipeline_holds": None,
        },
        "units": {"B": {"kind": "bess", "sources": {"droop_pct": word}}},
    }
    assert bool(report._requirements(island)["assumed_rows"]) is is_assumed(word)
    assert bool(report._units(island)["assumed_rows"]) is is_assumed(word)


def test_the_comparison_reads_the_project_at_the_files_frequency(hub, monkeypatch):  # noqa: F811
    spec = yaml.safe_load(ce.draft(hub)["campus_yaml"])
    spec["campus"]["f_hz"] = 60.0
    ce.save_campus(hub, yaml.safe_dump(spec, sort_keys=False))
    seen, real = [], ce.cs.draft_from_project
    ce._read_site_values.cache_clear()
    monkeypatch.setattr(
        ce.cs,
        "draft_from_project",
        lambda *a, **k: (seen.append(k.get("f_hz")), real(*a, **k))[1],
    )
    ce.get_state(hub)
    assert seen == [60.0]


def test_a_size_an_island_trial_solves_anew_is_not_left_as_the_users(hub):  # noqa: F811
    from services import campus_island_cuts as cuts

    spec = yaml.safe_load(ce.draft(hub)["campus_yaml"])
    uid, unit = next(
        (k, u) for k, u in spec["campus"]["units"].items() if u["kind"] == "pv"
    )
    want = dict(unit["p_mw"])
    unit["p_mw"] = {"value": want["value"] * 0.9, "source": "user"}
    ce.save_campus(hub, yaml.safe_dump(spec, sort_keys=False))
    changed = cuts.refresh_ratings(hub)
    assert any(c["unit"] == uid and c.get("field") == "p_mw" for c in changed)
    after = yaml.safe_load(ce.get_state(hub)["campus_yaml"])["campus"]["units"][uid][
        "p_mw"
    ]
    assert after == want


def test_a_poll_reads_an_unchanged_campus_file_once(hub, monkeypatch):  # noqa: F811
    ce.draft(hub)
    first, read = ce.get_state(hub), []
    real = ce.load_yaml
    monkeypatch.setattr(ce, "load_yaml", lambda raw: read.append(1) or real(raw))
    assert (
        ce._stated_f_hz(hub) == 50.0
        and ce._site_missing_or_none(hub, ce.campus_dir(hub) / ce.CAMPUS_FILE) == {}
    )
    assert read == []
    spec = yaml.safe_load(first["campus_yaml"])
    spec["campus"]["f_hz"] = 60.0
    next(iter(spec["campus"]["units"].values()))["pypsa_name"] = "gone"
    ce.save_campus(hub, yaml.safe_dump(spec, sort_keys=False))
    assert ce._stated_f_hz(hub) == 60.0
    assert "gone" in ce.get_state(hub)["site_missing"]
