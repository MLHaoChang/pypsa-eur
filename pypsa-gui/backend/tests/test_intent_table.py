"""AS-10: the preference comparison table (one sizing loop per design intent)."""
from types import SimpleNamespace

import pytest

from models.design_intent import DesignIntentSpec
from services.adequacy.sizing_loop import run_sizing_loop
from services.compare import intent_table as it


def _result(status="converged", failing=(), unresolved=(), cost=1.0e6):
    checks = [{"name": "transformer", "ok": "transformer" not in failing, "lever": "cut"},
              {"name": "escr", "ok": "escr" not in failing, "lever": "none" if "escr" in unresolved else "cut"},
              {"name": "harmonics", "ok": True, "skipped": True, "lever": "none"}]
    final = {"checks": checks, "failing": list(failing), "unresolved": list(unresolved), "not_run": ["harmonics"],
             "total_cost_eur": cost, "cost_eur": cost,
             "sizes": {"campus_poc": 90.0, "q_ss": 12.0, "q_dyn": 8.0, "p_sm": 5.0, "e_sm": 2.0,
                       "store:bess": 320.0, "charger:bess": 80.0, "s_x:bess": 10.0}}
    return {"status": status, "verdict": f"v-{status}", "final": final, "failing": list(failing),
            "unresolved": list(unresolved), "not_run": ["harmonics"], "library": {"poc": 100.0},
            "basis_note": "same LP; UC/MIP options not reproduced", "warnings": []}


def _scenario(by_intent, calls):
    """A (prepare, runner) pair: prepare tags the scenario with its intent; the runner reads the tag."""
    def prepare(spec):
        return spec.intent, None, None

    def run(network, config, inp, stop_event=None):
        calls.append(network)
        return by_intent[network]
    return prepare, run


def test_two_intents_run_two_scenarios_and_give_two_rows():
    calls = []
    prepare, runner = _scenario({"A": _result(), "B": _result()}, calls)
    out = it.compare_intents(prepare, [DesignIntentSpec(intent="A"), DesignIntentSpec(intent="B")],
                             critical_mw=80.0, profile={}, runner=runner)
    assert calls == ["A", "B"]
    assert [r["intent"] for r in out["rows"]] == ["A", "B"]


def test_cost_basis_uses_each_prepared_network_even_for_zero_cost():
    def prepare(spec):
        if spec.intent == "B":
            raise ValueError("invalid scenario")
        periods = {"A": [2030, 2040], "C": [], "D": None, "E": 2030}[spec.intent]
        return SimpleNamespace(investment_periods=periods), SimpleNamespace(multi_investment_periods=spec.intent == "A"), None

    def run(network, config, inputs, stop_event=None):
        network.investment_periods = []
        return _result(cost=0)

    specs = [DesignIntentSpec(intent=i) for i in "ABCDE"]
    rows = it.compare_intents(prepare, specs, critical_mw=80.0, profile={}, runner=run)["rows"]
    assert [r["cost_eur"] for r in rows] == [0, None, 0, 0, 0]
    assert rows[1]["status"] == "failed"
    assert [r.get("cost_basis") for r in rows] == ["staged", None, "annual", None, None]


def _prepare_modes(spec):
    periods = [] if spec.intent == "A" else [2030, 2040]
    config = SimpleNamespace(multi_investment_periods=spec.intent == "A", investment_periods=[2030, 2040])
    return SimpleNamespace(investment_periods=periods), config, None


def test_cost_basis_uses_the_final_solved_network_before_transient_periods_are_restored():
    def run(network, config, inputs, stop_event=None):
        solved = SimpleNamespace(investment_periods=config.investment_periods.copy(),
                                 _multi_invest=int(config.multi_investment_periods))
        result = {"status": "ok", "condition": "optimal", "cost_eur": 0}
        out = run_sizing_loop(lambda _: result, lambda *_: [], final_solve=lambda _: {**result, "network": solved})
        solved.investment_periods.clear()
        return out

    specs = [DesignIntentSpec(intent=i) for i in "AB"]
    rows = it.compare_intents(_prepare_modes, specs, critical_mw=80.0, profile={}, runner=run)["rows"]
    assert [r["cost_eur"] for r in rows] == [0, 0]
    assert [r.get("cost_basis") for r in rows] == ["staged", None]


def test_cost_basis_is_neutral_when_the_prepared_horizon_may_change():
    specs = [DesignIntentSpec(intent=i) for i in "AB"]
    rows = it.compare_intents(_prepare_modes, specs, critical_mw=80.0, profile={}, runner=lambda *a, **kw: _result())["rows"]
    assert [r["cost_eur"] for r in rows] == [1.0e6, 1.0e6]
    assert all("cost_basis" not in r for r in rows)


def test_requires_two_distinct_intents():
    with pytest.raises(ValueError):
        it.compare_intents(*_scenario({}, [])[:1], [DesignIntentSpec(intent="A")], critical_mw=80.0, profile={},
                           runner=None)
    with pytest.raises(ValueError):
        it.compare_intents(*_scenario({}, [])[:1], [DesignIntentSpec(intent="A")] * 2, critical_mw=80.0,
                           profile={}, runner=None)


@pytest.mark.parametrize("status,failing,unresolved,want", [
    ("converged", (), (), "pass"),
    ("converged", ("transformer",), (), "fail"),
    ("converged", (), ("escr",), "unresolved"),      # unresolved alone, with no failing entry, is not a pass
    ("not_converged", (), (), "not_converged"),
    ("unresolved", ("escr",), ("escr",), "unresolved"),
    ("failed", (), (), "failed"),
    ("aborted", (), (), "aborted"),
])
def test_only_a_clean_converged_loop_is_a_pass(status, failing, unresolved, want):
    row = it.build_row(DesignIntentSpec(intent="B"), _result(status, failing, unresolved), 80.0, {})
    assert row["outcome"] == want
    assert row["status"] == status


def test_not_converged_with_all_checks_ok_is_still_not_a_pass():
    row = it.build_row(DesignIntentSpec(intent="B"), _result("not_converged"), 80.0, {})
    assert row["outcome"] != "pass"
    assert all(c["state"] in ("ok", "not_run") for c in row["checks"])


def test_row_units_and_not_run():
    row = it.build_row(DesignIntentSpec(intent="A"), _result(), 80.0, {}, "poc")
    assert row["cost_eur"] == 1.0e6
    assert row["assets"]["store:bess"] == {"value": 320.0, "unit": "MWh"}
    assert row["assets"]["charger:bess"]["unit"] == "MW"
    assert row["assets"]["q_ss"]["unit"] == "Mvar"
    assert row["transformer_mva"] == 100.0
    assert row["statcom_mvar"] == 20.0
    assert {c["name"]: c["state"] for c in row["checks"]}["harmonics"] == "not_run"
    assert "UC/MIP" in row["basis_note"]


def test_intent_a_autonomy_and_intent_d_warning():
    a = it.build_row(DesignIntentSpec(intent="A", backup_autonomy_h=6.0), _result(), 80.0, {})
    assert a["backup_autonomy_h"] == 6.0 and a["backup_energy_mwh"] == 480.0
    b = it.build_row(DesignIntentSpec(intent="B"), _result(), 80.0, {})
    assert b["backup_autonomy_h"] is None and b["warnings"] == []
    d = it.build_row(DesignIntentSpec(intent="D"), _result(), 80.0, {})
    assert d["warnings"] and "ride-through" in d["warnings"][0]


def test_the_transformer_size_shows_whatever_the_link_is_called():
    """E8-04: the loop files the size under the grid link's own name."""

    result = _result() | {"library": {"trafo": 125.0}}
    out = it.compare_intents(lambda spec: (None, None, SimpleNamespace(link="trafo")),
                             [DesignIntentSpec(intent="A"), DesignIntentSpec(intent="B")], critical_mw=80.0,
                             profile={}, runner=lambda *a, **kw: result)
    assert [r["transformer_mva"] for r in out["rows"]] == [125.0, 125.0]


def test_an_existing_transformer_shows_its_own_rating_and_the_loops_notes_are_told_apart():
    result = _result() | {"library": {}, "fixed_transformer_mva": 110.0, "warnings": ["act"],
                          "notes": ["it was not resized"]}
    row = it.build_row(DesignIntentSpec(intent="D"), result, 80.0, {}, "trafo")
    assert row["transformer_mva"] == 110.0
    assert row["loop_warnings"] == ["act"] and row["loop_notes"] == ["it was not resized"]
    assert len(row["warnings"]) == 3
    assert row["warnings"] == row["grid_code_warnings"] + row["loop_warnings"] + row["loop_notes"]
    assert row["cost_note"] is None
    result["final"] = {**result["final"], "cost_note": "Not the cost."}
    assert it.build_row(DesignIntentSpec(intent="D"), result, 80.0, {}, "trafo")["cost_note"] == "Not the cost."
