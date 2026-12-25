"""DC 32: how the template adapter (`services/study_chain/feedback_template.py`) hands a round to the sizing loop
and reads its capacities back, with the solve replaced (no LP). The convergence on the real template is in
`test_chain_feedback_template.py`; these pin the wiring that a converging run alone cannot show."""

from __future__ import annotations

import dataclasses
import threading

import pytest

from services import solve_capture
from services.adequacy import sizing_loop_runner as slr
from services.solver_service import SolverConfig
from services.study_chain import feedback_template as FT
from tests import test_sizing_loop_commercial as M


class Sizing:
    """A stand-in for `run_sizing` that records what it is handed and runs the adapter's solve once."""

    def __init__(self, solved=None):
        self.calls, self.solved = [], solved

    def __call__(self, n, config, inp, **kw):
        self.calls.append({"n": n, "config": config, "inp": inp, **kw})
        if self.solved is not None:
            kw["solve"](
                n, config, inp, {"round": 1, "cuts": {}, "frozen": {}}, reduce=False
            )
        return {
            "status": "converged",
            "verdict": "converged",
            "final": {"cost_eur": 5.0, "checks": []},
            "cuts": {"p_floor_mw": 2.0},
        }


def _template(sizing, **kw):
    n = M._campus()
    return n, FT.Template(
        n,
        SolverConfig(),
        M._inputs(),
        run_id="t",
        target_availability=0.99,
        sizing=sizing,
        **kw,
    )


def _solved(n):
    m = n.copy()
    m.generators["p_nom_opt"] = m.generators.p_nom
    m.generators.loc["genset_new", "p_nom_opt"] = 24.0
    m.storage_units["p_nom_opt"] = m.storage_units.p_nom
    m.storage_units.loc["bess_new", "p_nom_opt"] = 5.0
    m.links["p_nom_opt"] = m.links.p_nom
    return m


def test_capacities_reads_every_extendable_asset_and_nothing_else():
    n = M._campus()
    caps = FT.capacities(_solved(n), n)
    assert caps == {
        ("generators", "genset_new"): 24.0,
        ("storage_units", "bess_new"): 5.0,
        ("storage_units", "bess_smoothing_new"): 0.0,
    }


def test_capacities_keep_an_asset_the_sizing_loop_froze():
    """E8-25: a full-year pass or the loop's own freeze gives the grid link a fixed size. It is still a size
    the plan chose, so it is handed on, at the size it was frozen to."""
    base = M._campus()
    base.links.at[M.LINK, "p_nom_extendable"] = True
    solved = _solved(base)
    solved.links.at[M.LINK, "p_nom_extendable"] = False
    solved.links.loc[M.LINK, ["p_nom", "p_nom_opt"]] = 63.0, 0.0
    caps = FT.capacities(solved, base)
    assert caps[("links", M.LINK)] == 63.0
    assert caps[("generators", "genset_new")] == 24.0 and len(caps) == 4


def test_capacities_name_an_asset_only_one_of_the_two_networks_has():
    base = M._campus()
    solved = _solved(base)
    solved.remove("Generator", "genset_new")
    solved.add("Store", "extra", bus=solved.buses.index[0], e_nom_extendable=True)
    with pytest.raises(
        ValueError, match="genset_new: in the project.*extra: sized by the solve"
    ):
        FT.capacities(solved, base)
    solved.stores.at["extra", "e_nom_extendable"] = (
        False  # a helper of the solve that sizes nothing
    )
    with pytest.raises(
        ValueError, match=r"\(genset_new: in the project, not in the solve\)"
    ):
        FT.capacities(solved, base)


@pytest.mark.parametrize("cls", ["Line", "Transformer"])
def test_a_branch_the_solve_can_size_is_handed_on_too(cls):
    """The reliability diagram reads a line's and a transformer's solved size as well."""
    base = M._campus()
    a, b = base.buses.index[:2]
    base.add(
        cls, "branch", bus0=a, bus1=b, x=0.1, s_nom_extendable=True, s_nom_opt=58.0
    )
    solved = base.copy()
    attr = {"Line": "lines", "Transformer": "transformers"}[cls]
    getattr(solved, attr).at["branch", "s_nom_opt"] = 10.0
    caps = FT.capacities(solved, base)
    assert caps[(attr, "branch")] == 10.0
    row = getattr(FT.fixed(base, caps), attr).loc["branch"]
    assert (row.s_nom, row.s_nom_opt, bool(row.s_nom_extendable)) == (10.0, 10.0, False)


def test_fixed_leaves_no_size_of_the_last_solve_behind():
    """E8-25: the reliability readers take `p_nom_opt` before `p_nom`."""
    n = M._campus()
    n.links.loc[M.LINK, ["p_nom", "p_nom_opt"]] = 0.0, 58.0
    m = FT.fixed(n, {("links", M.LINK): 10.0})
    assert m.links.loc[M.LINK, ["p_nom", "p_nom_opt"]].tolist() == [10.0, 10.0]
    assert n.links.at[M.LINK, "p_nom_opt"] == 58.0


def test_the_frozen_transformer_is_one_of_the_planned_capacities():
    """E8-01: the loop holds it by equal bounds, so the RAM check gets the size the plan pays for; before, a frozen
    transformer was missing here and the check read the network's entered capacity."""
    from tests import test_sizing_loop_runner as L

    res = slr.solve_once(
        L._tiny(),
        L._config(),
        L._inputs(),
        {"cuts": {}, "frozen": {"trafo": 125.0}},
        reduce=False,
    )
    caps = FT.capacities(res["network"], L._tiny())
    assert caps[("links", "trafo")] == pytest.approx(125.0)
    assert FT.fixed(L._tiny(), caps).links.at["trafo", "p_nom"] == pytest.approx(125.0)


def test_fixed_copies_the_network_with_the_planned_capacities_fixed():
    n = M._campus()
    m = FT.fixed(
        n, {("generators", "genset_new"): 24.0, ("storage_units", "bess_new"): 5.0}
    )
    assert m is not n
    assert (
        m.generators.at["genset_new", "p_nom"] == 24.0
        and not m.generators.at["genset_new", "p_nom_extendable"]
    )
    assert (
        m.storage_units.at["bess_new", "p_nom"] == 5.0
        and not m.storage_units.at["bess_new", "p_nom_extendable"]
    )
    assert (
        n.generators.at["genset_new", "p_nom"] == 0.0
        and n.generators.at["genset_new", "p_nom_extendable"]
    )


def test_a_round_hands_its_cuts_firm_floor_derates_and_stop_to_the_sizing_loop():
    stop = threading.Event()
    sizing = Sizing()
    n, t = _template(sizing, stop_event=stop)
    before = n.generators_t.p_max_pu.copy()
    out = t.plan(
        {
            "round": 2,
            "cuts": {"p_floor_mw": 1.0},
            "firm": {"value": 12.0, "k": 2},
            "derates": {"genset_1": 0.5, "rooftop_pv": 0.8},
        }
    )
    call = sizing.calls[0]
    assert call["initial_cuts"] == {"p_floor_mw": 1.0} and call["stop_event"] is stop
    assert call["inp"].ram_rows == (
        {
            "key": "firm_cover_mw",
            "direction": "floor",
            "value": 12.0,
            "k": 2,
            "source": "chain feedback t/r2",
            "run": "t/r2",
        },
    )
    seen = call["n"]
    assert seen is not n
    assert (
        seen.get_switchable_as_dense("Generator", "p_max_pu")["genset_1"].eq(0.5).all()
    )
    assert (
        seen.generators_t.p_max_pu["rooftop_pv"] == before["rooftop_pv"] * 0.8
    ).all()
    # The network handed in is untouched.
    assert (
        n.generators_t.p_max_pu.equals(before)
        and "genset_1" not in n.generators_t.p_max_pu
    )
    assert out == {
        "status": "converged",
        "verdict": "converged",
        "cost_eur": 5.0,
        "library_in_cost": True,
        "sizes": {},
        "cuts": {"p_floor_mw": 2.0},
        "run_id": "t/r2/plan",
    }


def test_a_round_without_a_firm_floor_or_derates_hands_none():
    sizing = Sizing()
    n, t = _template(sizing)
    t.plan({"round": 1, "cuts": {}, "firm": None, "derates": {}})
    call = sizing.calls[0]
    assert call["inp"].ram_rows == () and call["initial_cuts"] == {}
    assert call["n"].generators_t.p_max_pu.equals(n.generators_t.p_max_pu)


def test_a_firm_floor_without_k_hands_a_row_without_k():
    assert FT.firm_row({"value": 3.0}, "t/r1") == (
        {
            "key": "firm_cover_mw",
            "direction": "floor",
            "value": 3.0,
            "source": "chain feedback t/r1",
            "run": "t/r1",
        },
    )
    assert FT.firm_row(None, "t/r1") == () == FT.firm_row({}, "t/r1")


def test_the_plans_capacities_come_from_its_last_solved_copy(monkeypatch):
    n = M._campus()
    monkeypatch.setattr(slr, "solve_once", lambda *a, **kw: {"network": _solved(n)})
    _, t = _template(Sizing(solved=True))
    out = t.plan({"round": 1, "cuts": {}, "firm": None, "derates": {}})
    assert t.caps[("generators", "genset_new")] == 24.0
    assert out["sizes"] == {
        "generators:genset_new": 24.0,
        "storage_units:bess_new": 5.0,
        "storage_units:bess_smoothing_new": 0.0,
    }


def test_the_ram_check_reads_the_planned_capacities():
    _, t = _template(Sizing())
    t.caps = {("generators", "genset_new"): 24.0}
    with_new = t.ram({}, {"round": 1})
    t.caps = {}
    without = t.ram({}, {"round": 1})
    assert (
        "genset_new" in with_new["derates"] and "genset_new" not in without["derates"]
    )
    # The template's diagram adds balance-of-plant library values, so its source says so (GK A F10).
    assert with_new["evaluated"] == 1 and with_new["source"] == (
        "RAM run t/r1/ram (assumed balance-of-plant and protection library values)"
    )


@pytest.mark.parametrize(
    "assumptions, note",
    [
        ({}, ""),
        ({"assumed_failed": [], "balance_of_plant": None}, ""),
        (
            {"assumed_failed": ["g1", "g2"]},
            " (assumed g1 failed for want of outage data; g2 failed for want of outage data)",
        ),
        (
            {"assumed_failed": ["g1"], "balance_of_plant": {"fuel_notes": []}},
            " (assumed g1 failed for want of outage data; "
            "balance-of-plant and protection library values)",
        ),
    ],
)
def test_a_ram_result_on_assumed_values_names_them_in_its_source(assumptions, note):
    model = type("Model", (), {"assumptions": assumptions})()
    assert FT._assumed({"ALL": model}) == note


def test_the_plan_reads_the_project_sidecars_from_storage_dir(tmp_path):
    sizing = Sizing()
    _, t = _template(sizing, storage_dir=tmp_path)
    t.plan({"round": 1})
    assert sizing.calls[0]["storage_dir"] == tmp_path
    sizing = Sizing()
    _, t = _template(sizing)
    t.plan({"round": 1})
    assert sizing.calls[0]["storage_dir"] is None


NO_CAMPUS = {
    "name": "campus_flow",
    "ok": True,
    "skipped": True,
    "note": slr.NO_CAMPUS_MODEL,
}


@pytest.mark.parametrize(
    "checks, ok, evaluated, cuts, not_evaluated",
    [
        ([NO_CAMPUS], True, 0, {}, []),
        (
            [
                {"name": "a", "ok": True},
                {"name": "b", "ok": False, "cut": {"p_floor_mw": 3.0}},
                {"name": "c", "ok": False, "cut": {"p_floor_mw": 4.0}},
                {"name": "d", "ok": False, "skipped": "no data"},
                {"name": "e", "ok": True, "skipped": True, "verdict": "not_evaluated"},
                {
                    "name": "f",
                    "ok": True,
                    "skipped": True,
                    "note": "could not be checked",
                },
                {"name": "g", "ok": True, "skipped": True},
                NO_CAMPUS,
            ],
            False,
            3,
            {"p_floor_mw": 4.0},
            [
                "d (no data)",
                "e (not_evaluated)",
                "f (could not be checked)",
                "g (not evaluated)",
            ],
        ),
    ],
)
def test_the_dispatch_check_reads_the_plans_final_forward_checks(
    tmp_path, checks, ok, evaluated, cuts, not_evaluated
):
    _, t = _template(Sizing(), storage_dir=tmp_path)
    t.inner = {"final": {"checks": checks}, "committed_basis": "project"}
    out = t.dispatch({}, {"round": 1})
    assert (out["ok"], out["evaluated"], out["cuts"]) == (ok, evaluated, cuts)
    # Only a campus check with no campus model is "not run"; every other skip blocks converged (GK A F3).
    assert out["not_run"] == ["campus_flow"] and out["not_evaluated"] == not_evaluated
    assert out["source"].endswith("on the plan's project dispatch")


def test_a_state_and_a_result_with_their_optional_parts_missing_read_as_empty():
    sizing = Sizing()
    sizing_result = {"status": "converged", "verdict": "v", "final": None, "cuts": None}
    n, t = _template(lambda *a, **kw: (sizing(*a, **kw), sizing_result)[1])
    out = t.plan({"round": 1, "cuts": None, "firm": None, "derates": None})
    assert (
        sizing.calls[0]["initial_cuts"] == {}
        and out["cuts"] == {}
        and out["cost_eur"] is None
    )
    assert sizing.calls[0]["n"].generators_t.p_max_pu.equals(n.generators_t.p_max_pu)
    t.inner = {"final": None}
    assert t.dispatch({}, {"round": 1})["evaluated"] == 0
    t.inner = {"final": {"checks": None, "not_run": None}}
    assert t.dispatch({}, {"round": 1})["evaluated"] == 0
    t.inner = {"final": {"checks": [{"name": "a", "ok": False, "cut": None}]}}
    assert t.dispatch({}, {"round": 1})["cuts"] == {}


def test_the_dispatch_source_names_the_committed_basis_or_the_setting():
    _, t = _template(Sizing())
    t.inp = dataclasses.replace(t.inp, uc_inner="relaxed", reduce=True)
    t.inner = {"final": {"checks": []}, "committed_basis": "project"}
    assert t.dispatch({}, {})["source"].endswith("on the plan's project dispatch")
    t.inner = {"final": {"checks": []}}
    assert t.dispatch({}, {})["source"].endswith("on the plan's relaxed dispatch")


@pytest.mark.parametrize(
    "refused, expect", [(None, None), ("no unit data", ["firm floor (no unit data)"])]
)
def test_a_refused_firm_floor_is_named_as_not_evaluated(monkeypatch, refused, expect):
    monkeypatch.setattr(
        FT.X,
        "constraints_out",
        lambda model, gens, target, run, **kw: {
            "rows": [],
            "need_text": "why",
            "floor": {"refused": refused},
            "check": {"meets_target": True, "availability": 0.995},
        },
    )
    _, t = _template(Sizing())
    out = t.ram({}, {"round": 1})
    assert out.get("not_evaluated") == expect and "firm" not in out


@pytest.mark.parametrize(
    "where, due",
    [
        ("no folder", True),
        ("campus file", True),
        ("unreadable campus file", True),
        ("broken link", True),
        ("campus file at the folder root only", False),
        ("no campus file", False),
    ],
)
def test_a_campus_check_is_due_unless_the_project_has_no_campus_file(
    tmp_path, where, due
):
    """GK A G1: "not run" holds only when the folder is known and has no campus file where the campus service
    keeps it (``campus_electrical/campus_input.yaml``, as ``solve_capture.sidecars()`` snapshots it)."""
    from services.campus_electrical_service import CAMPUS_FILE, SUBDIR

    campus = tmp_path / SUBDIR / CAMPUS_FILE
    campus.parent.mkdir()
    if where == "campus file":
        campus.write_text("buses: []\n")
    elif where == "unreadable campus file":
        campus.write_bytes(b"\xff\xfe not yaml")
        campus.chmod(0)
    elif where == "broken link":
        campus.symlink_to(tmp_path / "gone.yaml")
    elif where == "campus file at the folder root only":
        (tmp_path / CAMPUS_FILE).write_text("buses: []\n")
    assert f"{SUBDIR}/{CAMPUS_FILE}" in solve_capture.sidecars()
    _, t = _template(Sizing(), storage_dir=None if where == "no folder" else tmp_path)
    t.inner = {"final": {"checks": [NO_CAMPUS]}, "committed_basis": "project"}
    out = t.dispatch({}, {"round": 1})
    if due:
        assert out["not_run"] == []
        assert out["not_evaluated"] == ["campus_flow (needs a campus model)"]
    else:
        assert out["not_run"] == ["campus_flow"] and out["not_evaluated"] == []
