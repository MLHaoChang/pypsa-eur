"""
The investment is judged at every hour of the solved project (E9-01, PR 2).

The hand case: a motor plant at power factor 0.85 beside an electrolyser at
unity behind two 40 MVA transformers. The import peaks at hour 2 (30.2 MW, 10.2
MW of it motors), the reactive power at hour 7 (28 MW of motors alone).

By hand at hour 7: Q = 28 tan(acos 0.85) = 17.35 Mvar at the motors, 18.8 Mvar
at the PCC with the transformers' own, against 0.48 x 32 = 15.36 Mvar allowed.
One transformer alone then carries 34.7 MVA with its losses, 41.7 MVA with the
20 % margin: 40 MVA is too small.
"""

import copy
import dataclasses
from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest
import yaml

from gridspine.drivers import campus_study as cs
from gridspine.schema.campus import HOURLY_CSV, PCC_CSV
from gridspine.schema.contracts import ContractError
from gridspine.static import campus_invest, campus_joint, parallel
from gridspine.static.campus_invest import unsolved_hours
from gridspine.static.campus_joint import JointLimit
from gridspine.static.campus_milp import HISTORY_COLUMNS
from tests.gridspine.test_campus_invest import cable, library

MOTORS = [10, 10.1, 10.2, 5, 5, 5, 5, 28, 5, 5, 5, 5]
ELY = [20, 20, 20, 5, 5, 5, 5, 0, 5, 5, 5, 5]
H = len(MOTORS)
EVERY = [(2030, h) for h in range(H)]


def _v(x):
    return {"value": x, "source": "assumed"}


def _transformer():
    return {
        "hv_bus": "PCC",
        "lv_bus": "MV",
        "sn_mva": _v(40.0),
        "vn_hv_kv": _v(110.0),
        "vn_lv_kv": _v(20.0),
        "vk_percent": _v(10.0),
        "vkr_percent": _v(0.5),
        "pfe_kw": _v(20.0),
        "i0_percent": _v(0.1),
    }


def _load(p, pf):
    return {"kind": "load", "bus": "MV", "p_mw": _v(p), "pf": _v(pf)}


SPEC = {
    "campus": {
        "name": "H1",
        "f_hz": 50,
        "pcc": {
            "bus": "PCC",
            "vn_kv": 110.0,
            "vm_pu": _v(1.0),
            "sk_max_mva": _v(2000.0),
            "sk_min_mva": _v(2000.0),
            "rx_max": _v(0.1),
            "rx_min": _v(0.1),
            "p_connection_mw": _v(32.0),
        },
        "buses": {"MV": {"vn_kv": 20.0}},
        "transformers": {"TR1": _transformer(), "TR2": _transformer()},
        "units": {"MOTORS": _load(30.0, 0.85), "ELY": _load(20.0, 1.0)},
    }
}


def _write(run, motors=MOTORS, ely=ELY):
    hourly = pd.DataFrame(
        [
            {"unit_id": u, "period": 2030, "hour": h, "p_mw": -float(p), "status": 1}
            for u, series in (("MOTORS", motors), ("ELY", ely))
            for h, p in enumerate(series)
        ]
    )
    hourly.to_csv(run / HOURLY_CSV, index=False)
    imports = -hourly.groupby("hour")["p_mw"].sum()
    pd.DataFrame(
        {"period": 2030, "hour": range(H), "weight": 1.0, "import_mw": imports}
    ).to_csv(run / PCC_CSV, index=False)


@pytest.fixture
def run(tmp_path, monkeypatch):
    """A ranked run whose chosen hours are the three of the highest import."""
    run = tmp_path / "run"
    run.mkdir()
    (run / cs.CAMPUS_YAML).write_text(yaml.safe_dump(SPEC, sort_keys=False))
    (run / cs.CAMPUS_MANIFEST).write_text('{"period_weightings": {"2030": 10}}')
    _write(run)
    pd.DataFrame(
        {"period": 2030, "hour": [0, 1, 2], "reasons": "max_import_mw"}
    ).to_csv(run / cs.SELECTED_CSV, index=False)
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=H, freq="h"))
    monkeypatch.setattr(cs, "_unchanged_project", lambda run_dir: n)
    return run


def _bought(out):
    inv = out["investment"]
    inv = inv[(inv["status"] == "chosen") & (inv["kind"] != "switchgear")]
    return {
        r.library_id: int(r.units)
        for r in inv.itertuples(index=False)
        if int(r.units) and isinstance(r.library_id, str)
    }


def _checks(out):
    return out["compliance"].set_index("check")


def test_the_purchase_answers_the_hour_the_ranking_left_out(run):
    out = cs.invest_campus(run)
    assert _bought(out) == {"TR_110_20_50": 2, "CAP_20_5M": 1}
    checks = _checks(out)
    assert set(checks["status_with_measures"]) <= {"pass", "not_rated", "unknown"}
    assert checks.at["pcc_reactive", "status_as_is"] == "fail"
    assert (
        checks.at["pcc_reactive", "worst_period"],
        checks.at["pcc_reactive", "worst_hour"],
    ) == (2030, 7)
    assert set(out["pcc"]["hour"]) == set(range(H))


def test_the_figures_of_the_hand_calculation(run):
    pd.DataFrame({"period": 2030, "hour": range(H), "reasons": "max_import_mw"}).to_csv(
        run / cs.SELECTED_CSV, index=False
    )
    cs.size_campus(run)
    row = pd.read_csv(run / cs.SIZING_TRAFO_CSV).iloc[0]
    assert (
        row["required_unit_mva"] == pytest.approx(41.7, abs=0.05)
        and row["worst_hour"] == 7
    )
    q = pd.read_csv(run / cs.COMPLIANCE_CSV).set_index("check").loc["pcc_reactive"]
    assert (q["value"], q["limit"]) == (
        pytest.approx(18.8, abs=0.05),
        pytest.approx(15.36),
    )


@pytest.mark.parametrize("method", list(cs.METHODS))
def test_hours_run_once_for_their_like_change_nothing(run, monkeypatch, method):
    """Seven of the twelve hours have the same loads; each run on its own gives the same files."""
    cs.invest_campus(run, method=method)
    files = (cs.COMPLIANCE_INVESTED_CSV, cs.INVESTMENT_CSV, cs.INVEST_DISPATCH_CSV)
    text = [(run / f).read_bytes() for f in files]
    alike = cs.alike_hours(EVERY, [pd.read_csv(run / HOURLY_CSV)])
    assert len(set(alike.values())) < H
    monkeypatch.setattr(cs, "alike_hours", lambda hours, *_: {h: h for h in hours})
    cs.invest_campus(run, method=method)
    assert [(run / f).read_bytes() for f in files] == text


def test_several_processes_buy_the_same(run):
    one = cs.invest_campus(run)
    text = (run / cs.COMPLIANCE_INVESTED_CSV).read_bytes()
    seen = []
    two = cs.invest_campus(run, workers=2, on_hours=lambda i, n: seen.append((i, n)))
    pd.testing.assert_frame_equal(one["investment"], two["investment"])
    assert (run / cs.COMPLIANCE_INVESTED_CSV).read_bytes() == text and seen


@pytest.mark.parametrize("method", ["least_cost", "milp"])
def test_a_stop_before_a_result_leaves_the_earlier_one(run, method):
    cs.invest_campus(run)
    text = (run / cs.INVESTMENT_CSV).read_bytes()
    with pytest.raises(parallel.Stopped):
        cs.invest_campus(run, method=method, should_stop=lambda: True)
    assert (run / cs.INVESTMENT_CSV).read_bytes() == text


def test_an_error_names_its_hour(run, monkeypatch):
    orig = campus_invest.reactive_need

    def broken(campus, rows, *a, **kw):
        if int(rows["hour"].iloc[0]) == 7:
            raise ZeroDivisionError("no such thing")
        return orig(campus, rows, *a, **kw)

    monkeypatch.setattr(campus_invest, "reactive_need", broken)
    with pytest.raises(RuntimeError, match="period 2030 hour 7: .*no such thing"):
        cs.invest_campus(run)
    assert not (run / cs.INVESTMENT_CSV).exists()


def test_a_run_that_lacks_an_hour_of_the_project_buys_nothing(run):
    hourly = pd.read_csv(run / HOURLY_CSV)
    hourly[hourly["hour"] != 7].to_csv(run / HOURLY_CSV, index=False)
    with pytest.raises(ContractError, match=r"lack 1 of the 12 hours .*hour 7"):
        cs.invest_campus(run)
    assert not (run / cs.INVESTMENT_CSV).exists()


def test_an_hour_without_a_solution_is_never_a_pass(run):
    motors = list(MOTORS)
    motors[7] = 2000  # the load flow has no solution at any purchase
    _write(run, motors)
    out = cs.invest_campus(run)
    checks = _checks(out)
    flows = ["pcc_reactive", "campus_voltage", "transformer_loading"]
    assert "pass" not in set(checks.loc[flows, "status_with_measures"])
    assert any("7" in u["reason"] for u in out["unresolved"])
    assert (out["scope"]["hours_judged"], out["scope"]["hours_total"]) == (H - 1, H)
    joint = _joint(run)
    for said in (joint["summary"], joint["scope"]):
        assert (said["hours_judged"], said["hours_total"]) == (H - 1, H)


def test_the_last_purchase_is_judged_at_an_hour_that_every_earlier_step_passed(
    run, monkeypatch
):
    """Hour 3 has a solution until the 50 MVA units stand: the plant bought in the end is not a pass."""
    orig = campus_invest.reactive_need
    seen = []

    def lost_with_the_last_plant(campus, rows, *a, **kw):
        need = orig(campus, rows, *a, **kw)
        if int(rows["hour"].iloc[0]) != 3:
            return need
        seen.append(float(campus.net.trafo["sn_mva"].max()))
        return dataclasses.replace(need, converged=seen[-1] < 45)

    monkeypatch.setattr(campus_invest, "reactive_need", lost_with_the_last_plant)
    out = cs.invest_campus(run)
    assert seen[0] == 40 and seen[-1] == 50
    assert _checks(out).at["pcc_reactive", "status_with_measures"] == "fail"
    # hours 3 to 6 and 8 to 11 have the same inputs
    assert [u["reason"] for u in out["unresolved"]] == [
        "the re-solve did not converge at period 2030 hours 3-6, 8-11"
    ]


def test_a_staged_study_buys_for_the_later_period_s_own_hour(run, monkeypatch):
    """2030 has no motor hour of its own, so hour 7 fails in 2040 only, and the compensation is bought then."""
    _write(run)
    tables = {f: pd.read_csv(run / f) for f in (HOURLY_CSV, PCC_CSV)}
    calm = [5.0] * H
    _write(run, calm)
    for name, later in tables.items():
        pd.concat([pd.read_csv(run / name), later.assign(period=2040)]).to_csv(
            run / name, index=False
        )
    (run / cs.CAMPUS_MANIFEST).write_text(
        '{"period_weightings": {"2030": 10, "2040": 10}}'
    )
    pd.DataFrame(
        {"period": [2030, 2040], "hour": 2, "reasons": "max_import_mw"}
    ).to_csv(run / cs.SELECTED_CSV, index=False)
    n = pypsa.Network()
    days = pd.date_range("2030-01-01", periods=H, freq="h")
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], days]))
    n.investment_periods = [2030, 2040]
    monkeypatch.setattr(cs, "_unchanged_project", lambda run_dir: n)
    out = cs.invest_campus(run)
    assert out["scope"]["hours_total"] == out["scope"]["hours_judged"] == 2 * H
    row = _checks(out).loc["pcc_reactive"]
    assert (row["status_as_is"], row["worst_period"], row["worst_hour"]) == (
        "fail",
        2040,
        7,
    )
    assert row["status_with_measures"] == "pass"
    inv = out["investment"].set_index("library_id")
    assert inv.at["CAP_20_5M", "invest_period"] == 2040


# --------------------------------------------------------------------------
# the joint choice, in rounds
# --------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def quick_milp(monkeypatch):
    """
    The loop's own search takes minutes here and is tested in
    ``test_campus_milp``; it finds nothing cheaper, as on most plants. The hub in
    ``test_campus_study`` runs it for real.
    """

    def milp(*a, c8, progress, should_stop, **kw):
        row = dict.fromkeys(HISTORY_COLUMNS, 0)
        if progress is not None:
            progress(0, 20, {"cost": 1.0})
        stop = "cancelled" if should_stop() else "converged"
        return {
            "milp_history": pd.DataFrame([row]),
            "summary": {"stop": stop},
            "chosen": (None, None),
        }

    monkeypatch.setattr(campus_joint, "select_assets_milp", milp)


def _joint(run, **kw):
    return cs.invest_campus(run, method="milp", **kw)


def test_the_joint_choice_holds_at_every_hour_and_says_how_it_was_found(run):
    out = _joint(run)
    s, checks = out["summary"], _checks(out)
    assert set(checks["status_with_measures"]) <= {"pass", "not_rated", "unknown"}
    assert set(out["pcc"]["hour"]) == set(range(H))
    assert (s["hours_total"], s["limit_rounds"], s["limit_seconds"]) == (H, 5, 3600.0)
    assert 4 <= s["hours_in_set"] < H and 1 <= s["rounds"] <= 5
    assert s["plant_from"] == ("least_cost" if out["fallback"] else "joint")
    assert s["milp_cost"] <= s["c8_cost"] + 1e-6
    history = pd.read_csv(run / cs.MILP_HISTORY_CSV)
    assert set(history["round"]) == set(range(1, s["rounds"] + 1))


def _only_the_chosen(monkeypatch):
    """The hours that size the plant do not join the first set, so the first round lacks hour 7."""
    orig = campus_joint.select_assets

    def hide(*a, run, **kw):
        out = orig(*a, run=run, **kw)
        blank = {"worst_period": None, "worst_hour": None}
        out["state"].study = dataclasses.replace(
            out["state"].study,
            sizing=out["state"].study.sizing.assign(**blank),
            compensation=out["state"].study.compensation.assign(**blank),
        )
        return out

    monkeypatch.setattr(campus_joint, "select_assets", hide)


def test_a_failing_hour_joins_the_set_and_the_choice_is_made_again(run, monkeypatch):
    _only_the_chosen(monkeypatch)
    out = _joint(run)
    s = out["summary"]
    assert s["rounds"] == 2 and s["hours_in_set"] == 4
    assert s["finished"] is True
    history = out["milp_history"]
    assert history.groupby("round")["hours"].first().to_dict() == {1: 3, 2: 4}
    assert _bought(out) == {"TR_110_20_50": 2, "CAP_20_5M": 1}
    assert set(_checks(out)["status_with_measures"]) <= {"pass", "not_rated", "unknown"}


@pytest.mark.parametrize(
    "limit, rounds", [(JointLimit(rounds=1), 1), (JointLimit(seconds=0.0), 0)]
)
def test_at_the_limit_the_least_cost_choice_stands_and_says_so(
    run, monkeypatch, limit, rounds
):
    _only_the_chosen(monkeypatch)
    out = _joint(run, limit=limit)
    s = out["summary"]
    assert (s["stop"], s["rounds"], s["plant_from"]) == ("limit", rounds, "least_cost")
    assert s["finished"] is False
    words = {1: "1 round or 1 hour", 0: "5 rounds or 0 minutes"}[rounds]
    assert s["fallback"] and f"the search limit ({words})" in out["fallback"]
    assert _bought(out) == _bought(cs.invest_campus(run))


@pytest.mark.parametrize(
    "stop, finished",
    [
        ("converged", True),
        ("delta_floor", True),
        ("stalled", False),
        ("max_iter", False),
        ("fallback", False),
    ],
)
def test_only_a_search_that_found_nothing_better_is_finished(
    run, monkeypatch, stop, finished
):
    """MILP-FRESH-2; limit, not_held and cancelled have their own tests."""
    real = campus_joint.select_assets_milp

    def ends(*args, **kw):
        out = real(*args, **kw)
        return {**out, "summary": {**out["summary"], "stop": stop}}

    monkeypatch.setattr(campus_joint, "select_assets_milp", ends)
    s = _joint(run)["summary"]
    assert (s["stop"], s["finished"]) == (stop, finished)


def test_a_grid_voltage_no_purchase_can_change_ends_the_search_at_once(
    run, monkeypatch
):
    orig = campus_joint.select_assets

    def outside(*a, **kw):
        out = orig(*a, **kw)
        c = out["compliance"]
        at = c["check"] == "pcc_voltage"
        c.loc[at, "status_with_measures"] = "fail"
        c.loc[at, "detail_with_measures"] = "1.2 p.u. at hour 7"
        return out

    monkeypatch.setattr(campus_joint, "select_assets", outside)
    out = _joint(run)
    s = out["summary"]
    assert (s["stop"], s["rounds"], s["plant_from"]) == ("not_held", 0, "least_cost")
    assert s["finished"] is False
    assert out["fallback"] == (
        "no purchase changes the voltage at the grid connection: 1.2 p.u. at hour 7"
    )


def test_the_same_check_at_the_same_hour_twice_ends_the_search_and_another_check_does_not(
    monkeypatch,
):
    a, b, c = (2030, 3), (2030, 9), (2030, 11)
    rounds = iter(
        [
            [(a, "transformer_loading"), (b, "cable_loading")],
            [(a, "campus_voltage"), (c, "cable_loading")],
            [(a, "campus_voltage"), ((2030, 5), "cable_loading")],
        ]
    )
    monkeypatch.setattr(campus_joint, "_worst_hours", lambda cand: next(rounds))
    cand = type("C", (), {"fails": [("x", "cable_loading", "", 0)]})()
    before = set()
    assert campus_joint._joins(cand, [a], before) == ([b], "")
    assert campus_joint._joins(cand, [a, b], before) == ([c], "")
    new, why = campus_joint._joins(cand, [a, b, c], before)
    assert new == [] and why == (
        "a voltage inside the campus fails at period 2030, hour 3, though the choice was made for that hour, "
        "so another round would not help"
    )


def test_an_hour_of_the_set_that_fails_again_ends_the_search(run, monkeypatch):
    orig = campus_joint._recheck

    def fails(*a, **kw):
        cand = orig(*a, **kw)
        return dataclasses.replace(
            cand, fails=[("reactive", "pcc_reactive", "too much", 1)]
        )

    monkeypatch.setattr(campus_joint, "_recheck", fails)
    out = _joint(run)
    s = out["summary"]
    assert (s["stop"], s["plant_from"]) == ("not_held", "least_cost")
    assert "PCC reactive power fails at period 2030, hour" in out["fallback"]
    assert set(_checks(out)["status_with_measures"]) <= {"pass", "not_rated", "unknown"}


def test_an_hour_without_a_solution_ends_the_joint_search(run, monkeypatch):
    orig = campus_joint._recheck

    def lost(*a, **kw):
        return dataclasses.replace(
            orig(*a, **kw), fails=[(None, "load_flow", "no solution at 7", 0)]
        )

    monkeypatch.setattr(campus_joint, "_recheck", lost)
    out = _joint(run)
    assert out["summary"]["stop"] == "not_held" and out["summary"]["rounds"] == 1
    assert "no load flow solution at every hour: no solution at 7" in out["fallback"]


def test_a_case_without_a_solution_makes_its_hour_unsolved():
    """The dispatch of hour 8 solves and one of its outages does not."""

    def ran(ok):
        return SimpleNamespace(converged=ok)

    study = SimpleNamespace(
        reactive={(2030, 7): ran(True), (2030, 8): ran(True), (2030, 9): ran(False)},
        flows={
            (2030, 7): {"intact": ran(True), "N-1:TR1": ran(True)},
            (2030, 8): {"intact": ran(True), "N-1:TR1": ran(False)},
            (2030, 9): {"intact": ran(True)},
        },
    )
    assert unsolved_hours(study) == [(2030, 8), (2030, 9)]


def test_the_last_check_keeps_the_joint_dispatch_at_the_hours_it_was_chosen_for(
    run, monkeypatch
):
    at, seen = (2030, 2), {}

    def milp(*a, c8, **kw):
        state = c8["state"]
        own = state.study
        seen["flows"], seen["reactive"] = dict(own.flows[at]), own.reactive[at]
        best = SimpleNamespace(
            point=None,
            study=SimpleNamespace(
                flows={at: seen["flows"]},
                reactive={at: seen["reactive"]},
                taps=own.taps.iloc[:0],
            ),
        )
        prob = SimpleNamespace(
            realise=lambda point: (state.needs, c8["spec"], state.added)
        )
        row = dict.fromkeys(HISTORY_COLUMNS, 0)
        return {
            "milp_history": pd.DataFrame([row]),
            "summary": {"stop": "converged"},
            "chosen": (prob, best),
        }

    class Seen(Exception):
        pass

    orig = campus_joint._recheck

    def recheck(*a, **kw):
        seen["study"] = orig(*a, **kw).study
        raise Seen

    monkeypatch.setattr(campus_joint, "select_assets_milp", milp)
    monkeypatch.setattr(campus_joint, "_recheck", recheck)
    with pytest.raises(Seen):
        _joint(run)
    study = seen["study"]
    assert set(study.flows) == {(2030, h) for h in range(H)}
    assert study.flows[at] is seen["flows"] and study.reactive[at] is seen["reactive"]


def test_an_hour_that_fails_only_in_the_transformer_sizing_joins_the_search():
    """Every loading is below 100 %; the sizing at hour 7 needs more than is installed."""
    net = SimpleNamespace(
        bus=pd.DataFrame({"name": ["PCC", "MV"]}),
        trafo=pd.DataFrame({"name": ["TR1"], "hv_bus": [0], "lv_bus": [1]}),
    )
    study = SimpleNamespace(
        campus=SimpleNamespace(net=net),
        trafo=pd.DataFrame(
            {"trafo": ["TR1"], "loading_pct": [96.0], "period": [2030], "hour": [2]}
        ),
        sizing=pd.DataFrame(
            {
                "worst_unit": ["TR1"],
                "adequate": [False],
                "worst_period": [2030],
                "worst_hour": [7],
            }
        ),
    )
    need = SimpleNamespace(
        key="transformer TR1", target={"hv_bus": "PCC", "lv_bus": "MV"}
    )
    cand = SimpleNamespace(
        study=study,
        needs=[need],
        fails=[("transformer TR1", "transformer_loading", "", 0)],
    )
    assert campus_joint._worst_hours(cand) == [((2030, 7), "transformer_loading")]


def _behind_a_cable(run, tmp_path, at_seven):
    """
    The electrolyser behind a cable that is too small for it: 20 MW at hours 0
    to 2, ``at_seven`` MW at hour 7. By hand at 20 kV: 20 MW are 0.58 kA, 0.69 kA
    with the 20 % margin. As laid (80 %) one run of C900 carries 0.72 kA, one of
    C1200 0.96 kA.
    """
    spec = copy.deepcopy(SPEC)
    c = spec["campus"]
    for tr in c["transformers"].values():
        tr["sn_mva"] = _v(100.0)
    c["pcc"]["p_connection_mw"] = _v(100.0)
    c["buses"]["MV2"] = {"vn_kv": 20.0}
    c["units"]["ELY"]["bus"] = "MV2"
    c["cables"] = {
        "CB1": {
            "from_bus": "MV",
            "to_bus": "MV2",
            "length_km": _v(0.1),
            "r_ohm_per_km": _v(0.05),
            "x_ohm_per_km": _v(0.1),
            "c_nf_per_km": _v(300.0),
            "max_i_ka": _v(0.3),
        }
    }
    (run / cs.CAMPUS_YAML).write_text(yaml.safe_dump(spec, sort_keys=False))
    _write(run, motors=[0.1] * H, ely=[20, 20, 20, 5, 5, 5, 5, at_seven, 5, 5, 5, 5])
    sizes = (("C900", 0.9, 100e3), ("C1200", 1.2, 150e3))
    # 630 mm2: the cable is chosen for the short circuit with the whole load as motors (42 kA here, E2-06)
    wide = {"cross_section_mm2": _v(630.0)}
    library(tmp_path, cables=[{**cable(*size, r=0.05), **wide} for size in sizes])
    return tmp_path / "lib.yaml"


def test_an_hour_at_which_only_the_chosen_cable_is_too_small_joins_the_search(
    run, tmp_path, monkeypatch
):
    """
    22 MW at hour 7 are 0.64 kA. C900, chosen at the other hours, carries them as
    laid (88 %), but not with the margin (0.76 kA against 0.72). Nothing else fails.
    """
    _only_the_chosen(monkeypatch)
    failed, orig = [], campus_joint._recheck

    def seen(*a, **kw):
        cand = orig(*a, **kw)
        failed.append([(f[1], f[3]) for f in cand.fails])
        return cand

    monkeypatch.setattr(campus_joint, "_recheck", seen)
    out = _joint(run, library=_behind_a_cable(run, tmp_path, 22))
    s = out["summary"]
    assert failed == [[("cable_rule", 1)], []]
    assert (s["rounds"], s["stop"]) == (2, "converged")
    assert out["milp_history"].groupby("round")["hours"].first().to_dict() == {
        1: 3,
        2: 4,
    }
    assert _bought(out) == {"C1200": 1}


def _cable_study():
    """Made up: the loading peaks at another hour than the current, and another cable carries more."""
    line = [("CB1", 2, 0.6, 90.0), ("CB1", 7, 0.7, 85.0), ("CB2", 9, 0.9, 99.0)]
    return SimpleNamespace(
        line=pd.DataFrame(
            line, columns=["cable", "hour", "i_ka", "loading_pct"]
        ).assign(period=2030)
    )


def test_the_hour_of_a_chosen_cable_is_that_of_its_own_largest_current():
    fails = [("cable CB1", "cable_rule", "a sentence", 1)]
    cand = SimpleNamespace(study=_cable_study(), needs=[], fails=fails)
    assert campus_joint._worst_hours(cand) == [((2030, 7), "cable_rule")]
    before = set()
    assert campus_joint._joins(cand, [(2030, 2)], before) == ([(2030, 7)], "")
    new, why = campus_joint._joins(cand, [(2030, 2), (2030, 7)], before)
    assert new == [] and why.startswith(
        "the size of a chosen cable fails at period 2030, hour 7, though the choice was made for that hour"
    )


def test_a_cable_that_only_the_fault_level_fails_has_no_hour_and_ends_the_search():
    """The fault level is of a period: no further hour changes the choice."""
    fails = [("cable CB1", "cable_rule", "a sentence", 0)]
    cand = SimpleNamespace(study=_cable_study(), needs=[], fails=fails)
    assert campus_joint._joins(cand, [(2030, 2)], set()) == ([], "a sentence")


def test_a_cancel_in_the_search_keeps_the_least_cost_choice(run):
    stop = []
    out = _joint(
        run, progress=lambda i, n, s: stop.append(i), should_stop=lambda: bool(stop)
    )
    s = out["summary"]
    assert (s["stop"], s["fallback"], s["plant_from"]) == (
        "cancelled",
        True,
        "least_cost",
    )
    assert (run / cs.INVESTMENT_CSV).is_file()


def test_a_transformer_that_is_not_judged_stays_so_in_the_joint_choice(
    run, monkeypatch
):
    """Nothing is bought for it, the reason stands once, and the assumptions of the cables reach every round."""
    monkeypatch.setattr(cs, "run_unstated", lambda run_dir: {"TR1": ["a", "b"]})
    monkeypatch.setattr(cs, "_reactive_not_judged", lambda run_dir, out: None)
    monkeypatch.setattr(cs, "_compliance_not_judged", lambda run_dir, table: table)
    seen, real = [], campus_joint.select_assets
    monkeypatch.setattr(
        campus_joint,
        "select_assets",
        lambda *a, **kw: seen.append(kw["cables"].derating) or real(*a, **kw),
    )
    out = _joint(run, cables=cs.CableAssumptions(derating=0.7))
    assert out["fallback"] is None or "cheaper" in out["fallback"]
    assert seen and set(seen) == {0.7}
    (left,) = out["unresolved"]
    assert left["need"] == "transformer TR1+TR2"
    assert left["reason"].startswith(cs.UNJUDGED_NOTE)
    row = out["investment"].set_index("need").loc["transformer TR1+TR2"]
    # E6-09: its cost is not known, so the field is empty; 0 would read as "costs nothing"
    assert row["status"] == "unresolved" and pd.isna(row["capex_eur"])
    assert _bought(out) == {"CAP_20_5M": 1}
    # the cost is then not confirmed, though the search ended by itself
    assert out["summary"]["finished"] is False


@pytest.mark.parametrize("method", list(cs.METHODS))
def test_the_bays_follow_a_feeder_s_largest_current_at_an_hour_the_ranking_left_out(
    run, tmp_path, method
):
    """
    E6-10. MOTORS draws 28 MW at hour 7, which the ranking left out, and 10.2 MW at most at
    the chosen hours. Its declared peak is 12 MW. With 1000 A bays at 20 kV:
    28 / 0.85 = 32.9 MVA is 951 A at 20 kV, up to a ninth more at the bus's lower voltage, and
    above 1000 A with the 20 % margin: two bays. 10.2 MW and the 12 MW peak give
    346 A and 408 A, below 1000 A with the margin: one bay. The purchase and
    the equipment schedule count the same, the purchase one more for the bank it buys.
    """
    from gridspine.templates.campus_assets import DEFAULT_PATH

    lib = yaml.safe_load(DEFAULT_PATH.read_text())
    for entry in lib["switchgear"]:
        if entry["id"].startswith("SG_20_"):
            entry["i_rated_ka"] = {"value": 1.0, "source": "assumed"}
    library = tmp_path / "library.yaml"
    library.write_text(yaml.safe_dump(lib, sort_keys=False))
    spec = copy.deepcopy(SPEC)
    spec["campus"]["units"]["MOTORS"]["p_mw"] = _v(12.0)
    (run / cs.CAMPUS_YAML).write_text(yaml.safe_dump(spec, sort_keys=False))

    def motors(reason):
        """The design current of MOTORS in A, from the reason of its two bays."""
        text = reason.split("“MOTORS” has 2 bays: ")[1].split(
            " A with the 20 % margin"
        )[0]
        return float(text.replace(",", ""))

    out = cs.invest_campus(run, library=library, method=method)
    bought = out["investment"].set_index("need").loc["switchgear MV"]
    assert 951 * 1.2 < motors(bought["reason"]) < 951 * 1.2 / 0.9
    assert _bought(out) == {"TR_110_20_50": 2, "CAP_20_5M": 1}
    # two transformers of 2 bays, MOTORS 2, ELY 1, and the bank
    assert bought["units"] == 8

    cs.size_campus(run)
    rated = cs.rate_campus(run, library=library)["switchgear"].set_index("bus")
    assert 951 * 1.2 < motors(rated.at["MV", "bays_note"]) < 951 * 1.2 / 0.9
    assert rated.at["MV", "bays"] == bought["units"] - 1


def _bays_at_600_a(run, tmp_path, monkeypatch, peak_mw=12.0):
    """
    GK GridSpine's case. MOTORS at power factor 0.95 draws 10 MW at the hours
    of the largest import and 18 MW at hour 7, when ELY is off; a 20 kV bay
    carries 600 A and costs 30,000 EUR. 18 / 0.95 = 18.9 MVA is 547 A, above
    600 A with the 20 % margin: MOTORS has two bays at hour 7 and one at the
    others, where 10.2 / 0.95 = 10.7 MVA is 310 A, and so is the declared peak of
    12 MW (383 A). The search is the real one.
    """
    from gridspine.static.campus_milp import select_assets_milp
    from gridspine.templates.campus_assets import DEFAULT_PATH

    monkeypatch.setattr(campus_joint, "select_assets_milp", select_assets_milp)

    lib = yaml.safe_load(DEFAULT_PATH.read_text())
    for entry in lib["switchgear"]:
        if entry["id"].startswith("SG_20_"):
            entry["i_rated_ka"] = {"value": 0.6, "source": "assumed"}
            entry["capex_eur"] = {**entry["capex_eur"], "value": 30000.0}
    library = tmp_path / "library.yaml"
    library.write_text(yaml.safe_dump(lib, sort_keys=False))
    spec = copy.deepcopy(SPEC)
    spec["campus"]["units"]["MOTORS"] = _load(peak_mw, 0.95)
    (run / cs.CAMPUS_YAML).write_text(yaml.safe_dump(spec, sort_keys=False))
    motors = [18 if h == 7 else p for h, p in enumerate(MOTORS)]
    _write(run, motors=motors)
    return library


def test_the_joint_search_prices_the_bays_of_a_peak_current_outside_its_first_hours(
    run, tmp_path, monkeypatch
):
    """E6-10. The hour of the peak joins the search's set, so the cost it confirms is the cost at every hour."""
    library = _bays_at_600_a(run, tmp_path, monkeypatch)
    least = cs.invest_campus(run, library=library)
    out = _joint(run, library=library)
    s = out["summary"]
    units = out["investment"].set_index("need").at["switchgear MV", "units"]
    assert units == least["investment"].set_index("need").at["switchgear MV", "units"]
    assert (
        "“MOTORS” has 2 bays"
        in out["investment"].set_index("need").at["switchgear MV", "reason"]
    )
    # finished: the last round's own cost is the cost that stands (the test below), so it counted the two bays
    assert s["finished"] and s["stop"] in ("converged", "delta_floor")


def test_a_cost_that_the_search_saw_lower_than_it_stands_is_not_finished(
    run, tmp_path, monkeypatch
):
    """Without the hour of the peak the search counts one bay too few: its result stays preliminary."""
    library = _bays_at_600_a(run, tmp_path, monkeypatch)
    monkeypatch.setattr(
        campus_joint, "_bay_hours", lambda full, chosen: [], raising=False
    )
    out = _joint(run, library=library)
    s = out["summary"]
    assert s["stop"] in ("converged", "delta_floor") and not s["finished"]
    # the page shows this reason, so "converged" and "preliminary" do not stand there without a word
    assert s["fallback"] and s["reason"].endswith(campus_joint.UNSEARCHED)
    assert out["fallback"] == s["reason"] and "set_aside" not in s


def test_a_search_that_counted_the_same_bays_as_every_hour_is_finished(
    run, tmp_path, monkeypatch
):
    """A declared peak of 30 MW gives MOTORS its two bays at every hour: the search's cost is the cost that stands."""
    library = _bays_at_600_a(run, tmp_path, monkeypatch, peak_mw=30.0)
    monkeypatch.setattr(campus_joint, "_bay_hours", lambda full, chosen: [])
    s = _joint(run, library=library)["summary"]
    assert s["stop"] in ("converged", "delta_floor") and s["finished"]
