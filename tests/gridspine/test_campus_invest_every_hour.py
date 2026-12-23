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
from gridspine.templates.campus_assets import DEFAULT_PATH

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


def _write(run, motors=MOTORS):
    hourly = pd.DataFrame(
        [
            {"unit_id": u, "period": 2030, "hour": h, "p_mw": -float(p), "status": 1}
            for u, series in (("MOTORS", motors), ("ELY", ELY))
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
    words = {1: "1 round or 1 hour", 0: "5 rounds or 0 minutes"}[rounds]
    assert s["fallback"] and f"the search limit ({words})" in out["fallback"]
    assert _bought(out) == _bought(cs.invest_campus(run))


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


def _short_of_transformers(run, tmp_path):
    """Two transformers of 30 MVA on site, too small, and a library without any; returns its path."""
    library = yaml.safe_load(DEFAULT_PATH.read_text())
    library["transformers"] = []
    path = tmp_path / "no_transformers.yaml"
    path.write_text(yaml.safe_dump(library))
    spec = yaml.safe_load((run / cs.CAMPUS_YAML).read_text())
    for unit in spec["campus"]["transformers"].values():
        unit.update(sn_mva=_v(30.0), existing=True)
    (run / cs.CAMPUS_YAML).write_text(yaml.safe_dump(spec, sort_keys=False))
    return path


def _stopped_with_a_design(
    monkeypatch, costs, unmet=(), stop="cancelled", fails=(), worse=None
):
    """A round whose optimisation ends by ``stop`` with a design in hand; ``costs`` are the least-cost choice's and its own."""
    row = dict.fromkeys(HISTORY_COLUMNS, 0)
    recheck, costs = campus_joint._recheck, iter(costs)

    def milp(*a, **kw):
        return {
            "milp_history": pd.DataFrame([row]),
            "summary": {"stop": stop},
            "chosen": (None, "a design"),
        }

    def judged(out, *a):
        cand = recheck({}, *a)
        if worse is not None:
            # the open needs as the least-cost choice leaves them, but for this much more
            misses = {key: miss + worse for key, miss in cand.misses.items()}
            assert misses
            return dataclasses.replace(cand, joint=True, misses=misses)
        return dataclasses.replace(
            cand, joint=True, unmet=list(unmet), fails=list(fails)
        )

    monkeypatch.setattr(campus_joint, "select_assets_milp", milp)
    monkeypatch.setattr(campus_joint, "_recheck", judged)
    monkeypatch.setattr(campus_joint, "ranked_annual", lambda inv: next(costs))


@pytest.mark.parametrize(
    "stop, finished",
    [
        ("cancelled", False),
        ("max_iter", False),
        ("stalled", False),
        ("converged", True),
    ],
)
def test_a_stopped_search_gives_its_design_when_it_holds_at_every_hour(
    run, monkeypatch, stop, finished
):
    _stopped_with_a_design(monkeypatch, (100.0, 90.0), stop=stop)
    out = _joint(run)
    s = out["summary"]
    assert (out["fallback"], s["plant_from"], s["milp_cost"]) == (None, "joint", 90.0)
    assert s["finished"] is finished and s["complete"] is True and s["unmet"] == []
    assert s["comparable"] is True
    assert s["reason"] == ("" if finished else campus_joint.STOPPED_EARLY)


def test_a_stopped_search_never_shows_the_dearer_design(run, monkeypatch):
    _stopped_with_a_design(monkeypatch, (100.0, 110.0))
    s = _joint(run)["summary"]
    assert (s["fallback"], s["milp_cost"], s["finished"]) == (True, 100.0, False)
    assert s["reason"].startswith("stopped early: up to then no purchase")


def test_a_stopped_design_that_fails_at_an_hour_is_no_result(run, monkeypatch):
    lost = [(None, "load_flow", "no solution at 7", 0)]
    _stopped_with_a_design(
        monkeypatch, (100.0, 90.0), [{"need": "cable C", "reason": "none"}], fails=lost
    )
    s = _joint(run)["summary"]
    assert (s["fallback"], s["stop"], s["finished"]) == (True, "limit", False)


def test_a_least_cost_choice_that_fails_is_not_compared(run, monkeypatch):
    """The same design at a higher cost stands, since the least-cost choice passes no longer."""
    _stopped_with_a_design(monkeypatch, (100.0, 110.0), stop="converged")
    orig = campus_joint.select_assets

    def failing(*a, **kw):
        out = orig(*a, **kw)
        out["state"].feasible = out["state"].holds = False
        return out

    monkeypatch.setattr(campus_joint, "select_assets", failing)
    s = _joint(run)["summary"]
    assert (s["fallback"], s["milp_cost"], s["comparable"]) == (False, 110.0, False)


@pytest.mark.parametrize(
    "sn, existing, open_needs",
    [
        (30.0, True, ["transformer TR1+TR2"]),
        (40.0, True, []),
        (40.0, False, ["transformer TR1+TR2"]),
    ],
    ids=["too small", "cured by the bank", "planned"],
)
def test_a_need_the_library_has_nothing_for_does_not_end_the_joint_search(
    run, tmp_path, sn, existing, open_needs
):
    """
    E8-27 at every hour: no transformer in the library, and the present two
    are short of the margin. The bank bought for the grid connection relieves
    them: two of 40 MVA then hold it and are met, two of 30 MVA do not. Planned
    ones stay open, since they cannot be bought.
    """
    spec = yaml.safe_load((run / cs.CAMPUS_YAML).read_text())
    for unit in spec["campus"]["transformers"].values():
        unit.update(sn_mva=_v(sn), existing=existing)
    (run / cs.CAMPUS_YAML).write_text(yaml.safe_dump(spec, sort_keys=False))
    library = yaml.safe_load(DEFAULT_PATH.read_text())
    library["transformers"] = []
    path = tmp_path / "no_transformers.yaml"
    path.write_text(yaml.safe_dump(library))
    out = _joint(run, library=path)
    s = out["summary"]
    assert (s["stop"], s["finished"], s["rounds"]) == ("converged", True, 1)
    assert "no purchase that holds at every hour is cheaper" in out["fallback"]
    assert [u["need"] for u in s["unmet"]] == open_needs
    assert (s["complete"], s["comparable"]) == (not open_needs, True)
    rows = out["investment"].set_index("need").loc[["transformer TR1+TR2"], "status"]
    assert set(rows) == {"unresolved" if open_needs else "kept"}
    assert _bought(out) == {"CAP_20_5M": 1}


def test_a_design_that_meets_an_open_need_is_complete_and_not_compared(
    run, tmp_path, monkeypatch
):
    """The least-cost choice leaves the transformers open, the joint one does not: their costs are not alike."""
    path = _short_of_transformers(run, tmp_path)
    _stopped_with_a_design(monkeypatch, (100.0, 90.0), stop="converged")
    s = _joint(run, library=path)["summary"]
    assert (s["fallback"], s["unmet"], s["complete"]) == (False, [], True)
    assert s["comparable"] is False


def test_the_check_of_a_design_found_at_the_limit_runs_to_its_end(run, monkeypatch):
    _stopped_with_a_design(monkeypatch, (100.0, 90.0))
    judged, stops = campus_joint._recheck, []

    def recheck(*a):
        stops.append(a[-1].should_stop)
        return judged(*a)

    monkeypatch.setattr(campus_joint, "_recheck", recheck)
    assert _joint(run)["summary"]["stop"] == "limit"
    assert stops == [None]


def test_a_design_with_an_open_need_never_beats_a_complete_one_on_cost(
    run, monkeypatch
):
    open_need = {"need": "cable C", "reason": "no library cable"}
    _stopped_with_a_design(monkeypatch, (100.0, 1.0), [open_need], stop="converged")
    out = _joint(run)
    s = out["summary"]
    assert (s["fallback"], s["milp_cost"], s["complete"]) == (True, 100.0, True)
    assert s["unmet"] == [] and "fewer needs open" in out["fallback"]


@pytest.mark.parametrize("worse, stands", [(0.0, False), (0.01, True)])
def test_a_cheaper_design_that_loads_an_open_need_more_does_not_win(
    run, tmp_path, monkeypatch, worse, stands
):
    """Two transformers of 30 MVA without a successor in the library: both designs leave them open."""
    path = _short_of_transformers(run, tmp_path)
    _stopped_with_a_design(monkeypatch, (100.0, 90.0), stop="converged", worse=worse)
    out = _joint(run, library=path)
    s = out["summary"]
    assert [u["need"] for u in s["unmet"]] == ["transformer TR1+TR2"]
    assert (s["fallback"], s["milp_cost"]) == (
        (True, 100.0) if stands else (False, 90.0)
    )
    assert (s["complete"], s["comparable"]) == (False, True)
    if stands:
        assert "comes closer to what transformer TR1+TR2 needs" in out["fallback"]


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
