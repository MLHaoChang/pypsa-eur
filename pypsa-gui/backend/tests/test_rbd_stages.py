# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-55: a plan built in stages has a diagram and a failure table for every stage, and
the worst stage's figures lead."""

import io
import pathlib
from types import SimpleNamespace

import openpyxl
import pandas as pd
import pypsa
import pytest

from project_templates import eh_templates as T
from services.adequacy import ram_inputs as RI
from services.adequacy import rbd
from services.adequacy.common_cause import CommonCauseGroup
from services.adequacy.fmea_sweep_runner import (
    FmecaRefusal,
    build_fmeca_payload,
    common_cause_text,
    fmeca_workbook,
    stage_lines,
)
from services.adequacy.ram_inputs import Window
from services.reports import chapters as C
from tests._outage_data_before import PUBLISHED, with_former_outage_data

VOLL = 5000.0
YEARS = {2027: 3, 2030: 5, 2035: 10}


def _payload(n, **kw):
    return build_fmeca_payload(n, SimpleNamespace(voll=VOLL), sweep_record=None, **kw)


def _staged_data_centre():
    """The template at the failure data that the hours in this file were worked out with."""
    return with_former_outage_data(
        T.BUILDERS["eh_datacenter_staged"](), links=PUBLISHED
    )


def _site(peaks, old_until=None):
    """A grid of 30 MW, out 1 % of the time, and two units of 10 MW, out 10 %, on one
    bus with the servers behind a sound feeder. ``peaks``: MW per stage. ``old_until``:
    the first stage without the first unit."""
    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=2, freq="h")
    n.set_snapshots(
        pd.MultiIndex.from_product([list(peaks), hours], names=["period", "timestep"])
    )
    n.investment_periods = list(peaks)
    n.investment_period_weightings["years"] = [YEARS[p] for p in peaks]
    n.add("Carrier", "AC")
    for b in ("grid", "mv", "it"):
        n.add("Bus", b, v_nom=11.0, carrier="AC")
    n.add("Generator", "grid_supply", bus="grid", p_nom=500.0)
    n.add("Link", "import", bus0="grid", bus1="mv", p_nom=30.0)
    n.add("Link", "feeder", bus0="mv", bus1="it", p_nom=60.0)
    for g in ("old", "g2"):
        n.add("Generator", g, bus="mv", p_nom=10.0, carrier="gas")
    if old_until:
        n.generators.loc["old", ["build_year", "lifetime"]] = [2020, old_until - 2020]
    n.add("Load", "servers", bus="it")
    n.loads_t.p_set["servers"] = [float(peaks[p]) for p, _ in n.snapshots]
    for frame, q in (
        (n.generators, {"grid_supply": 0.0, "old": 0.1, "g2": 0.1}),
        (n.links, {"import": 0.01, "feeder": 0.0}),
    ):
        frame["outage_rate_value"] = pd.Series(q)
        frame["outage_rate_basis"] = "FOR"
        frame["mttr_hours"] = 24.0
    n.links["eh_role"] = ["grid_import", ""]
    n.buses["eh_critical"] = n.buses.index == "it"
    return n


def _down(n):
    """``{period: share of the time without supply}``, without balance of plant."""
    models = rbd.period_rbds(n, balance_of_plant=False)
    return {p: 1.0 - rbd.availability(m.root) for p, m in models.items()}


def test_the_staged_data_centre_by_hand():
    """The template's three stages: the gas units (40 MW) carry 17.0 and 34.1 MW of
    critical load alone, not 51.1."""
    p = _payload(_staged_data_centre())
    got = {
        s["stage"]: (
            round(s["critical_peak_mw"], 1),
            round(s["downtime_h_per_year"], 1),
            s["years"],
        )
        for s in p["stages"]
    }
    assert got == {
        2027: (17.0, 21.6, 3.0),  # 15 MW of the grid connection is energized
        2030: (34.1, 22.6, 5.0),
        2035: (51.1, 38.1, 10.0),
    }
    assert p["stage"] == 2035
    # The grid connection is a single point of failure in the last stage only.
    single = {s["stage"]: "grid_import" in s["spofs"] for s in p["stages"]}
    assert single == {2027: False, 2030: False, 2035: True}


def test_each_stage_has_its_own_load_and_its_own_units():
    """15 MW: grid or both units. 25 MW: the grid alone can. By hand, in every stage."""
    n = _site({2027: 25.0, 2030: 15.0, 2035: 8.0}, old_until=2035)
    assert _down(n) == pytest.approx(
        {2027: 0.01, 2030: 0.01 * (1 - 0.9**2), 2035: 0.01 * 0.1}
    )


def test_the_worst_stage_leads_when_it_is_not_the_last():
    p = _payload(_site({2027: 25.0, 2030: 15.0, 2035: 8.0}))
    assert p["stage"] == 2027
    worst = p["stages"][0]
    assert p["rows"] == worst["rows"] and p["critical_peak_mw"] == 25.0
    assert p["system_availability"] == worst["system_availability"]
    down = [s["downtime_h_per_year"] for s in p["stages"]]
    assert down == sorted(down, reverse=True)


def test_the_damage_uses_each_stages_load_and_adds_up_over_the_years():
    p = _payload(_site({2027: 25.0, 2030: 15.0, 2035: 8.0}))
    m = next(m for m in p["damage_by_stage"] if m["name"] == "import")
    by_stage = []
    for s in p["stages"]:
        r = next(r for r in s["rows"] if r["name"] == "import")
        assert r["criticality_eur_per_year"] == pytest.approx(
            r["unavailability_contribution"] * 8760 * s["critical_peak_mw"] * VOLL
        )
        by_stage.append(r["criticality_eur_per_year"])
    assert m["eur_per_year"] == by_stage
    assert m["total_eur"] == pytest.approx(
        3 * by_stage[0] + 5 * by_stage[1] + 10 * by_stage[2]
    )


def test_an_element_that_stands_in_some_stages_only_is_listed_with_them():
    p = _payload(_site({2027: 8.0, 2030: 8.0, 2035: 15.0}, old_until=2035))
    assert p["stage"] == 2035 and "old" not in {r["name"] for r in p["rows"]}
    m = next(m for m in p["damage_by_stage"] if m["name"] == "old")
    assert m["eur_per_year"][0] is not None and m["eur_per_year"][2] is None
    table = C.study_ram_fmeca_table(_report(p, C.STUDY_RAM_FMECA), "x")
    old = next(r for r in table.rows if r[0] == "old")
    assert old[table.columns.index("Criticality in 2035")] == "Not in this period"
    assert {len(r) for r in table.rows} == {len(table.columns)}


def test_a_group_and_a_window_count_only_where_their_equipment_stands():
    n = _site({2027: 8.0, 2030: 8.0, 2035: 15.0}, old_until=2035)
    group = CommonCauseGroup("gas", "gas_supply", ("old", "g2"), 0.1)
    p = _payload(n, groups=(group,), windows=(Window("old", 0, 100),))
    shocks = [any(r["role"] == "common cause" for r in s["rows"]) for s in p["stages"]]
    assert shocks == [True, True, False]
    assert p["maintenance"]["windows"] == 0
    assert p["maintenance"]["windows_elsewhere"] == 1
    assert p["stages"][0]["maintenance"]["windows"] == 1


CUT = ("common_cause_not_applied", "common_cause_partial")


def _three_engines(ends):
    """``_site`` with a third unit; ``ends``: ``{unit: the first stage without it}``."""
    n = _site({2027: 8.0, 2030: 8.0, 2035: 15.0})
    n.add("Generator", "g3", bus="mv", p_nom=10.0, carrier="gas")
    n.generators.loc["g3", ["outage_rate_value", "mttr_hours"]] = [0.1, 24.0]
    n.generators.loc["g3", "outage_rate_basis"] = "FOR"
    for unit, end in ends.items():
        n.generators.loc[unit, ["build_year", "lifetime"]] = [2020, end - 2020]
    return n


def _cut(stage):
    return {k: stage[k] for k in CUT if k in stage}


ENGINES = CommonCauseGroup("Gas engines", "gas_supply", ("old", "g2", "g3"), 0.1)


def test_a_group_with_three_two_and_one_member_left_is_whole_named_and_not_counted():
    """GK S8 (gridspine-coherence 04): never cut in silence, and never in both lists."""
    n = _three_engines({"old": 2030, "g2": 2035})
    p = _payload(n, groups=(ENGINES,))
    assert [_cut(s) for s in p["stages"]] == [
        {},
        {"common_cause_partial": [{"group": "Gas engines", "not_in_diagram": ["old"]}]},
        {"common_cause_not_applied": ["Gas engines"]},
    ]
    lead = next(s for s in p["stages"] if s["stage"] == p["stage"])
    assert _cut(p) == _cut(lead)
    text = "Common-cause groups are not counted in full in 2030 and 2035."
    assert p["common_cause_text"] == text
    # The files: each period's line, and the sheet's own first line.
    lines = dict(stage_lines(p))
    assert "ommon-cause" not in lines["Period 2027, 3 years"]
    assert lines["Period 2030, 5 years"].endswith(
        ". Common-cause group “Gas engines” is counted without “old”, which is not in "
        "the period's reliability diagram"
    )
    assert lines["Period 2035, 10 years"].endswith(
        ". Common-cause group not counted, because fewer than two members are in the "
        "period's reliability diagram: “Gas engines”"
    )
    wb = openpyxl.load_workbook(io.BytesIO(fmeca_workbook(p)))
    assert wb["FMECA"]["A1"].value.endswith(text)
    about = {r[0].value: r[1].value for r in wb["About"].iter_rows()}
    assert {k: about[k] for k in lines} == lines
    for kind in C.RAM_CHAPTERS:
        said = C.study_ram_disclosures(_report(p, kind))
        assert all(f"{k}: {v}." in said for k, v in lines.items())


def test_a_member_that_stands_but_is_not_credited_is_named_too():
    """The connection is built, with 0 MW energized in 2027: it is in no diagram then."""
    n = _three_engines({})
    n.links_t["eh_energization_mw"] = pd.DataFrame(
        {"import": [0.0, 0.0, 30.0, 30.0, 30.0, 30.0]}, index=n.snapshots
    )
    group = CommonCauseGroup("Yard", "gas_supply", ("import", "old", "g2"), 0.1)
    stages = _payload(n, groups=(group,))["stages"]
    assert [_cut(s) for s in stages] == [
        {"common_cause_partial": [{"group": "Yard", "not_in_diagram": ["import"]}]},
        {},
        {},
    ]


def test_a_stage_without_a_diagram_names_no_group():
    n = _three_engines({"old": 2030})
    n.loads_t.p_set.loc[2030, "servers"] = 0.0
    p = _payload(n, groups=(ENGINES,))
    assert "refused" in p["stages"][1] and not _cut(p["stages"][1])
    assert p["common_cause_text"].endswith("in full in 2035.")


def test_groups_counted_in_full_leave_no_word():
    p = _payload(_three_engines({}), groups=(ENGINES,))
    assert not {*CUT, "common_cause_text"} & set(p)
    assert not any(_cut(s) for s in p["stages"])
    assert "ommon-cause" not in str(stage_lines(p))
    flat = _payload(
        T.BUILDERS["eh_datacenter"](),
        groups=(CommonCauseGroup("G", "gas_supply", ("genset_1", "genset_2"), 0.1),),
    )
    assert not {*CUT, "common_cause_text"} & set(flat)


def test_chat_and_the_results_workbook_give_the_cut_groups(monkeypatch):
    import contextlib

    from services import chat_tools
    from services.chat_dispatchers import study_chain_reads as D
    from services.results_workbook import views_adequacy as V
    from services.study_chain import chat_scope

    p = _payload(_three_engines({"old": 2030, "g2": 2035}), groups=(ENGINES,))
    monkeypatch.setattr(chat_scope, "active_project", lambda: None)
    monkeypatch.setattr(chat_tools, "_route", lambda _h: p)
    got = D.get_fmeca()
    assert [_cut(s) for s in got["stages"]] == [_cut(s) for s in p["stages"]]
    assert got["common_cause_text"] == p["common_cause_text"]
    monkeypatch.setattr(V, "_run_project_dir", lambda _run: "project")
    monkeypatch.setattr(RI, "maintenance_note", lambda _dir: None)
    monkeypatch.setattr(
        RI, "load_groups", lambda _d: SimpleNamespace(groups=(ENGINES,))
    )
    run = SimpleNamespace(
        network=_three_engines({"old": 2030, "g2": 2035}),
        cfg=SimpleNamespace(voll=VOLL),
    )
    _table, note = V._fmeca(run, {}, contextlib.nullcontext)
    assert all(f"{k}: {v}." in note for k, v in stage_lines(p))


def test_every_name_is_given_and_the_page_words_it_the_same():
    left = {"stage": 2030, "common_cause_not_applied": ["A", "B", "C"]}
    gone = [{"group": "D", "not_in_diagram": ["x", "y"]}]
    said = str(
        stage_lines(
            {
                "stage": 2027,
                "stages": [
                    {
                        **left,
                        "common_cause_partial": gone,
                        "years": 5,
                        "downtime_h_per_year": 1.0,
                        "critical_peak_mw": 1.0,
                        "spofs": [],
                    }
                ],
            }
        )
    )
    page = (
        pathlib.Path(__file__).parents[2] / "frontend/src/pages/results/RamStages.tsx"
    ).read_text(encoding="utf-8")
    assert "groups not counted, because" in said and "“A”, “B” and “C”" in said
    assert "“x” and “y”, which are not in" in said
    for clause in (
        "because fewer than two members ",
        "are in the period's reliability diagram: ",
        " is counted without ",
        "not in the period's reliability diagram",
    ):
        assert clause in said and clause in page, clause
    assert common_cause_text([left]) == (
        "Common-cause groups are not counted in full in 2030."
    )


def test_a_stage_without_a_diagram_says_why():
    n = _site({2027: 0.0, 2030: 15.0, 2035: 15.0})
    p = _payload(n)
    assert p["stage"] == 2030
    assert "has no load" in p["stages"][0]["refused"]
    # Its column says so, in the workbook and the report, and the total names the gap.
    assert "without 2027, which has no diagram" in p["damage_text"]
    sheet = openpyxl.load_workbook(io.BytesIO(fmeca_workbook(p)))["Periods"]
    assert {r[2] for r in sheet.iter_rows(min_row=3, values_only=True)} == {
        "No diagram"
    }
    table = C.study_ram_fmeca_table(_report(p, C.STUDY_RAM_FMECA), "x")
    assert table.rows[-1][table.columns.index("Criticality in 2027")] == "No diagram"
    assert "no reliability diagram" in dict(stage_lines(p))["Period 2027, 3 years"]


def test_a_plan_with_one_stage_reads_as_before():
    n = T.BUILDERS["eh_datacenter"]()
    p = _payload(n)
    assert not {"stage", "stages", "damage_by_stage", "damage_text"} & set(p)
    assert openpyxl.load_workbook(io.BytesIO(fmeca_workbook(p))).sheetnames == [
        "FMECA",
        "About",
    ]


def _report(figures, kind):
    src = {
        "state": "current",
        "figures": figures,
        "network_revision": 1,
        "digests": {},
    }
    return C.study_ram_payload(kind, src)


def test_the_workbook_and_the_report_carry_the_same_stages_and_figures():
    p = _payload(_site({2027: 25.0, 2030: 15.0, 2035: 8.0}))
    lines = stage_lines(p)
    assert [k for k, _ in lines] == [
        "Period 2027, 3 years",
        "Period 2030, 5 years",
        "Period 2035, 10 years",
    ]
    wb = openpyxl.load_workbook(io.BytesIO(fmeca_workbook(p)))
    about = {r[0].value: r[1].value for r in wb["About"].iter_rows()}
    assert {k: about[k] for k, _ in lines} == dict(lines)
    sheet = list(wb["Periods"].iter_rows(min_row=3, values_only=True))
    assert [r[0] for r in sheet] == [m["name"] for m in p["damage_by_stage"]]
    assert sheet[0][-1] == pytest.approx(p["damage_by_stage"][0]["total_eur"])
    for kind in C.RAM_CHAPTERS:
        said = C.study_ram_disclosures(_report(p, kind))
        assert all(f"{k}: {v}." in said for k, v in lines)


def _judge(n, target):
    """The mix ranking's figure and the exchange's check: the same verdict and period."""
    from services.adequacy import ram_exchange as X
    from services.study_chain import mix

    got = mix._availability(n, target)
    check = X.constraints_out_by_period(n, rbd.period_rbds(n), target, "run")["check"]
    assert [check[k] for k in ("meets_target", "period", "availability")] == [
        got["meets_target"],
        got["period"],
        got["value"],
    ]
    return got


def test_a_goal_met_only_after_the_engines_arrive_is_missed():
    """GK A2: engines that all arrive in 2035 bring the plan's one diagram to a goal of
    26.3 h a year, while the grid carries the site alone in 2027 and 2030."""
    n = _staged_data_centre()
    n.generators.loc["genset_new_2035", ["p_nom", "p_nom_opt"]] = 60.0
    n.generators.loc["genset_new_2035", "p_nom_extendable"] = False
    n.generators.loc[[f"genset_{i}" for i in range(1, 5)], "build_year"] = 2035
    n.links_t["eh_energization_mw"]["grid_import"] = 55.0  # from the start
    down = [(1 - rbd.availability(m.root)) * 8760 for m in rbd.period_rbds(n).values()]
    assert down == pytest.approx([36.3, 36.3, 21.5], abs=0.05)
    goal = 0.997
    assert rbd.availability(rbd.template_rbd(n).root) > goal
    got = _judge(n, goal)
    assert got["meets_target"] is False and got["period"] == 2027
    assert got["lole_hours_per_year"] == pytest.approx(36.3, abs=0.05)


def test_the_delivered_data_centre_is_judged_on_its_last_period():
    n = _staged_data_centre()
    got = _judge(n, 1 - 30.0 / 8760)
    assert got["meets_target"] is False and got["period"] == 2035
    assert got["lole_hours_per_year"] == pytest.approx(38.1, abs=0.05)
    assert _judge(n, 1 - 39.0 / 8760)["meets_target"] is True


def test_a_unit_gone_at_the_highest_load_does_not_help_the_goal():
    n = _site({2027: 25.0, 2030: 35.0}, old_until=2030)
    plan = rbd.availability(rbd.template_rbd(n).root)
    got = _judge(n, plan)
    assert got["value"] < plan and got["period"] == 2030
    assert got["meets_target"] is False


def test_a_period_without_a_diagram_leaves_no_figure_at_all():
    """Its load could be down for longer than the worst of the others, so no period's
    figure stands for the plan, and the loop has nothing to converge on."""
    from services.study_chain import feedback_template as FT, mix

    n = _site({2027: 25.0, 2030: 35.0})
    n.generators.loc[["old", "g2"], "active"] = False
    n.links.loc["import", ["build_year", "lifetime"]] = [2030, 20]
    n.links.loc["import", "p_nom"] = 40.0
    for goal in (0.5, 0.999999):
        got = mix._availability(n, goal)
        assert got["value"] is None and "in 2027, " in got["reason"]
        # What 2030 gives is said only where it misses the goal (E4-62).
        assert ("2030" in got["reason"]) is (goal == 0.999999)
    me = SimpleNamespace(network=n, caps={}, run_id="r", target=0.5)
    row = FT.Template.ram(me, {}, {"round": 1})
    assert row["ok"] is False and row["evaluated"] == 0 and "2027" in row["skipped"]


def test_a_missed_goal_is_said_beside_a_period_without_a_diagram():
    """E4-62: by hand 0.99 or less in 2030, whatever 2027 would give."""
    from services.study_chain import feedback_template as FT, mix

    n = _site({2027: 25.0, 2030: 35.0})
    n.generators.loc[["old", "g2"], "active"] = False
    n.links.loc["import", ["build_year", "lifetime"]] = [2030, 20]
    n.links.loc["import", "p_nom"] = 40.0
    said = "the availability goal is missed in 2030 and not judged in 2027"
    fig = mix._availability(n, 0.999999)
    assert fig["value"] is None and fig["meets_target"] is False
    assert fig["reason"].startswith(said)
    assert [p["meets_target"] for p in fig["periods"]] == [None, False]
    me = SimpleNamespace(network=n, caps={}, run_id="r", target=0.999999)
    assert FT.Template.ram(me, {}, {"round": 1})["skipped"].startswith(said)
    # A goal that 2030 meets says nothing about the plan: 2027 is open.
    for goal in (0.5, None):
        fig = mix._availability(n, goal)
        assert "missed" not in fig["reason"] and "meets_target" not in fig


def test_periods_with_the_same_reason_say_it_once():
    assert rbd.reasons_by_period({2027: "A.", 2030: "A.", 2035: "B."}) == (
        "In 2027 and 2030: A. In 2035: B."
    )


def test_cooling_that_runs_without_servers_is_not_a_period_without_load():
    n = _site({2027: 25.0, 2030: 35.0})
    n.loads_t.p_set.loc[2027, "servers"] = 0.0
    assert rbd.period_rbds(n)[2027] is None
    n.add("Load", "cooling", bus="mv", p_set=2.0)
    n.loads["eh_critical"] = n.loads.index == "cooling"
    with pytest.raises(rbd.PeriodDiagramError) as exc:
        rbd.period_rbds(n)
    assert list(exc.value.causes) == [2027]


def test_a_marked_load_that_is_switched_off_is_still_named():
    n = _site({2027: 25.0, 2030: 25.0})
    n.add("Load", "cooling", bus="mv", p_set=2.0)
    n.loads["eh_critical"] = n.loads.index == "cooling"
    n.loads.loc["cooling", "active"] = False
    for m in rbd.period_rbds(n).values():
        assert m.assumptions["loads_off"] == ["cooling"]
        assert m.assumptions["critical_peak_mw"] == 25.0


def test_a_plan_without_a_diagram_in_any_period_is_refused_with_each_reason():
    n = _site({2027: 25.0, 2030: 35.0})
    n.generators.loc[["old", "g2"], "active"] = False
    n.links.loc["import", ["build_year", "lifetime"]] = [2040, 20]
    with pytest.raises(FmecaRefusal) as exc:
        _payload(n)
    assert str(exc.value).startswith("In 2027 and 2030: ")


def test_a_unit_that_grows_counts_at_its_size_in_each_period():
    """10 MW at first, 25 more from 2030 on: neither the plan's one size (35 MW) in
    2027 nor the first one in 2030. A unit whose first part is retired by 2030 stays
    with its second part."""
    n = _site({2027: 38.0, 2030: 38.0})
    n.generators.loc["g2", ["p_nom", "p_nom_opt", "p_nom_extendable"]] = [
        10.0,
        35.0,
        True,
    ]
    n.generators.loc["old", ["build_year", "lifetime"]] = [2020, 10]
    n.generators.loc["old", ["p_nom_opt", "p_nom_extendable"]] = [18.0, True]
    part = {"build_year": 2030, "lifetime": 25}
    n.meta["vintage_results"] = {
        "Generator": {
            "g2": {"initial_capacity": 10.0, "periods": [{**part, "p_nom_opt": 25.0}]},
            "old": {"initial_capacity": 10.0, "periods": [{**part, "p_nom_opt": 8.0}]},
        }
    }
    sizes = {
        s: {
            c.name: c.capacity_mw
            for c in rbd.components(m.root)
            if c.name in ("old", "g2")
        }
        for s, m in rbd.period_rbds(n).items()
    }
    assert (sizes[2027]["g2"], sizes[2027]["old"]) == (10.0, 10.0)
    assert (sizes[2030]["g2"], sizes[2030]["old"]) == (35.0, 8.0)
    # Without the grid only the units of 2030 (43 MW) carry the 38 MW.
    n.links.loc["import", "p_nom"] = 0.0
    down = _down(n)
    assert down[2027] == 1.0 and down[2030] == pytest.approx(1 - 0.9**2, abs=1e-9)


def test_the_study_chain_records_the_worst_period_with_its_check(monkeypatch, tmp_path):
    import json

    from services.study_chain import bundle_chain as BC

    n = _site({2027: 25.0, 2030: 35.0}, old_until=2030)
    plan = rbd.availability(rbd.template_rbd(n).root)
    monkeypatch.setattr(BC, "_ram_target", lambda r: (plan, {}))
    monkeypatch.setattr(BC, "_fork_network", lambda r, notes: (n, None))
    kept = {}
    monkeypatch.setattr(BC, "_record", lambda *a, **k: kept.update(k))
    BC._run_ram(
        SimpleNamespace(
            fork_dir=str(tmp_path),
            run_id="r1",
            network_fingerprint="fp",
            stop_event=SimpleNamespace(is_set=lambda: False),
            ledger_keys=[],
            overrides={},
        )
    )
    check = json.loads(kept["table"][1])["check"]
    assert check["meets_target"] is False and check["period"] == 2030
