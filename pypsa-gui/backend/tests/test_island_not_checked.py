# ruff: noqa: F811  (the `project` fixture is imported)
"""An island study that checked nothing never reads as a pass (owner finding "False passes", GK A M1-M5).

The rule is ``services.solver.island.not_checked_reason``. The cases run through the real ``island_study`` on
the I2 hand network (10 MW load of which 5 MW critical, an extendable battery), then through every reader of
the stored study: the scorecard, the report, the workbook's key figure and ``GET /island``."""

from __future__ import annotations

import copy
import json

import pandas as pd
import pypsa
import pytest
from fastapi import HTTPException

from services import campus_electrical_service as ce
from services import project_registry
from services.adequacy import grid_readiness as G
from services.campus_island_report import NOT_CHECKED_WORDS, island_report
from services.solver import island as I
from tests.test_campus_island_service import _config, project, user_and_db  # noqa: F401
from tests.test_grid_readiness import PROFILE, _project, _rows
from tests.test_island_rows import _genset, _hub, _seamless, _units

FIXED = (
    "every battery and generator the island limits could size has a fixed size, so the study applied no "
    "island limit. Let one of them be sized, then run the study again."
)
STAGED = (
    "Not checked: the cost-of-islanding study runs on projects with one planning period, and this one has "
    "stages 2027, 2030 and 2035."
)


def _study(n=None, units=None, **kw):
    return I.island_study(
        _hub(load=5.0, crit=5.0) if n is None else n, _seamless(units or _units()), **kw
    )


def _fixed_hub():
    n = _hub(load=5.0, crit=5.0)
    n.storage_units["p_nom_extendable"] = False
    n.storage_units["p_nom"] = 50.0
    return n


def _assert_nothing_claimed(study, *, sc="seamless"):
    """M4: no objective, no binding rows, no cost."""
    v = study["variants"][sc]
    assert (
        v["status"] == I.NOT_CHECKED and v["objective"] is None and not v.get("binding")
    )
    assert (
        sc not in study["cost_of_island_capability"]
        and study["cost_of_seamless"] is None
    )


# ── the rule, through the real study (M1, M8) ───────────────────────────────


def test_a_checked_study_is_ok_and_priced():
    out = _study()
    assert out["variants"]["seamless"]["status"] == "ok"
    assert out["cost_of_island_capability"]["seamless"] == pytest.approx(
        1000.0, abs=1e-3
    )


def test_a_study_of_fixed_sizes_checked_nothing_and_names_the_units():
    out = _study(_fixed_hub())
    _assert_nothing_claimed(out)
    assert out["variants"]["seamless"]["reason"] == f"{FIXED} Fixed: \u201cBESS\u201d."
    assert out["variants"]["baseline"]["status"] == "ok"


def test_a_unit_the_network_lacks_is_named():
    out = _study(units=_units(gensets={"diesel_1": _genset()}))
    _assert_nothing_claimed(out)
    reason = out["variants"]["seamless"]["reason"]
    assert (
        "(generator), which the network does not have" in reason
        and "iesel 1\u201d" in reason
    )
    assert "diesel_1" not in reason


def test_a_site_with_no_critical_load_checked_nothing():
    units = {k: v for k, v in _units().items() if k != "crit"}
    out = _study(units=units)
    _assert_nothing_claimed(out)
    assert "no critical load" in out["variants"]["seamless"]["reason"]


def test_a_time_limited_solve_proves_nothing():
    """Linopy calls a solve that hit its time limit ``ok``; only the condition tells."""

    def limited(c, fn, **kw):
        return c.optimize(
            solver_name="highs",
            extra_functionality=fn,
            solver_options={"time_limit": 1e-9},
            **kw,
        )

    out = _study(solve=limited)
    assert out["variants"]["seamless"]["condition"] == "time_limit"
    _assert_nothing_claimed(out)
    assert "hit the time limit" in out["variants"]["seamless"]["reason"]


def test_an_unfinished_baseline_leaves_the_checked_scenario_without_a_cost():
    ended = []

    def solve(c, fn, **kw):
        I._default_solve(c, fn, **kw)
        ended.append(1)
        return ("ok", "time_limit" if len(ended) == 1 else "optimal")

    out = _study(solve=solve)
    assert out["variants"]["baseline"]["status"] == I.NOT_CHECKED
    assert (
        out["variants"]["seamless"]["status"] == "ok"
        and out["cost_of_island_capability"] == {}
    )


# ── each clause on its own: dropping any one must fail here ─────────────────

CHECKED = {
    "status": "ok",
    "condition": "optimal",
    "facts": {"critical_loads": ["crit"], "missing": {}},
}


def _with(**facts):
    return {**CHECKED, "facts": {**CHECKED["facts"], **facts}}


def test_a_variant_that_holds_every_clause_is_checked():
    assert I.not_checked_reason(CHECKED) is None
    assert I.not_checked_reason(_with(missing=None)) is None
    assert (
        I.not_checked_reason(_with(missing={"genset": []}, not_built=["bess_new"]))
        is None
    )


@pytest.mark.parametrize(
    "variant, words",
    [
        (_with(periods={"None": {"critical_peak_mw": 0.0}}), "ask for 0 MW"),
        ({**CHECKED, "status": "warning"}, "did not finish"),
        ({**CHECKED, "condition": "suboptimal"}, "did not converge"),
        ({**CHECKED, "condition": None}, "did not record how its solve ended"),
        ({**CHECKED, "status": "aborted", "condition": None}, "did not finish"),
        (
            {**CHECKED, "condition": "infeasible"},
            "did not finish",
        ),  # "ok" beside it proves nothing
        ({**CHECKED, "facts": ["not", "a", "record"]}, "recorded no island limits"),
        ({**CHECKED, "facts": None}, "recorded no island limits"),
        ({**CHECKED, "facts": {}}, "recorded no island limits"),
        (_with(skipped=I.NOTHING_EXTENDABLE), "has a fixed size"),
        (
            _with(skipped=I.NOTHING_EXTENDABLE, fixed=[]),
            "has none of the batteries and generators",
        ),
        (_with(skipped="a design check"), "could not size any battery"),
        (_with(critical_loads=[]), "no critical load"),
        (
            _with(missing={"bess": ["bess_new"]}),
            "(grid-forming battery), which the network does not have",
        ),
    ],
)
def test_each_clause_alone_makes_a_variant_not_checked(variant, words):
    assert words in I.not_checked_reason(variant)


@pytest.mark.parametrize(
    "variant",
    [
        {"status": "refused", "reason": "x"},
        {"status": "warning", "condition": "infeasible"},
        {"status": "warning", "condition": "infeasible_or_unbounded"},
        {"status": "infeasible"},
        {"status": "infeasible", "condition": "error"},
    ],
)
def test_a_refused_or_infeasible_variant_keeps_its_own_verdict(variant):
    assert I.not_checked_reason(variant) is None


def test_a_study_stored_before_the_rule_reads_the_same_and_settling_twice_changes_nothing():
    v = _with(skipped=I.NOTHING_EXTENDABLE)
    old = {
        "variants": {
            "baseline": {"status": "ok", "condition": "optimal", "objective": 10.0},
            "seamless": {**v, "objective": 10.0, "binding": []},
            "ups_bridged": {**CHECKED, "objective": 12.0, "binding": []},
        },
        "cost_of_island_capability": {"seamless": 0.0, "ups_bridged": 2.0},
        "cost_of_seamless": -2.0,
    }
    before = copy.deepcopy(old)
    once = I.settled_study(old)
    assert old == before  # a copy: the stored study is not rewritten
    _assert_nothing_claimed(once)
    assert once["cost_of_island_capability"] == {"ups_bridged": 2.0}
    assert I.settled_study(once) == once
    assert I.settled_study(None) is None


# ── a refusal's limit in words ──────────────────────────────────────────────


@pytest.mark.parametrize(
    "raw, words",
    [
        (
            "Island-n1-up-bess_new: short by 2.5 with nothing this solve can size",
            "Island N-1: loss of BESS new, upward reserve\u201d is short by 2.5 MW,",
        ),
        (
            "Island-e5-up: short by 1 with nothing this solve can size",
            "Island: loss of the PV output, upward reserve",
        ),
        (
            "Island-min-load-g_1: short by 1 with nothing this solve can size",
            "Island min load g 1\u201d is short by 1 MW,",
        ),
        (
            "Island-ups-bridge-ups_1: short by 0.5 with nothing this solve can size",
            "\u201cIsland: UPS bridging, UPS 1\u201d is short by 0.5 MWh,",
        ),
        (
            "Island-rocof-up: short by 3 with nothing this solve can size",
            "\u201cIsland rocof up\u201d is short by 3, and",
        ),
    ],
)
def test_a_refusal_names_its_limit_in_words(raw, words):
    got = I.refusal_words(raw)
    assert words in got and "Island-" not in got


def test_another_refusal_reads_as_it_is():
    assert (
        I.refusal_words("sustained_h (9 h) is longer than the period")
        == "sustained_h (9 h) is longer than the period"
    )


# ── the scorecard (M2, M3) ──────────────────────────────────────────────────

FAIL = {
    "status": "fail",
    "buses": {"fuel_bus": {"status": "fail", "need_mwh": 600.0, "have_mwh": 100.0}},
}
NO_TANK = {
    "status": "fail",
    "buses": {"fuel_bus": {"status": "no store", "need_mwh": 600.0}},
}
UNFED = {"status": "not checked", "reason": "the gensets have no fuel bus"}


def _card(tmp_path, variant):
    d, n = _project(tmp_path, "eh_datacenter")
    if variant is not None:
        (d / "campus_electrical").mkdir()
        (d / "campus_electrical" / "island_study.json").write_text(
            json.dumps(
                {
                    "variants": {
                        "baseline": {"status": "ok", "condition": "optimal"},
                        "ups_bridged": variant,
                    }
                }
            )
        )
    rows = _rows(G.grid_readiness(d, n, PROFILE))
    return rows["ride_through:ups_bridged"], rows["fuel_on_site"]


def test_a_study_of_fixed_sizes_reads_unknown_on_the_scorecard(tmp_path):
    ride, fuel = _card(
        tmp_path, _with(skipped=I.NOTHING_EXTENDABLE, fixed=["bess_new"])
    )
    assert (ride["verdict"], ride["project_value"]) == ("unknown", None)
    assert ride["note"] == f"Not checked: {FIXED} Fixed: \u201cBESS new\u201d."
    assert (fuel["verdict"], fuel["note"]) == (
        "unknown",
        "Not checked: the island study applied no island limit. The \u201cIsland ride-through\u201d line says why.",
    )


def test_the_fuel_line_names_a_refused_limit_in_words(tmp_path):
    """Every scenario refused: the note gives the reason, never the limit's engine name."""
    raw = "Island-n1-up-bess_new: short by 2.5 with nothing this solve can size"
    ride, fuel = _card(tmp_path, {"status": "refused", "reason": raw})
    assert ride["verdict"] == "fail" and fuel["verdict"] == "unknown"
    assert fuel["note"] == f"Not checked: {I.refusal_words(raw)}"
    assert "Island-" not in fuel["note"] and "2.5 MW" in fuel["note"]


def test_the_fuel_line_starts_each_refusal_with_a_capital(tmp_path):
    """Two scenarios refused for different reasons."""
    d, n = _project(tmp_path, "eh_datacenter")
    config = json.loads((d / "island_config.json").read_text())
    config["requirements"]["scenarios"] = ["seamless", "ups_bridged"]
    (d / "island_config.json").write_text(json.dumps(config))
    raw = "Island-n1-up-bess_new: short by {} with nothing this solve can size"
    stored = {
        "variants": {
            sc: {"status": "refused", "reason": raw.format(short)}
            for sc, short in (("seamless", 2.5), ("ups_bridged", 4.0))
        }
    }
    (d / "campus_electrical").mkdir()
    (d / "campus_electrical" / "island_study.json").write_text(json.dumps(stored))
    note = _rows(G.grid_readiness(d, n, PROFILE))["fuel_on_site"]["note"]
    assert note.startswith("Not checked: the limit \u201c")
    assert "short by 2.5 MW, " in note and "short by 4.0 MW, " in note
    assert "would close it. The limit \u201c" in note


def test_a_long_list_of_units_names_five_and_counts_the_rest():
    names = [f"g_{i}" for i in range(7)]
    fixed = I.not_checked_reason(_with(skipped=I.NOTHING_EXTENDABLE, fixed=names))
    gone = I.not_checked_reason(_with(missing={"genset": names}))
    for reason in (fixed, gone):
        assert (
            "4\u201d" in reason and "5\u201d" not in reason and " and 2 more" in reason
        )
    five = I.not_checked_reason(_with(skipped=I.NOTHING_EXTENDABLE, fixed=names[:5]))
    assert "4\u201d" in five and "more" not in five


def test_a_stored_study_with_no_facts_is_no_pass(tmp_path):
    ride, _ = _card(tmp_path, {"status": "ok", "condition": "optimal"})
    assert ride["verdict"] == "unknown" and "Run the study again" in ride["note"]


@pytest.mark.parametrize(
    "fuel, words",
    [
        (FAIL, "needs 600 MWh and holds 100 MWh"),
        (NO_TANK, "needs 600 MWh and has no tank"),
    ],
)
def test_a_known_fuel_shortfall_fails_both_lines(tmp_path, fuel, words):
    for row in _card(tmp_path, _with(fuel=fuel)):
        assert (
            row["verdict"] == "fail"
            and words in row["note"]
            and "fuel_bus" not in row["note"]
        )


@pytest.mark.parametrize(
    "variant, why",
    [
        (_with(critical_loads=[], fuel=FAIL), "no critical load"),
        ({**_with(fuel=FAIL), "condition": "time_limit"}, "hit the time limit"),
    ],
)
def test_an_unchecked_study_with_a_known_shortfall_fails_both_lines(
    tmp_path, variant, why
):
    """A tank that is too small is arithmetic, however the solve ended (GK A on #3078)."""
    ride, fuel = _card(tmp_path, variant)
    assert (ride["verdict"], ride["project_value"]) == ("fail", "fuel too small")
    short, _, rest = ride["note"].partition(". The rest was not checked: ")
    assert "holds 100 MWh" in short and why in rest
    assert fuel["verdict"] == "fail" and "holds 100 MWh" in fuel["note"]
    out = I.settled_study({"variants": {"ups_bridged": variant}})
    assert out["variants"]["ups_bridged"]["objective"] is None


RULE = {"rule": I.IF.FUEL_RULE}
PIPED = {
    **RULE,
    "status": "row",
    "buses": {"f": {"status": "pipeline", "need_mwh": 300}},
    "unchecked": [],
}


def _sized(have, solved=True):
    """A fuel bus that needs 300 MWh, with a tank the study sized."""
    return {"status": "row", "need_mwh": 300, "have_mwh": have, "solved": solved}


@pytest.mark.parametrize(
    "fuel, verdict, words",
    [
        (  # stored when a tank counted down to its floor and beyond (E4-19)
            {"status": "row", "buses": {"f": {"status": "pass"}}, "unchecked": []},
            "unknown",
            "counted only the fuel an outage can use. Run the study again",
        ),
        (
            {
                **RULE,
                "status": "row",
                "buses": {"f": {"status": "pass"}},
                "unchecked": [],
            },
            "pass",
            "The fuel tank is large enough, when full, for the critical load's peak for ",
        ),
        (  # stored before the list was written: which generators have a tank is not known
            {"status": "row", "buses": {"f": {"status": "pass"}}},
            "unknown",
            "Run the study again",
        ),
        (  # the study sized the tank; the project's own one covers the need
            {
                **RULE,
                "status": "row",
                "buses": {"f": _sized(300)},
                "unchecked": [],
            },
            "pass",
            "large enough, when full",
        ),
        (  # the solver's round-off is no shortfall
            {
                **RULE,
                "status": "row",
                "buses": {"f": _sized(299.9999)},
                "unchecked": [],
            },
            "pass",
            "large enough, when full",
        ),
        (
            {"status": "row", "buses": {"f": _sized(0)}, "unchecked": []},
            "fail",
            "needs 300 MWh and the project's own tank is sized for 0 MWh, so the study had to enlarge it",
        ),
        (  # known, whatever else was not checked
            {"status": "row", "buses": {"f": _sized(0)}, "unchecked": ["diesel_1"]},
            "fail",
            "sized for 0 MWh",
        ),
        (
            {"status": "row", "buses": {"f": _sized(0, False)}, "unchecked": []},
            "unknown",
            "Not checked: the project has no current solve, so the size of its own tank on the fuel bus \u201cF\u201d is not "
            "known. Solve the project, then run the study again.",
        ),
        (
            {
                "status": "row",
                "buses": {"f": _sized(0, False), "g": _sized(0, False)},
                "unchecked": [],
            },
            "unknown",
            "so the sizes of its own tanks on the fuel buses \u201cF\u201d, \u201cG\u201d are not known.",
        ),
        (  # a fixed tank that covers the need does so without a solve
            {
                **RULE,
                "status": "row",
                "buses": {"f": _sized(300, False)},
                "unchecked": [],
            },
            "pass",
            "large enough, when full",
        ),
        (  # stored before the project's own size was
            {
                "status": "row",
                "buses": {"f": {"status": "row", "need_mwh": 300}},
                "unchecked": [],
            },
            "unknown",
            "the size of the project's own fuel tank. Run the study again",
        ),
        (
            {"status": "row", "buses": {"f": _sized(None)}, "unchecked": []},
            "unknown",
            "the size of the project's own fuel tank. Run the study again",
        ),
        (  # stored before the study recorded whether the project was solved
            {
                "status": "row",
                "buses": {"f": {"status": "row", "need_mwh": 300, "have_mwh": 0}},
                "unchecked": [],
            },
            "unknown",
            "the size of the project's own fuel tank. Run the study again",
        ),
        (
            {
                "status": "row",
                "buses": {"f": {"status": "pass"}},
                "unchecked": ["diesel_1"],
            },
            "unknown",
            "has no fuel tank in the model",
        ),
        (UNFED, "unknown", "have no fuel tank in the model"),
        (
            {**PIPED, "status": "pipeline"},
            "unknown",
            "Not checked: power and frequency hold. The fuel for the hours asked for is not checked, because it "
            "comes by pipeline",
        ),
        (  # the user states that the pipeline holds
            {**PIPED, "buses": {"f": {"status": "pipeline held", "need_mwh": 300}}},
            "pass",
            "The pipeline is stated to hold for the ",
        ),
        (
            {"status": "not checked", "reason": I.NO_GENSETS},
            "unknown",
            "none of the island's generators",
        ),
    ],
)
def test_the_fuel_line_says_what_the_study_found(tmp_path, fuel, verdict, words):
    ride, row = _card(tmp_path, _with(fuel=fuel))
    assert ride["verdict"] == "pass"  # the fuel line alone carries it (M3)
    assert ("Fuel on site" in ride["note"]) == (verdict == "fail")
    assert row["verdict"] == verdict and words in row["note"]


def test_a_study_without_the_scenario_is_no_study_of_it(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    (d / "campus_electrical").mkdir()
    stored = {"variants": {"baseline": {"status": "ok", "condition": "optimal"}}}
    (d / "campus_electrical" / "island_study.json").write_text(json.dumps(stored))
    rows = _rows(G.grid_readiness(d, n, PROFILE))
    for row in (rows["ride_through:ups_bridged"], rows["fuel_on_site"]):
        assert (row["verdict"], row["note"]) == ("unknown", f"{G.NO_ISLAND_STUDY}.")


@pytest.mark.parametrize(
    "extra, words",
    [
        ({}, "infeasible"),
        ({"condition": "infeasible_or_unbounded"}, "infeasible_or_unbounded"),
        ({"condition": "infeasible_or_unbounded", "reason": "Why."}, "Why"),
    ],
)
def test_a_failed_case_gives_its_reason_else_how_it_ended(tmp_path, extra, words):
    ride, _ = _card(tmp_path, {"status": "infeasible", **extra})
    assert ride["verdict"] == "fail" and ride["note"].endswith(
        f"case: {words}. The study is the stored one, re-run it after a network edit."
    )


def test_an_infeasible_study_does_not_read_as_no_study(tmp_path):
    """The tank may grow to 100 MWh and 300 are needed: the study ran, and found no plan."""
    n, config = _fuelled(
        {"e_nom_extendable": True, "e_nom_max": 100.0, "capital_cost": 1.0}
    )
    variant = I.island_study(n, config)["variants"]["seamless"]
    assert variant["condition"] in I.INFEASIBLE and not variant.get("reason")
    ride, fuel = _card(tmp_path, variant)
    assert (ride["verdict"], fuel["verdict"]) == ("fail", "unknown")
    assert fuel["note"] == (
        "Not checked: the island study found no plan that meets the island limits, so there is no fuel "
        "use to check. The fuel on site can itself be the reason."
    )
    (tmp_path / "refused").mkdir()
    _, fuel = _card(tmp_path / "refused", {"status": "refused"})
    assert "recorded no reason" in fuel["note"]


def test_checked_facts_without_a_fuel_record_are_no_fuel_pass(tmp_path):
    ride, fuel = _card(tmp_path, _with(fuel=None))
    assert (ride["verdict"], fuel["verdict"]) == ("pass", "unknown")


@pytest.mark.parametrize("source, assumed", [("datasheet", False), ("assumed", True)])
def test_the_fuel_line_says_whether_the_hours_are_assumed(tmp_path, source, assumed):
    d, n = _project(tmp_path, "eh_datacenter")
    config = json.loads((d / "island_config.json").read_text())
    config["requirements"]["fuel_autonomy_h"]["source"] = source
    (d / "island_config.json").write_text(json.dumps(config))
    row = _rows(G.grid_readiness(d, n, PROFILE))["fuel_on_site"]
    assert row["assumed"] is assumed


def test_the_fuel_line_without_a_study_is_unknown(tmp_path):
    ride, fuel = _card(tmp_path, None)
    assert ride["note"] == fuel["note"] == f"{G.NO_ISLAND_STUDY}."
    assert fuel["verdict"] == "unknown"


def test_no_fuel_line_when_no_autonomy_is_asked_for(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    config = json.loads((d / "island_config.json").read_text())
    del config["requirements"]["fuel_autonomy_h"]
    (d / "island_config.json").write_text(json.dumps(config))
    (d / "campus_electrical").mkdir()
    stored = {"variants": {"ups_bridged": CHECKED}}
    (d / "campus_electrical" / "island_study.json").write_text(json.dumps(stored))
    rows = _rows(G.grid_readiness(d, n, PROFILE))
    assert "fuel_on_site" not in rows
    assert rows["ride_through:ups_bridged"]["verdict"] == "pass"


def test_a_generator_with_no_fuel_bus_beside_a_fed_one_is_recorded():
    """The tank row holds for the fed genset only, so the other one's fuel stays unchecked."""
    from tests.test_island_rows import _island, _net, _solve

    n = _net(bess=False, gensets=[("g2", 25.0)])
    n.add("Bus", "fuel")
    n.add(
        "Link",
        "g",
        bus0="fuel",
        bus1="site",
        p_nom=25.0,
        efficiency=0.4,
        marginal_cost=1000.0,
    )
    n.add(
        "Store",
        "tank",
        bus="fuel",
        e_nom_extendable=True,
        capital_cost=1.0,
        e_cyclic=True,
    )
    units = {
        "crit": {"kind": "load", "critical": True},
        "g": _genset(),
        "g2": _genset(),
    }
    n = _solve(n, _island(units=units, k=0, fuel_h=1.0))
    assert n._island_facts["fuel"]["status"] == "row" and n._island_facts["fuel"][
        "unchecked"
    ] == ["g2"]


# ── a staged project ────────────────────────────────────────────────────────


def test_a_staged_project_reads_its_stages_on_the_scorecard(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter_staged")
    years = [int(y) for y in n.investment_periods]
    rows = _rows(G.grid_readiness(d, n, PROFILE))
    note = rows["ride_through:ups_bridged"]["note"]
    assert (
        note
        == rows["fuel_on_site"]["note"]
        == f"Not checked: {I.multi_period_reason(years)}"
    )
    assert rows["ride_through:ups_bridged"]["verdict"] == "unknown"


@pytest.mark.parametrize(
    "fuel",
    [FAIL, {"status": "row", "buses": {"f": {"status": "pass"}}, "unchecked": []}],
)
def test_a_staged_project_reads_no_result_of_an_older_study(tmp_path, fuel):
    d, n = _project(tmp_path, "eh_datacenter_staged")
    (d / "campus_electrical").mkdir()
    (d / "campus_electrical" / "island_study.json").write_text(
        json.dumps({"variants": {"ups_bridged": _with(fuel=fuel)}})
    )
    rows = _rows(G.grid_readiness(d, n, PROFILE))
    why = (
        f"Not checked: {I.multi_period_reason([int(y) for y in n.investment_periods])}"
    )
    for row in (rows["ride_through:ups_bridged"], rows["fuel_on_site"]):
        assert (row["verdict"], row["project_value"], row["note"]) == (
            "unknown",
            None,
            why,
        )
    settled = I.settled_study(
        {"variants": {"ups_bridged": _with(fuel=fuel)}}, refused="Staged."
    )
    assert settled["variants"]["ups_bridged"]["facts"] is None


def test_the_staged_sentence():
    assert str(I.IslandMultiPeriodRefusal([2027, 2030, 2035])) == STAGED
    assert I.multi_period_reason([2027, 2030]).endswith("has stages 2027 and 2030.")
    assert I.multi_period_reason([2027]).endswith("is set up in stages (2027).")


def _stage(project):
    """The saved project with three stages, never solved: only its snapshots say so."""
    path = project_registry.project_dir(project) / "network.nc"
    n = _hub(load=10.0)
    n.set_snapshots(pd.DatetimeIndex(n.snapshots))
    n.investment_periods = [2027, 2030, 2035]
    n.export_to_netcdf(str(path))


def test_the_route_says_why_the_study_does_not_run_and_the_run_refuses_in_the_same_words(
    project,
):
    ce.save_island(project, _config())
    assert ce.get_island(project)["study_refusal"] is None
    _stage(project)
    said = ce.get_island(project)[
        "study_refusal"
    ]  # the new file, not the remembered one
    assert said == {
        "error_kind": "island_study_multi_period_unsupported",
        "message": STAGED,
        "years": [2027, 2030, 2035],
    }
    with pytest.raises(HTTPException) as exc:
        ce.run_island_study(project)
    assert exc.value.status_code == 422 and exc.value.detail == said


def test_a_project_whose_network_cannot_be_read_still_opens(project):
    ce.save_island(project, _config())
    path = project_registry.project_dir(project) / "network.nc"
    path.write_bytes(b"not a network")
    assert ce.get_island(project)["study_refusal"] is None
    path.unlink()
    assert ce.get_island(project)["study_refusal"] is None


# ── the route, the report and the workbook (M4, M5) ─────────────────────────


def _table(project, tid):
    table = next(t for t in island_report(project)["tables"] if t["id"] == tid)
    return table["columns"], {r[0]: r for r in table["rows"]}


def test_the_report_says_not_checked_with_its_reason_and_no_cost(project):
    path = project_registry.project_dir(project) / "network.nc"
    n = _hub(load=10.0, gensets=[("g", 20.0)])
    n.storage_units["p_nom_extendable"] = False
    n.storage_units["p_nom"] = 50.0
    n.export_to_netcdf(str(path))
    ce.save_island(project, _config())
    ce.run_island_study(project)
    columns, rows = _table(project, "costs")
    assert columns == [
        "scenario",
        "status",
        "objective",
        "cost of island capability",
        "reason",
    ]
    status, objective, cost, reason = rows["seamless"][1:]
    assert (status, objective, cost) == ("Not checked", None, None)
    assert reason.startswith(
        "Every battery and generator the island limits could size has a fixed size"
    )
    assert reason.endswith(".") and "_" not in reason
    _, binding = _table(project, "binding")
    assert binding["seamless"][1:] == [NOT_CHECKED_WORDS, None, None]
    assert not any(
        t["id"] == "facts" and t["rows"] for t in island_report(project)["tables"]
    )
    study = ce.get_island(project)["study"]
    assert (
        study["variants"]["seamless"]["status"] == I.NOT_CHECKED
        and study["cost_of_island_capability"] == {}
    )


@pytest.mark.parametrize(
    "variant, status, reason",
    [
        (
            {
                "status": "refused",
                "reason": "Island-e5-up: short by 1 with nothing this solve can size",
            },
            "Refused",
            "The limit \u201cIsland: loss of the PV output, upward reserve\u201d is short by 1 MW, and this study can size "
            "nothing that would close it.",
        ),
        (
            {"status": "warning", "condition": "infeasible"},
            "Infeasible",
            "No plan within the allowed sizes meets the island limits.",
        ),
        (
            {**_with(fuel=NO_TANK), "objective": 5.0},
            "Fuel too small",
            "The fuel bus \u201cFuel bus\u201d needs 600 MWh and has no tank.",
        ),
    ],
)
def test_the_report_gives_each_other_outcome_as_a_sentence(
    project, variant, status, reason
):
    ce.save_island(project, _config())
    _, study_path = ce._island_paths(project)
    study_path.parent.mkdir(parents=True, exist_ok=True)
    study_path.write_text(
        json.dumps(
            {
                "scenarios": ["seamless"],
                "cost_of_island_capability": {},
                "variants": {
                    "baseline": {
                        "status": "ok",
                        "condition": "optimal",
                        "objective": 1.0,
                    },
                    "seamless": variant,
                },
            }
        )
    )
    _, rows = _table(project, "costs")
    assert (rows["seamless"][1], rows["seamless"][4]) == (status, reason)


def test_the_workbook_key_figure_says_not_checked(monkeypatch):
    from types import SimpleNamespace

    from services import campus_island_report
    from services.results_workbook import views_grid
    from services.results_workbook.views import HORIZON

    monkeypatch.setattr(views_grid, "_is_hub", lambda p: True)
    monkeypatch.setattr(ce, "get_island", lambda p: {"study_at": None})
    monkeypatch.setattr(
        campus_island_report,
        "island_report",
        lambda p: {
            "tables": [
                {
                    "id": "costs",
                    "group": "study",
                    "title": "Cost of island capability",
                    "columns": [
                        "scenario",
                        "status",
                        "objective",
                        "cost of island capability",
                        "reason",
                    ],
                    "rows": [
                        ["seamless", NOT_CHECKED_WORDS, None, None, "Why."],
                        ["planned", "ok", 5.0, 2.0, None],
                    ],
                }
            ]
        },
    )
    keys = {
        k.label: k.by[HORIZON]
        for k in views_grid._island(SimpleNamespace(name="r"), object()).keys
    }
    assert keys["Cost of island capability \u2014 seamless"] == "Not checked"
    assert keys["Cost of island capability \u2014 planned"] == 2.0


# ── what the reviews of this change found ───────────────────────────────────


def test_a_malformed_stored_study_is_no_result_and_no_error():
    assert I.settled_study(["x"]) is None
    assert I.settled_study({"variants": ["x"]})["variants"] == {}
    out = I.settled_study({"variants": {"seamless": "x"}, "cost_of_seamless": 0.0})
    _assert_nothing_claimed(out)


FUEL_FAIL = {"status": "fail", "buses": {"gas": {"status": "no store", "need_mwh": 5}}}

ODD = {
    "missing is a list": {"facts": {"missing": ["x"]}},
    "missing names a number": {"facts": {"missing": {"genset": 3}}},
    "missing names a list": {"facts": {"missing": {"genset": [["x"]]}}},
    "fixed is a number": {"facts": {"skipped": "nothing", "fixed": 4}},
    "skipped is a list": {"facts": {"skipped": ["x"]}},
    "periods is a list": {"facts": {"periods": ["x"]}},
    "a period is text": {"facts": {"periods": {"None": "x"}}},
    "a peak is text": {"facts": {"periods": {"None": {"critical_peak_mw": "x"}}}},
    "a sized bus has no need": {
        "facts": {"fuel": {"status": "row", "buses": {"gas": {"status": "row"}}}}
    },
    "a tank size is text": {
        "facts": {
            "fuel": {
                "status": "row",
                "buses": {"gas": {"status": "row", "need_mwh": 5, "have_mwh": "x"}},
            }
        }
    },
    "a number no float holds": {"objective": 10**400},
    "a need no float holds": {
        "facts": {
            "fuel": {
                **FUEL_FAIL,
                "buses": {"gas": {"status": "no store", "need_mwh": 10**400}},
            }
        }
    },
    "half a surrogate pair": {"status": "refused", "reason": "\ud800"},
    "half a surrogate pair in a bus name": {
        "facts": {"fuel": {"status": "row", "buses": {"\ud800": _sized(300)}}}
    },
    "solved is text": {
        "facts": {
            "fuel": {"status": "row", "buses": {"gas": {**_sized(0), "solved": "x"}}}
        }
    },
    "fuel is text": {"facts": {"fuel": "x"}},
    "fuel status is a list": {"facts": {"fuel": {"status": ["fail"]}}},
    "fuel reason is a list": {"facts": {"fuel": {"reason": ["x"]}}},
    "fuel unchecked is a number": {"facts": {"fuel": {"unchecked": 2}}},
    "buses is a list": {"facts": {"fuel": {**FUEL_FAIL, "buses": ["x"]}}},
    "a bus is text": {"facts": {"fuel": {**FUEL_FAIL, "buses": {"gas": "x"}}}},
    "a bus status is a list": {
        "facts": {"fuel": {**FUEL_FAIL, "buses": {"gas": {"status": ["fail"]}}}}
    },
    "need is missing": {
        "facts": {"fuel": {**FUEL_FAIL, "buses": {"gas": {"status": "no store"}}}}
    },
    "need is text": {
        "facts": {
            "fuel": {
                **FUEL_FAIL,
                "buses": {"gas": {"status": "no store", "need_mwh": "x"}},
            }
        }
    },
    "have is missing": {
        "facts": {
            "fuel": {**FUEL_FAIL, "buses": {"gas": {"status": "fail", "need_mwh": 5}}}
        }
    },
    "uc is text": {"facts": {"uc": "x"}},
    "committed is a number": {"facts": {"uc": {"committed": 3}}},
    "surplus is text": {"facts": {"surplus": "x"}},
    "facts is a list": {"facts": ["x"]},
    "status is a list": {"status": ["ok"]},
    "condition is a list": {"condition": ["optimal"]},
    "reason is a number": {"status": "refused", "reason": 3},
    "binding note is a list": {"binding_note": ["x"]},
    "objective is text": {"objective": "x"},
    "objective is true": {"objective": True},
    "objective is no number": {"objective": float("nan")},
    "binding is text": {"binding": "x"},
    "binding is an object": {"binding": {}},
    "binding is a number": {"binding": 3},
    "a binding row is text": {"binding": ["x"]},
    "a binding row has no name": {"binding": [{"hours": [], "duals": []}]},
    "a binding row has no hours": {"binding": [{"row": "r", "duals": []}]},
    "binding hours is a number": {"binding": [{"row": "r", "hours": 3, "duals": []}]},
    "binding duals is a number": {"binding": [{"row": "r", "hours": [], "duals": 3}]},
    "a dual is text": {"binding": [{"row": "r", "hours": [], "duals": ["x"]}]},
}


def _nested(depth):
    """Lists in lists: the file still loads, but no walk over the study in Python gets to the bottom."""
    value = []
    for _ in range(depth):
        value = [value]
    return value


ODD["a field nested too deep"] = {"facts": {"n_plus_k": _nested(1500)}}


def _stored(**odd):
    """A checked study as the file holds it, its seamless case changed by ``odd`` (``facts`` merged)."""
    good = {**CHECKED, "objective": 5.0, "binding": []}
    facts = odd.pop("facts", {})
    odd["facts"] = {**CHECKED["facts"], **facts} if isinstance(facts, dict) else facts
    return {
        "variants": {
            "baseline": {"status": "ok", "condition": "optimal", "objective": 1.0},
            "seamless": {**good, **odd},
        },
        "cost_of_island_capability": {"seamless": 4.0},
        "cost_of_seamless": None,
    }


@pytest.mark.parametrize("odd", ODD.values(), ids=ODD)
def test_a_variant_of_another_shape_reads_as_not_checked(tmp_path, odd):
    study = _stored(**odd)
    out = I.settled_study(study)
    _assert_nothing_claimed(out)
    assert out["variants"]["seamless"]["reason"] == I.UNREADABLE
    assert I.settled_study(out) == out
    ride, fuel = _card(tmp_path, study["variants"]["seamless"])
    assert ride["verdict"] == fuel["verdict"] == "unknown"
    assert I.UNREADABLE.removesuffix(".") in ride["note"]


def test_a_study_of_a_battery_without_a_size_limit_can_be_sent():
    """Its rating is infinite, which JSON does not have: the page answered 500."""
    n = _hub(load=5.0, crit=5.0)
    assert n.storage_units.p_nom_max.eq(float("inf")).all()
    out = _study(n)
    v = out["variants"]["seamless"]
    assert v["status"] == "ok"
    assert [e["gfm_mw"] for e in v["facts"]["events"]] == [None]
    json.dumps(out, allow_nan=False, default=str)
    assert I.settled_study({"x": float("nan"), "variants": {}})["x"] is None


def test_the_shape_check_lets_a_checked_study_through():
    out = I.settled_study(_stored(facts={"fuel": FUEL_FAIL}))
    assert out["variants"]["seamless"]["status"] == "ok"
    assert out["cost_of_island_capability"] == {"seamless": 4.0}


@pytest.mark.parametrize(
    "odd",
    [
        {"cost_of_island_capability": ["x"]},
        {"cost_of_island_capability": {"seamless": "x"}},
        {"cost_of_seamless": "x"},
        {"scenarios": 3},
        {"scenarios": [["x"]]},
        {"model": ["x"]},
        {"cost_of_seamless": 10**400},
        {"model": "\ud800"},
        {"a field no reader uses": "\ud800"},
        {"a field no reader uses": _nested(1500)},
    ],
)
def test_the_page_and_the_report_open_beside_an_odd_stored_study(project, odd):
    ce.save_island(project, _config())
    path = ce.campus_dir(project) / ce.ISLAND_STUDY_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**_stored(), **odd}))
    study = ce.get_island(project)["study"]
    if "cost_of_island_capability" in odd:
        assert study["cost_of_island_capability"] == {}
    assert study["cost_of_seamless"] is None
    island_report(project)


@pytest.mark.parametrize(
    "odd",
    [
        "missing is a list",
        "a number no float holds",
        "half a surrogate pair",
        "a field nested too deep",
    ],
)
def test_the_route_answers_for_an_imported_study_of_another_shape(
    project, user_and_db, odd
):
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from routers import campus_electrical, deps

    ce.save_island(project, _config())
    path = ce.campus_dir(project) / ce.ISLAND_STUDY_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "variants": _stored(**ODD[odd])["variants"]
                | {"baseline": 3, "\ud800": {}},
                "cost_of_island_capability": ["x"],
            }
        )
    )
    app = FastAPI()
    app.include_router(campus_electrical.router)
    app.dependency_overrides[deps.require_project_access] = lambda: SimpleNamespace(
        uuid=str(project.id), name=project.name
    )
    app.dependency_overrides[campus_electrical.get_db] = lambda: user_and_db[0]
    answer = TestClient(app).get("/hub/island")
    assert answer.status_code == 200, answer.text
    assert answer.json()["study"]["variants"]["seamless"]["reason"] == I.UNREADABLE
    island_report(project)


def test_a_study_with_no_baseline_still_gives_a_report(project):
    ce.save_island(project, _config())
    path = ce.campus_dir(project) / ce.ISLAND_STUDY_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"variants": {}}))
    columns, rows = _table(project, "costs")
    assert [r[columns.index("cost of island capability")] for r in rows.values()] == [
        None
    ]


# ── what the mutants found ──────────────────────────────────────────────────


def test_the_cost_of_seamless_needs_both_sides_checked():
    study = _stored()
    study["cost_of_seamless"] = 2.0
    study["variants"]["ups_bridged"] = {**CHECKED, "status": "warning"}
    assert I.settled_study(study)["cost_of_seamless"] is None
    study["variants"]["ups_bridged"] = CHECKED
    assert I.settled_study(study)["cost_of_seamless"] == 2.0


def test_a_stored_not_checked_variant_keeps_its_reason_or_says_it_has_none():
    assert "no reason" in I.not_checked_reason({"status": I.NOT_CHECKED})
    study = _stored()
    study["variants"]["baseline"] = {"status": I.NOT_CHECKED, "reason": "Why."}
    assert I.settled_study(study)["variants"]["baseline"]["reason"] == "Why."


def test_a_shortfall_keeps_close_numbers_apart_and_needs_no_bus():
    bus = {"status": "fail", "need_mwh": 100.04, "have_mwh": 100.01}
    words = I.fuel_shortfall({"fuel": {"status": "fail", "buses": {"gas": bus}}})
    assert "needs 100.04 MWh and holds 100.01 MWh" in words
    bus = {"status": "fail", "need_mwh": 100.42, "have_mwh": 90.0}
    words = I.fuel_shortfall({"fuel": {"status": "fail", "buses": {"gas": bus}}})
    assert "needs 100.4 MWh and holds 90 MWh" in words
    assert (
        I.fuel_shortfall({"fuel": {"status": "fail"}})
        == "the fuel on site is too small"
    )


def test_the_report_knows_an_infeasible_status_and_keeps_its_reason():
    from services.campus_island_report import _outcome

    status, reason = _outcome({"status": "infeasible"})
    assert status == "Infeasible" and reason.startswith(
        "No plan within the allowed sizes"
    )
    v = {"status": "warning", "condition": "infeasible", "reason": "the step is short"}
    assert _outcome(v) == ("Infeasible", "The step is short.")


def test_a_project_staged_after_its_study_keeps_no_result(project):
    ce.save_island(project, _config())
    ce.run_island_study(project)
    assert ce.get_island(project)["study"]["variants"]["seamless"]["status"] == "ok"
    _stage(project)
    study = ce.get_island(project)["study"]
    _assert_nothing_claimed(study)
    assert "stages 2027, 2030 and 2035" in study["variants"]["seamless"]["reason"]
    columns, rows = _table(project, "costs")
    assert all(r[columns.index("status")] == NOT_CHECKED_WORDS for r in rows.values())
    assert all(
        r[columns.index("cost of island capability")] is None for r in rows.values()
    )


@pytest.mark.parametrize(
    "tank, words", [(100.0, "holds 100 MWh"), (None, "has no tank")]
)
def test_a_real_study_finds_the_fuel_shortfall(tank, words):
    """5 MW critical for 24 h through a 0.4 genset needs 300 MWh of fuel."""
    n = _hub(load=5.0, crit=5.0)
    n.add("Bus", "fuel")
    n.add(
        "Link",
        "g",
        bus0="fuel",
        bus1="site",
        p_nom=25.0,
        efficiency=0.4,
        marginal_cost=1000.0,
    )
    if tank is not None:
        n.add("Store", "tank", bus="fuel", e_nom=tank)
    config = _seamless(_units(gensets={"g": _genset()}), fuel_h=24.0)
    v = I.island_study(n, config)["variants"]["seamless"]
    assert v["status"] == "ok"
    assert "needs 300 MWh" in I.fuel_shortfall(
        v["facts"]
    ) and words in I.fuel_shortfall(v["facts"])


def _fuelled(*tanks, gensets=("g",), crit=5.0):
    """The hand network with gensets (0.4) on a fuel bus and ``tanks``: ``Store`` arguments each."""
    n = _hub(load=5.0, crit=crit)
    n.add("Bus", "fuel")
    for g in gensets:
        n.add("Link", g, bus0="fuel", bus1="site", p_nom=25.0, efficiency=0.4)
        n.links.at[g, "marginal_cost"] = 1000.0
    for i, tank in enumerate(tanks):
        n.add("Store", f"tank_{i}", bus="fuel", **tank)
    config = _seamless(_units(gensets={g: _genset() for g in gensets}), fuel_h=24.0)
    return n, config


def _fuel_facts(n, config):
    v = I.island_study(n, config)["variants"]["seamless"]
    return v, v["facts"]["fuel"]


def test_a_tank_out_of_service_holds_nothing():
    """300 MWh switched off beside 1 MWh in service: 1 MWh."""
    n, config = _fuelled({"e_nom": 300.0, "active": False}, {"e_nom": 1.0})
    v, fuel = _fuel_facts(n, config)
    assert fuel["status"] == "fail" and fuel["buses"]["fuel"]["have_mwh"] == 1.0
    assert "holds 1 MWh" in I.fuel_shortfall(v["facts"])


def test_a_generator_out_of_service_needs_no_fuel():
    n, config = _fuelled()
    n.links.at["g", "active"] = False
    v, fuel = _fuel_facts(n, config)
    assert fuel == {
        "status": "not checked",
        "reason": I.NO_GENSETS,
        "unchecked": [],
    }
    assert I.fuel_shortfall(v["facts"]) is None


def test_the_unfed_list_is_always_written_and_leaves_out_what_is_off():
    n, config = _fuelled({"e_nom": 300.0})
    assert _fuel_facts(n, config)[1]["unchecked"] == []
    n.add("Generator", "g2", bus="site", p_nom=25.0, marginal_cost=1000.0)
    config = _seamless(_units(gensets={"g": _genset(), "g2": _genset()}), fuel_h=24.0)
    assert _fuel_facts(n, config)[1]["unchecked"] == ["g2"]
    n.generators.at["g2", "active"] = False
    assert _fuel_facts(n, config)[1]["unchecked"] == []


def _own_tank(n, config):
    """The facts of the study, and its one fuel bus."""
    v, fuel = _fuel_facts(n, config)
    assert v["status"] == "ok" and fuel["status"] == "row"
    return v["facts"], fuel["buses"]["fuel"]


def _solve(n):
    assert n.optimize(solver_name="highs", log_to_console=False)[1] == "optimal"
    n.model.solver_model = None
    return n


def _reloaded(n, tmp_path):
    n.export_to_netcdf(str(tmp_path / "n.nc"))
    return pypsa.Network(str(tmp_path / "n.nc"))


@pytest.mark.parametrize("reload", [False, True])
def test_a_solved_tank_the_study_had_to_enlarge_is_a_shortfall(tmp_path, reload):
    """The project's solve sizes no tank (0 MWh of 300), which a saved file does not hold as such (M7)."""
    n, config = _fuelled({"e_nom_extendable": True, "capital_cost": 1.0})
    _solve(n)
    if reload:
        n = _reloaded(n, tmp_path)
        assert "tank_0" not in n.stores_t.e.columns
    facts, bus = _own_tank(n, config)
    assert bus == {
        "need_mwh": pytest.approx(300.0),
        "have_mwh": pytest.approx(0.0, abs=1e-6),
        "status": "row",
        "solved": True,
    }
    assert "sized for 0 MWh, so the study had to enlarge it" in I.fuel_enlarged(facts)
    assert I.fuel_not_held(facts) is None and I.fuel_shortfall(facts) is None


@pytest.mark.parametrize("reload", [False, True])
def test_a_solved_tank_that_is_big_enough_is_no_shortfall(tmp_path, reload):
    n, config = _fuelled(
        {"e_nom_extendable": True, "e_nom_min": 320.0, "capital_cost": 1.0}
    )
    _solve(n)
    facts, bus = _own_tank(_reloaded(n, tmp_path) if reload else n, config)
    assert bus["solved"] and bus["have_mwh"] == pytest.approx(320.0)
    assert I.fuel_enlarged(facts) is None and I.fuel_not_held(facts) is None


def test_the_own_tank_is_the_sum_of_the_tanks_in_service():
    """A fixed 100 MWh and a solved 50 MWh; the one switched off is not counted."""
    sized = {"e_nom_extendable": True, "capital_cost": 1.0}
    n, config = _fuelled(
        {"e_nom": 100.0},
        {**sized, "e_nom_min": 50.0},
        {"e_nom": 400.0, "active": False},
    )
    _solve(n)
    # A fixed tank is its own size, not the last solve's.
    n.stores.at["tank_0", "e_nom"] = 90.0
    facts, bus = _own_tank(n, config)
    assert bus["have_mwh"] == pytest.approx(140.0)
    assert "sized for 140 MWh" in I.fuel_enlarged(facts)


def test_a_tank_of_a_project_never_solved_is_not_checked():
    n, config = _fuelled({"e_nom_extendable": True, "capital_cost": 1.0})
    facts, bus = _own_tank(n, config)
    assert bus["solved"] is False and bus["have_mwh"] == 0.0
    assert I.fuel_enlarged(facts) is None
    binding = I.island_study(n, config)["variants"]["seamless"]["binding"]
    assert "Island-fuel-fuel" in [b["row"] for b in binding]
    assert "the project has no current solve" in I.fuel_not_held(facts)


def test_a_tank_edited_since_the_solve_is_not_checked():
    """An edit that empties the dispatch leaves the objective and the old size: no solved size."""
    from services.dispatch_status import clear_dispatch

    n, config = _fuelled(
        {"e_nom_extendable": True, "e_nom_min": 320.0, "capital_cost": 1.0}
    )
    assert clear_dispatch(_solve(n)) and n.is_solved
    facts, bus = _own_tank(n, config)
    assert bus["solved"] is False and bus["have_mwh"] == 0.0
    assert "the project has no current solve" in I.fuel_not_held(facts)


def test_a_dispatch_without_a_solve_is_no_solve():
    """Set by hand or imported: no solve chose the sizes."""
    n, _ = _fuelled()
    n.generators_t.p = pd.DataFrame(1.0, n.snapshots, n.generators.index)
    assert not n.is_solved and not I._holds_a_solve(n)


def test_only_a_tank_the_study_sized_counts_as_enlarged():
    """A fixed tank that is too small is the study's own shortfall, and no fuel record is no shortfall."""
    fixed = {"status": "fail", "need_mwh": 300, "have_mwh": 100, "solved": True}
    assert I.fuel_enlarged({"fuel": {"status": "fail", "buses": {"f": fixed}}}) is None
    no_buses = {"fuel": {**RULE, "status": "row", "unchecked": []}}
    for facts in (None, {}, {"fuel": None}, no_buses):
        assert I.fuel_enlarged(facts) is None and I.fuel_not_held(facts) is None


@pytest.mark.parametrize(
    "built, lifetime",
    [(2035, 30), (2025, 8)],
    ids=["built late", "retired early"],
)
def test_the_fuel_of_a_staged_plan_is_counted_per_period(built, lifetime):
    """A tank that one of the two periods does not have holds nothing in that one."""
    from types import SimpleNamespace

    n, config = _fuelled({"e_nom": 400.0, "build_year": built, "lifetime": lifetime})
    day = n.snapshots
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2035], day]))
    n.investment_periods = [2030, 2035]
    units = config["units"]
    vals = {"fuel_autonomy_h": 24.0, "island_loss_mw": 0.0}
    fuel = I._fuel(n, SimpleNamespace(), n.snapshots, units, ["g"], vals, ["crit"])
    assert fuel["status"] == "fail"
    assert fuel["buses"]["fuel"] == {
        "need_mwh": pytest.approx(300.0),
        "status": "no store",
    }


def _solve_two_periods(*tanks, late=None):
    """A staged project's own solve with the island rows: 5/3 MW critical in 2030 (100 MWh of fuel), 5 MW in
    2035 (300 MWh). ``late``: the efficiency of a second generator, built in 2035. Returns the fuel facts and
    the tanks' sizes."""
    n, config = _fuelled(*tanks, gensets=("g",) if late is None else ("g", "late"))
    if late is not None:
        n.links.loc["late", ["efficiency", "build_year"]] = [late, 2035]
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2035], n.snapshots]))
    n.investment_periods = [2030, 2035]
    crit = [5.0 / 3.0 if period == 2030 else 5.0 for period, _ in n.snapshots]
    n.loads_t.p_set["crit"] = pd.Series(crit, n.snapshots)
    status, condition = n.optimize(
        solver_name="highs",
        multi_investment_periods=True,
        extra_functionality=I.island_extra_functionality(config),
    )
    assert (status, condition) == ("ok", "optimal")
    return n._island_facts["fuel"], n.stores.e_nom_opt.round(4).tolist()


def test_each_period_of_a_staged_solve_needs_the_fuel_of_its_own_peak():
    fuel, _ = _solve_two_periods(
        {"e_nom": 100.0, "build_year": 2030}, {"e_nom": 200.0, "build_year": 2035}
    )
    assert I.fuel_shortfall({"fuel": fuel}) is None
    assert fuel["buses"]["fuel"]["status"] == "pass"


def test_a_staged_solve_sizes_each_tank_for_the_period_it_serves():
    """The early tank costs more: it holds the 100 MWh of 2030, and the late one the rest of 2035's 300."""
    sized = {"e_nom_extendable": True}
    fuel, sizes = _solve_two_periods(
        {**sized, "build_year": 2030, "capital_cost": 1.0},
        {**sized, "build_year": 2035, "capital_cost": 0.5},
    )
    assert sizes == pytest.approx([100.0, 200.0], abs=1e-3)
    assert fuel["buses"]["fuel"]["need_mwh"] == pytest.approx(300.0)


def test_a_tank_to_size_in_one_period_outranks_a_fixed_one_in_another():
    """A fixed tank covers 2030 and is gone in 2035, where the solve sizes the tank."""
    fuel, _ = _solve_two_periods(
        {"e_nom": 100.0, "build_year": 2030, "lifetime": 5},
        {"e_nom_extendable": True, "build_year": 2035, "capital_cost": 0.5},
    )
    assert fuel["buses"]["fuel"]["status"] == "row"
    assert fuel["buses"]["fuel"]["need_mwh"] == pytest.approx(300.0)


def test_a_tank_to_size_outranks_a_fixed_one_that_needs_more():
    """2030 sizes its tank for 100 MWh; 2035 has a fixed one for its 300."""
    fuel, _ = _solve_two_periods(
        {
            "e_nom_extendable": True,
            "build_year": 2030,
            "lifetime": 5,
            "capital_cost": 0.5,
        },
        {"e_nom": 300.0, "build_year": 2035},
    )
    assert fuel["buses"]["fuel"]["status"] == "row"
    assert fuel["buses"]["fuel"]["need_mwh"] == pytest.approx(100.0)


def test_the_fuel_need_counts_the_generators_of_its_period_only():
    """The poor generator (0.2) comes in 2035 and needs 600 MWh there; 2030 still needs 100."""
    fuel, _ = _solve_two_periods(
        {"e_nom": 100.0, "build_year": 2030},
        {"e_nom": 500.0, "build_year": 2035},
        late=0.2,
    )
    assert I.fuel_shortfall({"fuel": fuel}) is None
    assert fuel["buses"]["fuel"]["status"] == "pass"
    assert fuel["buses"]["fuel"]["need_mwh"] == pytest.approx(600.0)


def test_a_critical_load_of_zero_checked_nothing():
    """The load is there and asks for nothing: ``critical_loads`` is not empty, the study held 0 MW."""
    out = I.island_study(_hub(load=5.0, crit=0.0), _seamless(_units()))
    _assert_nothing_claimed(out)
    assert "ask for 0 MW" in out["variants"]["seamless"]["reason"]


def test_a_critical_load_of_zero_in_one_period_only_is_checked():
    def peaks(*mw):
        return _with(
            periods={str(i): {"critical_peak_mw": x} for i, x in enumerate(mw)}
        )

    assert I.not_checked_reason(peaks(0.0, 2.0)) is None
    assert I.not_checked_reason(peaks(None)) is None  # a peak not recorded is not 0
    assert "ask for 0 MW" in I.not_checked_reason(peaks(0.0, 0.0))


def test_a_real_fixed_check_that_fails_is_named_in_words():
    """The refusal the solve raises, not a typed copy of it."""
    with pytest.raises(I.IslandRefusal) as exc:
        I._row(None, I._Lin(), I._Lin().plus(2.5), "Island-n1-up-bess_new", None)
    assert "loss of BESS new, upward reserve\u201d is short by 2.5" in I.refusal_words(
        str(exc.value)
    )


def test_an_infeasible_baseline_does_not_blame_the_island_limits():
    from services.campus_island_report import _outcome

    status, reason = _outcome(
        {"status": "warning", "condition": "infeasible"}, limits=False
    )
    assert status == "Infeasible" and "even without the island limits" in reason


def test_the_word_report_leaves_an_unchecked_cost_empty():
    from services.reports.chapters import island_tables

    t = {
        "title": "Cost of island capability",
        "columns": ["scenario", "status", "objective", "cost", "reason"],
        "rows": [["seamless", NOT_CHECKED_WORDS, None, None, "Why."]],
    }
    assert island_tables({"tables": {"costs": t}}, "x")["island_costs"].rows == [
        ["seamless", "Not checked", "", "", "Why."]
    ]


def test_the_page_uses_the_same_words():
    """Parity with the frontend's copies: the limit names, the solve endings and the unchecked statuses."""
    import pathlib

    src = pathlib.Path(__file__).parents[2] / "frontend" / "src" / "pages"
    table = (src / "CampusIslandSection.tsx").read_text(encoding="utf-8")
    for words in (
        "`Island N-1: loss of ${displayName(m[2])}, ${m[1].toLowerCase() === 'up' ? 'upward' : 'downward'} reserve`",
        "`Island: largest load step, upward reserve${m[1] ? ` (${displayName(m[1])})` : ''}`",
        "'Island: loss of the PV output, upward reserve'",
        "`Island: UPS bridging, ${displayName(m[1])}`",
    ):
        assert words in table
    refused = "{}: short by 1 with nothing this solve can size"
    assert "\u201cIsland N-1: loss of X, downward reserve\u201d" in I.refusal_words(
        refused.format("Island-n1-down-x")
    )
    assert (
        "\u201cIsland: largest load step, upward reserve (X)\u201d"
        in I.refusal_words(refused.format("Island-e2-up-x"))
    )
    assert "\u201cIsland: largest load step, upward reserve\u201d" in I.refusal_words(
        refused.format("Island-e2-up")
    )
    endings = (src / "results" / "OperationalGap.tsx").read_text(encoding="utf-8")
    assert all(f"{k}: '{v}'" in endings for k, v in I._ENDED.items())
    tile = (src / "hubDesign" / "ControlChapter.tsx").read_text(encoding="utf-8")
    assert f"const UNCHECKED = ['{NOT_CHECKED_WORDS}', 'Refused']" in tile


def test_the_report_says_that_a_pipeline_was_not_checked():
    from services.campus_island_report import _outcome

    v = {
        "status": "ok",
        "condition": "optimal",
        "facts": _with(fuel={**PIPED, "status": "pipeline"})["facts"],
    }
    status, reason = _outcome(v)
    assert status == "ok" and "comes by pipeline" in reason and reason.endswith(".")
