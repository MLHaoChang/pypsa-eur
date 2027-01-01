# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""ASSUMED-RANGE-1: the reference-design certificate with units on an assumed range."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from services.adequacy import assumed_ranges as A
from services.adequacy import eh_study as S
from services.adequacy import range_certificate as R
from services.adequacy.eh_stages import FixedPlanSnapshot
from tests.test_energy_hub_mc_certify import _cert, _cert_network, _pack, _run

GOOD = A.End(0.01, 10.0)
BAD = A.End(20.0, 60.0)


@pytest.fixture(autouse=True)
def classes(monkeypatch):
    monkeypatch.setattr(
        A,
        "CLASSES",
        {
            "wide": A.MachineClass("Wide", A.Range(GOOD, BAD), "p. 1", "p. 2"),
            "mild": A.MachineClass(
                "Mild", A.Range(GOOD, A.End(0.02, 10.0)), "p. 1", "p. 2"
            ),
            "poor": A.MachineClass(
                "Poor", A.Range(BAD, A.End(25.0, 60.0)), "p. 1", "p. 2"
            ),
            "open": A.MachineClass("Open", A.Range(GOOD, None), "p. 1"),
        },
    )


def _hub(**by_unit):
    """Two units of which one carries the load, and never fail unless a class is set."""
    n = _cert_network(units=2, unit_mw=100.0, load_mw=100.0)
    n.generators["outage_rate_value"] = [0.0, 0.0, 0.0]
    n.generators["outage_rate_basis"] = "FOR"
    n.generators["mttr_hours"] = 10.0
    n.generators["outage_range"] = ""
    for name, key in by_unit.items():
        n.generators.loc[name, "outage_rate_value"] = float("nan")
        n.generators.loc[name, "outage_range"] = key
    return n


def _certificate(n, *, target=0.05, **kw):
    report = _run(n, _pack(target=target), **kw)
    section = _cert(report)
    assert section.status == "ok", (
        section.reason if hasattr(section, "reason") else section
    )
    return section.payload


def test_without_a_range_the_certificate_runs_once_and_says_nothing_of_ranges(
    monkeypatch,
):
    calls = []
    once = S._stage_mc_certify
    monkeypatch.setattr(S, "_stage_mc_certify", lambda st: (calls.append(1), once(st)))
    payload = _certificate(_hub())
    assert len(calls) == 1 and "assumed_ranges" not in payload


def test_reached_at_the_bad_ends_names_the_assumption():
    payload = _certificate(_hub(local0="mild"), target=50.0)
    assert payload["verdict"] == "pass"
    said = payload["assumed_ranges"]
    assert [u["name"] for u in said["units"]] == ["local0"]
    assert said["units"][0]["good"]["source"] == "p. 1"
    assert said["cause"] is None and said["deciding"] == []


def test_a_pair_that_decides_only_together_is_named_together():
    """Either unit carries the load alone, so only both bad ends miss the goal."""
    payload = _certificate(_hub(local0="wide", local1="wide"), target=20.0)
    assert payload["verdict"] == "inconclusive" and payload["confident"] is False
    said = payload["assumed_ranges"]
    assert (
        said["good_case"]["lole_h_per_year"]
        < 20.0
        < said["bad_case"]["lole_h_per_year"]
    )
    assert said["cause"] in ("units", "several")


def test_one_unit_that_decides_is_named():
    n = _hub(local0="wide")
    n.remove("Generator", "local1")
    payload = _certificate(n, target=20.0)
    assert payload["verdict"] == "inconclusive"
    assert payload["assumed_ranges"]["cause"] == "units"
    assert payload["assumed_ranges"]["deciding"] == [["local0"]]


def test_missed_at_the_good_ends_is_a_fail():
    n = _hub(local0="poor")
    n.remove("Generator", "local1")
    payload = _certificate(n, target=20.0)
    assert payload["verdict"] == "fail" and payload["assumed_ranges"]["cause"] is None


def test_a_class_without_a_bad_end_is_never_reached():
    payload = _certificate(_hub(local0="open"), target=50.0)
    assert payload["verdict"] == "inconclusive"
    assert payload["assumed_ranges"]["cause"] == "no_bad_end"
    assert payload["assumed_ranges"]["deciding"] == [["local0"]]


def test_the_plan_and_the_users_network_keep_their_values():
    n = _hub(local0="wide")
    before = n.generators.copy()
    _certificate(n, target=20.0)
    assert before.equals(n.generators[before.columns])


def test_a_range_on_the_import_link_counts_as_data():
    n = _cert_network()
    n.links["outage_range"] = "mild"
    section = _cert(_run(n, _pack("strong_grid", target=100.0)))
    assert "import" in [u["name"] for u in section.payload["assumed_ranges"]["units"]]


def test_a_ranged_unit_outside_the_simulated_plan_changes_nothing():
    """`remote` stands behind the closed import: it is no part of the certificate."""
    assert "assumed_ranges" not in _certificate(_hub(remote="wide"), target=50.0)


def test_a_range_that_cannot_be_read_is_refused_not_taken_as_never_failing():
    n = _hub()
    n.generators.loc["local0", "outage_rate_value"] = float("nan")
    n.generators.loc["local0", "outage_range"] = "no such class"
    section = _cert(_run(n, _pack(target=50.0)))
    assert section.status == "not_established"
    assert "local0" in str(section)


def test_no_unit_is_named_when_not_every_turn_could_be_run(monkeypatch):
    monkeypatch.setattr(R, "MAX_TURNED", 0)
    n = _hub(local0="wide", local1="wide")
    n.generators.loc["local1", "p_nom"] *= 1.01  # not alike
    said = _certificate(n, target=20.0)["assumed_ranges"]
    assert said["cause"] == "not_looked" and said["deciding"] == []


def _without_data(n, name="Solar 1"):
    n.add("Generator", name, bus="hub", carrier="my source", p_nom=1.0)
    return n


def test_a_goal_that_supply_without_failure_data_helps_to_reach_is_not_decided():
    n = _hub()
    n.generators["outage_rate_value"] = 0.0
    assert _certificate(n, target=50.0)["verdict"] == "pass"
    report = _run(_without_data(n), _pack(target=50.0))
    payload = _cert(report).payload
    assert payload["verdict"] == "inconclusive" and payload["confident"] is False
    assert payload["no_failure_data"]["holds"] is True
    assert payload["no_failure_data"]["names"] == ["Solar 1"]
    assert report.certified is False


def test_missing_data_leaves_a_missed_goal_missed():
    """Counted as never failing it only helps, so a miss stays a miss."""
    n = _hub(local0="poor")
    n.remove("Generator", "local1")
    payload = _certificate(_without_data(n), target=20.0)
    assert payload["verdict"] == "fail"
    assert "holds" not in payload["no_failure_data"]


def test_missing_data_withdraws_reached_even_in_the_bad_case():
    payload = _certificate(_without_data(_hub(local0="mild")), target=50.0)
    assert payload["verdict"] == "inconclusive"
    said = payload["assumed_ranges"]
    assert said["text"] is None
    assert "in the good case" in said["figure"] and "in the bad case" in said["figure"]
    assert "This rests on assumed failure data for “local0”." in said["notes"]


def test_the_reliability_check_follows_the_same_rule():
    goal = {"verdict": "pass", "confident": True, "target_lole_h": 3.0}
    missing = {"names": ["s"], "text": "x"}
    held, _said, why = R.hold_check(goal, None, missing)
    assert (held["verdict"], held["confident"], why["holds"]) == (
        "not_confident",
        False,
        True,
    )
    assert R.hold_check(goal, None, None) == (goal, None, None)
    miss = {**goal, "verdict": "miss"}
    assert R.hold_check(miss, None, missing) == (miss, None, missing)


@pytest.mark.parametrize("name, target", [("wide", 20.0), ("mild", 50.0)])
def test_the_hours_a_year_of_both_cases_are_those_of_their_own_runs(name, target):
    """The study is one week long, so hours a year and hours of the horizon differ 52 times."""
    n = _hub(local0=name)
    n.remove("Generator", "local1")
    payload = _certificate(n, target=target)
    said = payload["assumed_ranges"]
    assert said["bad_case"]["lole_h_per_year"] == pytest.approx(payload["mc_lole_h"])
    lo, hi = said["bad_case"]["lole_ci_h_per_year"]
    # A missed goal's range has no upper end (E4-32).
    assert (hi is None) is (payload["verdict"] != "pass" and name == "wide")
    assert lo <= said["bad_case"]["lole_h_per_year"] <= (hi or float("inf"))
    lo, hi = said["good_case"]["lole_ci_h_per_year"]
    assert lo <= said["good_case"]["lole_h_per_year"] <= hi


@pytest.mark.parametrize("small, large", [("local0", "local1"), ("local1", "local0")])
def test_a_unit_that_differs_only_in_its_output_over_time_is_not_alike(small, large):
    n = _hub(local0="wide", local1="wide")
    n.generators_t.p_max_pu[small] = 0.01
    payload = _certificate(n, target=20.0)
    assert payload["assumed_ranges"]["cause"] == "units"
    assert payload["assumed_ranges"]["deciding"] == [[large]]


def test_alike_is_what_the_simulation_cannot_tell_apart():
    from services.adequacy.link_supply import sampled_fleet

    n = _hub(local0="wide", local1="wide")
    for name, hours, bus in (
        ("b1", 1.0, "hub"),
        ("b2", 1.0, "hub"),
        ("b3", 100.0, "hub"),
    ):
        n.add("StorageUnit", name, bus=bus, carrier="AC", p_nom=10.0, max_hours=hours)
    n.storage_units["outage_range"] = "wide"
    _units, alike = R.fleet_ranges(n, sampled_fleet(n))
    assert alike["generators", "local0"] == alike["generators", "local1"]
    assert alike["storage_units", "b1"] == alike["storage_units", "b2"]
    assert alike["storage_units", "b1"] != alike["storage_units", "b3"]


def test_stores_behind_one_cable_are_alike_and_another_cable_tells_them_apart():
    """A store's limits hold a series each (E4-38), and the study still compares the stores."""
    from dataclasses import replace

    import numpy as np

    from services.adequacy.link_supply import sampled_fleet

    n = _hub(local0="wide")
    for name in ("b1", "b2", "b3"):
        n.add("StorageUnit", name, bus="hub", carrier="AC", p_nom=10.0, max_hours=1.0)
    n.storage_units["outage_range"] = "wide"
    fleet = sampled_fleet(n)
    most = {"b1": 5.0, "b2": 5.0, "b3": 4.0}
    held = tuple(
        replace(s, limits=(("cable", np.full(len(fleet.residual), most[s.name])),))
        for s in fleet.storage
    )
    _units, alike = R.fleet_ranges(n, replace(fleet, storage=held))
    keys = [alike["storage_units", b] for b in ("b1", "b2", "b3")]
    assert keys[0] == keys[1] != keys[2]
    assert len(set(keys)) == 2


def test_a_draw_gets_the_same_battery_power_alone_and_beside_others():
    """What a cable lets through is worked out for the draws with a shortfall only; the others keep the power."""
    import numpy as np

    from services.adequacy.mc import StorageSpec, store_gate

    stores = [
        StorageSpec(b, 10.0, 40.0, 1.0, 1.0, limits=(("cable", np.full(1, 12.0)),))
        for b in ("b1", "b2")
    ]
    gate = store_gate(stores, 0, 1, any_series=False)
    power = np.full(2, 10.0)
    soc = np.array([[30.0, 30.0, 5.0], [20.0, 20.0, 40.0]])
    held = gate(0, power, np.array([15.0, -15.0, 15.0]), soc)
    assert held.tolist() == [[10.0, 10.0, 2.0], [2.0, 10.0, 10.0]]
    # One level for all draws still gives every draw its own answer, with a shortfall in none of them too.
    held = gate(0, power, np.array([15.0, -15.0]), soc[:, :1])
    assert held.tolist() == [[10.0, 10.0], [2.0, 10.0]]
    assert gate(0, power, np.array([-1.0, -1.0]), soc[:, :1]).shape == (2, 2)


def test_a_unit_whose_output_holds_its_outages_gets_none_and_is_not_named():
    from services.adequacy.link_supply import sampled_fleet

    n = _hub(local0="wide")
    n.generators["p_max_pu_includes_outages"] = False
    n.generators.loc["local0", "p_max_pu_includes_outages"] = True
    assert R.ranged_units(n) == {}
    assert R.fleet_ranges(n, sampled_fleet(n))[0] == {}
    assert "assumed_ranges" not in _certificate(n, target=20.0)


def test_an_import_link_without_data_is_not_said_to_never_fail():
    payload = _cert(_run(_cert_network(), _pack("strong_grid", target=100.0))).payload
    assert "import" not in str(payload.get("no_failure_data"))


# ── the certificate from figures given by hand ────────────────────────────


def _by_hand(n, figures, *, storage=(), areas=None, stores_differ=False):
    """``certify`` with ``figures(rates, repairs)`` in the place of the simulation; the study's state and every case."""
    from services.adequacy.copt import CoptUnit

    cases = []
    units = tuple(CoptUnit(g, 100.0, 0.0) for g in ("local0", "local1"))
    side = SimpleNamespace(
        units=units, storage=tuple(storage), stores_differ=stores_differ
    )
    frozen = SimpleNamespace(
        mc_inputs=side,
        zonal_inputs=areas and SimpleNamespace(hub=side, areas=areas),
        mc_pockets=(),
        critical_pockets=(),
    )
    st = SimpleNamespace(
        network=n,
        sections={},
        fixed_plan=None,
        aborted=False,
        certified="unset",
        mc_lole_h="unset",
        mc_draws=500,
        mc_most_draws=None,
        mark=lambda *a, **k: None,
    )

    def once(case):
        g = case.network.generators
        got = figures(g["outage_rate_value"], g["mttr_hours"], case)
        cases.append(case)
        if isinstance(got, tuple):
            case.sections["certification"] = got
            return
        lole = got["lole"]
        payload = {
            "verdict": got["verdict"],
            "confident": got["verdict"] == "pass",
            "lole_h_per_horizon": lole,
            "mc_lole_h": lole,
            "lole_ci": [lole, lole],
            "eue_ci": [0.0, 0.0],
            "horizon_years": 1.0,
            "feeder_bound": None,
            "below_floor": False,
            "min_draws": None,
            **got.get("more", {}),
        }
        case.sections["certification"] = ("ok", payload, got.get("note"))

    R.certify(st, once, lambda _st: (None, frozen))
    return st, cases


def test_a_grid_that_is_not_simulated_stops_no_certificate():
    """Of two grids behind the plan one can have no simulated unit; its area then has no fleet."""
    grid = SimpleNamespace(units=(), storage=())
    areas = (SimpleNamespace(grid=grid), SimpleNamespace(grid=None))
    st, cases = _by_hand(
        _hub(local0="wide"),
        lambda q, h, _c: {"lole": 1.0, "verdict": "pass"},
        areas=areas,
    )
    assert len(cases) == 2
    assert st.sections["certification"][1]["verdict"] == "pass"


def test_every_case_gets_the_repair_time_of_its_end():
    _st, cases = _by_hand(
        _hub(local0="wide"), lambda q, h, _c: {"lole": 1.0, "verdict": "pass"}
    )
    got = [
        c.network.generators.loc["local0", ["outage_rate_value", "mttr_hours"]].tolist()
        for c in cases
    ]
    assert got == [
        [pytest.approx(BAD.out), BAD.hours_to_repair],
        [pytest.approx(GOOD.out), GOOD.hours_to_repair],
    ]


@pytest.mark.parametrize("undecided", ["bad", "good"])
def test_a_case_that_is_not_decided_gives_its_own_reason(undecided):
    def figures(q, _h, _c):
        case = "bad" if q["local0"] == pytest.approx(BAD.out) else "good"
        if case == undecided:
            more = {"undecided": case, "goal": {"verdict": case}}
            return {
                "lole": 5.0,
                "verdict": "inconclusive",
                "more": more,
                "note": "its note",
            }
        return {
            "lole": 5.0,
            "verdict": "pass" if case == "good" else "fail",
            "note": "other",
        }

    st, _cases = _by_hand(_hub(local0="wide"), figures)
    _status, payload, note = st.sections["certification"]
    assert payload["assumed_ranges"]["cause"] == "draws"
    assert (payload["undecided"], payload["goal"], note) == (
        undecided,
        {"verdict": undecided},
        "its note",
    )
    assert st.certified is False


@pytest.mark.parametrize("key, said", [("undecided_by_battery", True), ("undecided_by_start", "why")])  # fmt: skip
@pytest.mark.parametrize("undecided", ["bad", "good", None])
def test_the_two_results_are_the_reason_only_of_the_case_that_says_so(
    undecided, key, said
):
    """BATTERY-RELIEF-2 (B5): the bad case's own flag never explains the good case's or the range's verdict."""

    def figures(q, _h, _c):
        case = "bad" if q["local0"] == pytest.approx(BAD.out) else "good"
        verdict = (
            "inconclusive"
            if case == undecided
            else ("pass" if case == "good" else "fail")
        )
        flag = {key: said}
        more = flag if case == "bad" and undecided != "good" else {}
        return {"lole": 5.0, "verdict": verdict, "more": more, "note": "n"}

    st, _cases = _by_hand(_hub(local0="wide"), figures)
    payload = st.sections["certification"][1]
    assert payload["verdict"] == "inconclusive"
    assert payload.get(key) == (said if undecided == "bad" else None)


def test_a_range_that_decides_clears_the_reasons_of_the_single_cases():
    def figures(q, _h, _c):
        bad = q["local0"] == pytest.approx(BAD.out)
        more = {
            "rare_outages": ["x"],
            "rare_outages_held": True,
            "undecided_by_start": "why",
            "feeder_bound": {"h": 1.0},
        }
        word = "miss" if bad else "pass"
        more |= {"undecided": "u", "goal": {"verdict": word, "held_by": ["x"]}}
        return {
            "lole": 50.0 if bad else 1.0,
            "verdict": "fail" if bad else "pass",
            "more": more,
            "note": "n",
        }

    st, _cases = _by_hand(_hub(local0="wide"), figures)
    _status, payload, note = st.sections["certification"]
    assert payload["verdict"] == "inconclusive" and note is None
    assert "rare_outages" not in payload and "rare_outages_held" not in payload
    assert "undecided_by_start" not in payload
    assert payload["feeder_bound"] is None and "undecided" not in payload
    assert payload["goal"] == {
        "verdict": "not_confident",
        "confident": False,
        "settle_draws": None,
        "settle_reason": "it depends on assumed failure data",
    }


@pytest.mark.parametrize(
    "verdict, certified", [("pass", True), ("fail", False), (None, None)]
)
def test_the_study_takes_the_verdict_and_the_bad_cases_hours(verdict, certified):
    def figures(q, _h, _c):
        return {
            "lole": 7.0 if q["local0"] == pytest.approx(BAD.out) else 3.0,
            "verdict": verdict,
        }

    st, _cases = _by_hand(_hub(local0="wide"), figures)
    assert (st.certified, st.mc_lole_h) == (certified, 7.0)


def test_a_case_without_figures_is_the_studys_own_section():
    def figures(_q, _h, case):
        case.aborted = True
        return ("not_established", None, "stopped in the good case")

    st, _cases = _by_hand(_hub(local0="wide"), figures)
    assert st.sections["certification"] == (
        "not_established",
        None,
        "stopped in the good case",
    )
    assert st.aborted is True and st.certified == "unset"


def _batteries(*mwh):
    from services.adequacy.mc import StorageSpec

    return [StorageSpec(f"b{i}", 10.0, e, 1.0, 1.0) for i, e in enumerate(mwh)]


@pytest.mark.parametrize("mwh, runs", [((20.0, 20.0), 2), ((20.0, 40.0), 4)])
def test_unlike_batteries_turn_every_unit_alone(mwh, runs):
    """Of two units, one alone at its bad end is the other alone at its good one."""
    st, cases = _by_hand(
        _hub(local0="wide", local1="mild"),
        lambda *_a: {"lole": 1.0, "verdict": "pass"},
        storage=_batteries(*mwh),
    )
    assert len(cases) == runs
    said = st.sections["certification"][1]["assumed_ranges"]
    assert said["every_mix"] is (runs == 2)


@pytest.mark.parametrize("mwh, runs", [((20.0, 20.0), 1), ((20.0, 40.0), 3)])
def test_the_check_turns_every_unit_alone_with_unlike_batteries(mwh, runs):
    units = {("generators", x): (A.CLASSES["wide"].range, "wide") for x in "ab"}
    metrics = {"lole_hours": 1.0, "lole_ci": [1.0, 1.0], "eue_ci": [0.0, 0.0]}
    calls = []
    inputs = SimpleNamespace(
        units=(), storage=_batteries(*mwh), nyears=1.0, common_cause=()
    )
    R.check(
        dict(metrics),
        lambda ends: calls.append(ends) or dict(metrics),
        units,
        alike={u: u for u in units},
        goal_of=lambda m: {"verdict": "pass"},
        frozen=FixedPlanSnapshot(inputs),
        stop_event=threading.Event(),
    )
    assert len(calls) == runs


ORDER = "with the fullest battery used first; another order can give fewer hours short"


@pytest.mark.parametrize("differ, runs", [(False, 2), (True, 4)])
def test_batteries_that_reach_unlike_loads_turn_every_unit_alone(differ, runs):
    """E4-38: alike in size, but not in what they reach; their order can turn what an outage does."""
    _st, cases = _by_hand(
        _hub(local0="wide", local1="mild"),
        lambda *_a: {"lole": 1.0, "verdict": "pass"},
        storage=_batteries(20.0, 20.0),
        stores_differ=differ,
    )
    assert len(cases) == runs


def test_a_miss_with_unlike_batteries_says_in_which_order_they_were_used():
    def figures(*_a):
        return {"lole": 9.0, "verdict": "fail", "more": {"store_order": ORDER}}

    st, _cases = _by_hand(_hub(local0="wide"), figures)
    payload = st.sections["certification"][1]
    assert payload["store_order"] == ORDER
    assert payload["assumed_ranges"]["text"] == (
        "Reliability goal not reached, even in the good case of the assumed failure data. This is "
        f"{ORDER}."
    )


@pytest.mark.parametrize("good", ["pass", "inconclusive"])
def test_an_open_verdict_says_nothing_of_the_order_of_the_batteries(good):
    """Only the bad case misses the goal, and the order is a remark on a miss."""

    def figures(rates, *_a):
        if rates["local0"] > 0.1:  # 20 failures a year of 60 h
            return {"lole": 9.0, "verdict": "fail", "more": {"store_order": ORDER}}
        return {"lole": 1.0, "verdict": good}

    st, _cases = _by_hand(_hub(local0="wide"), figures)
    payload = st.sections["certification"][1]
    assert payload["verdict"] == "inconclusive" and "store_order" not in payload
    assert "fullest battery" not in str(payload["assumed_ranges"])


def test_a_miss_shows_the_goal_block_of_the_good_case():
    units = {("generators", "a"): (A.CLASSES["wide"].range, "wide")}

    def metrics(lole):
        return {"lole_hours": lole, "lole_ci": [lole, lole], "eue_ci": [0.0, 0.0]}

    _m, goal, _said = R.check(
        metrics(90.0),
        lambda ends: metrics(40.0),
        units,
        alike={u: u for u in units},
        goal_of=lambda m: {"verdict": "miss", "of": m["lole_hours"]},
        frozen=FixedPlanSnapshot(
            SimpleNamespace(units=(), storage=(), nyears=1.0, common_cause=())
        ),
        stop_event=threading.Event(),
    )
    assert goal == {"verdict": "miss", "of": 40.0}


STOPPED = (
    "Reliability goal not decided: the run was stopped before every case of the assumed failure data was ready. "
    "Run the study again to the end."
)


def _stopped_in_the_good_case(verdict, **more):
    def figures(q, _h, case):
        if q["local0"] == pytest.approx(BAD.out):
            return {"lole": 7.0, "verdict": verdict, "note": "its note", "more": more}
        case.aborted = True
        return ("not_established", None, "stopped")

    st, _cases = _by_hand(_hub(local0="wide"), figures)
    status, payload, note = st.sections["certification"]
    assert (status, st.aborted, st.mc_lole_h) == ("ok", True, 7.0)
    assert payload["stopped"] is True and payload["lole_ci"] == [7.0, 7.0]
    assert "assumed_ranges" not in payload
    return st, payload, note


@pytest.mark.parametrize("before", [False, True])
@pytest.mark.parametrize("verdict", ["pass", "fail"])
def test_a_stop_between_the_cases_keeps_the_figures_that_were_ready(verdict, before):
    """``before``: the ready case is a miss that a stop left with an open period; it is still not the whole range."""
    row = {"period": "2035", "verdict": verdict, "lole_h_per_year": 7.0}
    word = {"pass": "pass", "fail": "miss"}[verdict]
    goal = {"verdict": word, "held_by": ["x"], "stages": [{**row, "verdict": word}]}
    goal["worst_stage"] = goal["stages"][0]
    st, payload, note = _stopped_in_the_good_case(
        verdict,
        goal=goal | {"stopped": before},
        stopped=before,
        stages=[row],
        worst_stage=row,
        rare_outages=["x"],
    )
    assert (payload["verdict"], payload["confident"]) == ("inconclusive", False)
    assert st.certified is False
    assert payload["undecided"] == note == STOPPED
    assert "rare_outages" not in payload
    assert payload["worst_stage"]["verdict"] == "inconclusive"
    assert payload["goal"]["verdict"] == "not_confident"
    assert payload["goal"]["worst_stage"]["verdict"] == "not_confident"
    assert payload["goal"]["stopped"] is True and "held_by" not in payload["goal"]


def test_a_stop_in_the_bad_case_keeps_its_own_reason():
    st, payload, note = _stopped_in_the_good_case(
        "inconclusive", stopped=True, undecided="own"
    )
    assert (payload["verdict"], payload["undecided"], note) == (
        "inconclusive",
        "own",
        "its note",
    )
    assert st.certified is False


def test_a_stop_between_the_cases_without_a_goal_says_so():
    st, payload, note = _stopped_in_the_good_case(None)
    assert payload["verdict"] is None and st.certified is None
    assert note.startswith("its note; the run was stopped before every case")


def test_the_check_keeps_the_case_that_was_ready_before_a_stop():
    bad = {"lole_hours": 7.0, "lole_ci": [6.0, 8.0], "eue_ci": [1.0, 2.0]}

    def goal_of(m):
        return {"verdict": "pass", "range_h": m["lole_ci"], "held_by": ["x"]}

    metrics, goal = R.stopped_short(bad, None, goal_of)
    assert metrics == bad
    assert (goal["verdict"], goal["stopped"]) == ("not_confident", True)
    assert goal["undecided"] == STOPPED and "held_by" not in goal
    # The hours shown are those at the average of a plant's joint failures.
    shown = {"lole_hours": 5.0, "lole_ci": [4.0, 6.0], "eue_ci": [0.5, 1.0]}
    metrics, _goal = R.stopped_short(bad, shown, goal_of)
    assert (metrics["lole_hours"], list(metrics["lole_ci"])) == (5.0, [4.0, 8.0])
    # No goal, no verdict; a stop within the case itself keeps its own words.
    assert R.stopped_short(bad, None, lambda m: None) == ({**bad, "stopped": True}, None)  # fmt: skip
    own = {"verdict": "not_confident", "stopped": True, "undecided": "own"}
    assert R.stopped_short(bad, None, lambda m: own)[1] == own
    # Undecided at the last look, not by a stop: the case that is missing is the reason.
    late = {"verdict": "not_confident", "settle_reason": "x"}
    got = R.stopped_short(bad, None, lambda m: late)[1]
    assert (got["stopped"], got["undecided"]) == (True, STOPPED)
    missed = {"verdict": "miss", "stopped": True}
    assert R.stopped_short(bad, None, lambda m: missed)[1]["undecided"] == STOPPED


def test_the_periods_of_a_stopped_check_show_the_average_case():
    def goal_of(m):
        h = m["lole_hours"]
        row = {"period": "2035", "verdict": "pass", "lole_h_per_year": h, "lole_ci_h_per_year": [h - 1, h + 1]}  # fmt: skip
        return {"verdict": "pass", "stages": [row], "worst_stage": row}

    def metrics(h):
        return {"lole_hours": h, "lole_ci": [h - 1, h + 1], "eue_ci": None}

    _m, goal = R.stopped_short(metrics(7.0), metrics(5.0), goal_of)
    assert goal["worst_stage"]["lole_h_per_year"] == 5.0
    assert goal["worst_stage"]["verdict"] == "not_confident"


def test_an_undecided_case_and_a_stop_name_the_case_that_is_missing():
    _st, payload, note = _stopped_in_the_good_case("inconclusive", undecided="own")
    assert payload["undecided"] == note == STOPPED


def test_a_good_case_that_fails_is_no_stop():
    """The section says why; the bad case's figures alone would hide it."""

    def figures(q, _h, _case):
        if q["local0"] == pytest.approx(BAD.out):
            return {"lole": 7.0, "verdict": "pass"}
        return ("not_established", None, "MC failed")

    st, _cases = _by_hand(_hub(local0="wide"), figures)
    assert st.sections["certification"] == ("not_established", None, "MC failed")


def test_the_draws_of_a_case(monkeypatch):
    """The bad case misses the goal and the good one reaches it: the verdict is open. Which unit decides is asked with
    ``SIDE_DRAWS`` at most, the two cases themselves with ``CASE_DRAWS``, and one that misses the goal in one period
    stops at ``MISS_DRAWS`` for the others. The user's own number counts where it is higher."""
    asked, once = [], S._stage_mc_certify
    monkeypatch.setattr(
        S,
        "_stage_mc_certify",
        lambda st: (asked.append((st.mc_most_draws, st.mc_miss_limit)), once(st)),
    )
    hub = _hub(local0="wide", local1="wide")
    assert _certificate(hub, target=20.0)["verdict"] == "inconclusive"
    assert asked[:2] == [(R.CASE_DRAWS, R.MISS_DRAWS)] * 2 and asked[2:]
    assert set(asked[2:]) == {(R.SIDE_DRAWS, R.MISS_DRAWS)}

    asked.clear()
    for name in ("CASE_DRAWS", "SIDE_DRAWS", "MISS_DRAWS"):
        monkeypatch.setattr(R, name, 600)
    _run(hub, _pack(target=20.0), mc_draws=1000)
    assert set(asked) == {(1000, 1000)}


@pytest.mark.parametrize(
    "ranged, carrier, said", [(True, "diesel", True), (True, "wood", False), (False, "diesel", False)]
)  # fmt: skip
def test_the_preview_says_where_a_check_can_need_many_years(ranged, carrier, said):
    """Assumed failure data and generators that have to start: said before the study, since it can take an hour."""
    from services.adequacy.eh_readiness import eh_readiness

    n = _hub(**({"local0": "diesel_engine"} if ranged else {}))
    n.generators["carrier"] = ["wood", "wood", "wood"]
    n.generators.loc["local0", "carrier"] = carrier
    n.generators["start_failure_rate"] = float("nan")
    n.generators.loc["local0", "p_nom_extendable"] = True  # not sized yet
    got = eh_readiness(n, _pack(target=3.0), budget_solves=5)
    assert got.get("many_years", False) is said
