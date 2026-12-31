"""Generator-contingency SCUC (DC study chain 22): `services/solver/scuc.py`."""

from __future__ import annotations

import queue

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.solver import operating_reserve, scuc, scuc_view, solve_rules
from services.solver.operational import run_windows
from services.solver.runtime import ValidationRefused
from services.solver_service import SolverConfig, build_lp_chain

LOAD = 100.0
UNIT = 60.0


def _fleet(units=3, *, hours=4, freq="h", load=LOAD, ramp=None) -> pypsa.Network:
    """``units`` identical 60 MW committable gensets (min stable load 30 %, a stand-by cost so commitment costs
    something), cheapest first, serving a flat load."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq=freq))
    n.add("Carrier", "gas")
    n.add("Carrier", "battery")
    n.add("Bus", "site", carrier="AC")
    n.add("Load", "dc", bus="site", p_set=load)
    for i in range(units):
        kw = dict(ramp_limit_up=ramp) if ramp is not None else {}
        n.add(
            "Generator",
            f"g{i + 1}",
            bus="site",
            carrier="gas",
            committable=True,
            p_nom=UNIT,
            p_min_pu=0.3,
            marginal_cost=50.0 + i,
            stand_by_cost=100.0,
            **kw,
        )
    return n


def _solve(n, cfg=None, **kw):
    q: queue.SimpleQueue = queue.SimpleQueue()
    fn = scuc._wrap_with_scuc(n, None, SolverConfig(**(cfg or {})), q)
    status, _ = n.optimize(solver_name="highs", extra_functionality=fn, **kw)
    assert status == "ok"
    scuc.finish(n)
    return fn


def _committed(n) -> int:
    """The most units online at once."""
    return int(round(n.generators_t.status.sum(axis=1).max()))


ON = {"scuc": True}


# ── acceptance: plain UC commits too little, SCUC one more ─────────────────


def test_plain_uc_commits_too_little_and_scuc_one_more():
    plain = _fleet()
    _solve(plain)
    assert (
        _committed(plain) == 2
    )  # 120 MW online for 100 MW: losing one leaves 10 MW of headroom for 50 MW
    secure = _fleet()
    _solve(secure, ON)
    assert _committed(secure) == 3
    # The other two hold the lost unit's output: 2 × (60 − 33.3) ≥ 33.3.
    p = secure.generators_t.p
    for g in p.columns:
        others = [x for x in p.columns if x != g]
        head = (UNIT - p[others]).sum(axis=1)
        assert (head >= p[g] - 1e-6).all()


def test_off_returns_the_user_function_and_adds_nothing():
    n = _fleet()
    marker = object()
    assert scuc._wrap_with_scuc(n, marker, SolverConfig()) is marker
    a = _fleet()
    _solve(a)
    b = _fleet()
    b.optimize(solver_name="highs")
    assert a.objective == pytest.approx(b.objective)
    assert not any(str(c).startswith(scuc.ROW) for c in a.model.constraints)
    assert not any(str(v).startswith("SCUC") for v in a.model.variables)
    assert scuc.META_KEY not in a.meta


def test_off_clears_a_stale_record():
    n = _fleet()
    n.meta[scuc.META_KEY] = {"builds": []}
    scuc._wrap_with_scuc(n, None, SolverConfig())
    assert scuc.META_KEY not in n.meta


def test_the_lp_chain_carries_the_rows():
    n = _fleet()
    fn = build_lp_chain(n, SolverConfig(**ON), None)
    n.optimize(solver_name="highs", extra_functionality=fn)
    assert any(str(c).startswith(scuc.ROW) for c in n.model.constraints)
    assert _committed(n) == 3


# ── the contingency list ────────────────────────────────────────────────────


def test_the_automatic_list_names_every_on_off_unit():
    n = _fleet()
    n.add("Generator", "small", bus="site", carrier="gas", committable=True, p_nom=10.0)
    n.add("Generator", "none", bus="site", carrier="gas", committable=True, p_nom=0.0)
    assert scuc.auto_contingencies(n) == [
        ("Generator", "g1"),
        ("Generator", "g2"),
        ("Generator", "g3"),
        ("Generator", "small"),
    ]


def test_a_unit_the_run_can_build_is_listed_at_any_size():
    n = _fleet(units=1)
    n.add(
        "Generator",
        "big",
        bus="site",
        carrier="gas",
        committable=True,
        p_nom=10.0,
        p_nom_extendable=True,
        p_nom_max=80.0,
    )
    n.add(
        "Generator",
        "open",
        bus="site",
        carrier="gas",
        committable=True,
        p_nom=40.0,
        p_nom_extendable=True,
    )
    n.add(
        "Generator",
        "never",
        bus="site",
        carrier="gas",
        committable=True,
        p_nom_extendable=True,
        p_nom_max=0.0,
    )
    assert scuc.auto_contingencies(n) == [
        ("Generator", "big"),
        ("Generator", "g1"),
        ("Generator", "open"),
    ]


def test_every_battery_and_the_grid_import_are_listed():
    n = _fleet(units=1)
    for name, p in (("bess-a", 20.0), ("bess-b", 30.0)):
        n.add(
            "StorageUnit", name, bus="site", carrier="battery", p_nom=p, max_hours=2.0
        )
    n.add("Bus", "grid", carrier="AC")
    n.add("Link", "poc", bus0="grid", bus1="site", p_nom=80.0)
    n.links.loc["poc", "eh_role"] = "grid_import"
    assert scuc.auto_contingencies(n) == [
        ("Generator", "g1"),
        ("StorageUnit", "bess-a"),
        ("StorageUnit", "bess-b"),
        ("Link", "poc"),
    ]


def _with_an_import(units=3):
    n = _fleet(units=units)
    n.add("StorageUnit", "bess", bus="site", carrier="battery", p_nom=1.0, max_hours=1)
    n.add("Bus", "grid", carrier="AC")
    n.add("Generator", "far", bus="grid", carrier="gas", p_nom=5.0, marginal_cost=500.0)
    n.add("Link", "poc", bus0="grid", bus1="site", p_nom=5.0)
    n.links.loc["poc", "eh_role"] = "grid_import"
    return n


OFF = {
    "Generator": {"bus": "site", "carrier": "gas", "committable": True, "p_nom": 200.0},
    "StorageUnit": {"bus": "site", "carrier": "battery", "p_nom": 200.0},
    "Link": {"bus0": "grid", "bus1": "site", "p_nom": 200.0},
}


@pytest.mark.parametrize("kind", OFF)
@pytest.mark.parametrize("named", [False, True])
def test_a_switched_off_part_is_no_loss_to_cover(kind, named):
    """Unnamed, those in service are covered; named, the run says that it covers no such loss."""
    without, n = _with_an_import(), _with_an_import()
    n.add(kind, "off", active=False, **OFF[kind])
    if kind == "Link":
        n.links.loc["off", "eh_role"] = "grid_import"
    assert scuc.auto_contingencies(n) == scuc.auto_contingencies(without)
    cfg = {**ON, "scuc_contingencies": ["off", "g1"]} if named else ON
    same = {**ON, "scuc_contingencies": ["g1"]} if named else ON
    assert [i[:3] for i in scuc.issues(n, cfg)] == (
        [("warning", "scuc_contingency_switched_off", "off")] if named else []
    )
    _solve(n, cfg)
    _solve(without, same)
    assert n.objective == pytest.approx(without.objective)
    records = [x.meta[scuc.META_KEY]["contingencies"] for x in (n, without)]
    assert records[0] == records[1]


def test_the_run_log_names_a_switched_off_loss():
    n, q = _fleet(), queue.SimpleQueue()
    n.generators.loc["g1", "active"] = False
    cfg = {**ON, "scuc_contingencies": ["g1"]}
    scuc._wrap_with_scuc(n, None, cfg, q)
    lines = [str(q.get()) for _ in range(q.qsize())]
    assert [
        s
        for s in lines
        if "“g1” is switched off, so the run doesn't cover its loss" in s
    ]


def test_an_edited_list_replaces_the_automatic_one():
    n = _fleet()
    n.add(
        "Generator",
        "small",
        bus="site",
        carrier="gas",
        committable=True,
        p_nom=10.0,
        p_min_pu=0.0,
        marginal_cost=10.0,
    )
    _solve(n, {**ON, "scuc_contingencies": ["small"]})
    assert n.meta[scuc.META_KEY]["contingencies"] == [
        {"component": "Generator", "name": "small"}
    ]
    # Losing the 10 MW unit needs 10 MW of headroom: two big units hold 20 MW, so no third is committed.
    assert int(round(n.generators_t.status[["g1", "g2", "g3"]].sum(axis=1).max())) == 2


@pytest.mark.parametrize(
    "cfg, code",
    [
        ({"scuc_contingencies": ["nope"]}, "scuc_contingency_unknown"),
        ({"scuc_response_min": 0.0}, "scuc_response_time"),
        ({"scuc_response_min": float("nan")}, "scuc_response_time"),
    ],
)
def test_a_bad_setting_is_refused_before_any_build(cfg, code):
    n = _fleet()
    cfg = {**ON, **cfg}
    assert [c for _, c, _, _ in scuc.issues(n, cfg)] == [code]
    with pytest.raises(ValidationRefused) as exc:
        scuc._wrap_with_scuc(n, None, cfg)
    assert [i.code for i in exc.value.issues] == [code]
    assert scuc.META_KEY not in n.meta


def test_a_name_on_two_components_is_refused():
    n = _fleet(units=1)
    n.add("StorageUnit", "g1", bus="site", carrier="battery", p_nom=5.0)
    assert [
        c for _, c, _, _ in scuc.issues(n, {**ON, "scuc_contingencies": ["g1"]})
    ] == ["scuc_contingency_unknown"]


def test_the_preflight_lists_the_refusal():
    from services.validation_service import validate_for_run

    n = _fleet()
    cfg = SolverConfig(**ON, scuc_contingencies=["nope"])
    codes = [i.code for i in validate_for_run(n, cfg)]
    assert "scuc_contingency_unknown" in codes


# ── responders ──────────────────────────────────────────────────────────────


def test_a_battery_covers_the_loss_in_place_of_a_third_unit():
    n = _fleet()
    n.add(
        "StorageUnit",
        "bess",
        bus="site",
        carrier="battery",
        p_nom=60.0,
        max_hours=2.0,
        cyclic_state_of_charge=False,
        state_of_charge_initial=120.0,
    )
    _solve(n, {**ON, "scuc_contingencies": ["g1", "g2", "g3"]})
    assert _committed(n) == 2


def test_a_load_side_battery_neither_responds_nor_is_listed():
    # DC 04 roles: a load-side battery holds its headroom for smoothing and ride-through.
    n = _fleet()
    n.add(
        "StorageUnit",
        "bess",
        bus="site",
        carrier="battery",
        p_nom=60.0,
        max_hours=2.0,
        cyclic_state_of_charge=False,
        state_of_charge_initial=120.0,
    )
    n.storage_units["eh_bess_role"] = "load_side"
    assert ("StorageUnit", "bess") not in scuc.auto_contingencies(n)
    _solve(n, {**ON, "scuc_contingencies": ["g1", "g2", "g3"]})
    assert _committed(n) == 3
    assert scuc._AUX_S not in n.model.variables


def test_the_lost_battery_is_not_its_own_responder():
    n = _fleet(units=2, load=50.0)
    n.add(
        "StorageUnit",
        "bess",
        bus="site",
        carrier="battery",
        p_nom=60.0,
        max_hours=2.0,
        marginal_cost=-1.0,
        cyclic_state_of_charge=False,
        state_of_charge_initial=120.0,
    )
    _solve(n, {**ON, "scuc_contingencies": ["bess"]})
    p = n.storage_units_t.p_dispatch["bess"]
    head = (n.generators_t.status * UNIT - n.generators_t.p).sum(axis=1)
    assert (head >= p - 1e-6).all()
    assert p.max() > 1.0  # it still runs, covered by the gensets alone


def _import_site(export=False):
    n = _fleet(units=2)
    n.add("Bus", "grid", carrier="AC")
    n.add(
        "Generator",
        "utility",
        bus="grid",
        carrier="gas",
        p_nom=200.0,
        marginal_cost=500.0 if export else 1.0,
    )
    n.add(
        "Link",
        "poc",
        bus0="grid",
        bus1="site",
        p_nom=80.0,
        p_min_pu=-1.0 if export else 0.0,
        efficiency=0.98,
    )
    n.links.loc["poc", "eh_role"] = "grid_import"
    if export:
        n.add("Load", "neighbour", bus="grid", p_set=30.0)
        n.add(
            "Generator", "pv", bus="site", carrier="gas", p_nom=200.0, marginal_cost=0.0
        )
    return n


def test_losing_the_grid_import_needs_local_headroom():
    plain = _import_site()
    _solve(plain)
    assert _committed(plain) == 1
    secure = _import_site()
    _solve(secure, {**ON, "scuc_contingencies": ["poc"]})
    assert _committed(secure) == 2
    imp = secure.links_t.p0["poc"]
    head = (
        secure.generators_t.status[["g1", "g2"]] * UNIT
        - secure.generators_t.p[["g1", "g2"]]
    ).sum(axis=1)
    assert (head >= imp - 1e-6).all()


def test_an_exporting_import_link_binds_nothing():
    plain = _import_site(export=True)
    _solve(plain)
    secure = _import_site(export=True)
    _solve(secure, {**ON, "scuc_contingencies": ["poc"]})
    assert (secure.links_t.p0["poc"] < 0).all()
    assert secure.objective == pytest.approx(plain.objective, abs=1e-6)


# ── the response-time ramp cap ──────────────────────────────────────────────


def _coef(n, con, name):
    c = n.model.constraints[con]
    coeffs = c.coeffs.sel(name=name).isel(snapshot=0).values
    return sorted(
        float(abs(x)) for x in np.ravel(coeffs) if np.isfinite(x) and abs(x) != 1.0
    )


def test_the_ramp_cap_reads_the_snapshot_length():
    # 30-minute snapshots, ramp 1 p.u. per snapshot, 10-minute response: 60 × 1 × 10/30 = 20 MW (10 if hourly).
    # Ramp 0.5: 60 × 0.5 × 10/30 = 10 MW (5 if hourly); a fixed unit of 40 MW: 40 × 0.5 × 10/30.
    n = _fleet(freq="30min", ramp=0.5)
    n.add(
        "Generator",
        "f",
        bus="site",
        carrier="gas",
        p_nom=40.0,
        ramp_limit_up=0.5,
        marginal_cost=90.0,
    )
    assert scuc.snapshot_minutes(n, n.snapshots) == 30.0
    _solve(n, ON)
    assert _coef(n, f"{scuc._AUX_G}-ramp-status", "g1") == [pytest.approx(10.0)]
    rhs = float(
        n.model.constraints[f"{scuc._AUX_G}-ramp-fixed"]
        .rhs.sel(name="f")
        .isel(snapshot=0)
    )
    assert rhs == pytest.approx(40.0 * 0.5 / 3)


def test_the_ramp_cap_binds():
    # Hourly, ramp 1 p.u./h, 10 min: each unit answers at most 10 MW. Three units at 33 MW each leave 20 MW for
    # a 33 MW loss; four at 25 MW leave 30 MW.
    loose = _fleet(units=4)
    _solve(loose, ON)
    assert _committed(loose) == 3
    tight = _fleet(units=4, ramp=1.0)
    _solve(tight, ON)
    assert _committed(tight) == 4


def test_a_rep_day_gap_is_not_a_step():
    idx = pd.DatetimeIndex(
        list(pd.date_range("2030-01-01", periods=4, freq="h"))
        + list(pd.date_range("2030-07-01", periods=4, freq="h"))
    )
    n = pypsa.Network()
    n.set_snapshots(idx)
    assert scuc.snapshot_minutes(n, n.snapshots) == 60.0


# ── with the operating reserve (GK A S1) ────────────────────────────────────


def test_the_same_headroom_never_counts_twice():
    def run(cfg):
        n = _fleet(units=4)
        fn = build_lp_chain(n, SolverConfig(**cfg), None)
        status, _ = n.optimize(solver_name="highs", extra_functionality=fn)
        assert status == "ok"
        return _committed(n)

    reserve = {"reserve_share_load": 0.5}
    assert run(reserve) == 3
    assert run(ON) == 3
    assert run({**ON, **reserve}) == 4


# ── rolling windows, relaxed UC, runtime ───────────────────────────────────


def test_every_rolling_window_is_recorded():
    n = _fleet(hours=6)
    fn = scuc._wrap_with_scuc(n, None, SolverConfig(**ON))
    records = run_windows(
        n,
        horizon=2,
        overlap=0,
        reference=True,
        solver_name="highs",
        extra_functionality=fn,
    )
    rec = scuc.finish(n)
    assert len(records) == 3
    assert [b["window"] for b in rec["builds"]] == [
        0,
        1,
        2,
    ]  # the reference run solves a copy
    assert all(b["solve_s"] is not None and b["solve_s"] >= 0 for b in rec["builds"])
    assert int(round(n.generators_t.status.sum(axis=1).max())) == 3


def test_relaxed_uc_takes_the_rows():
    n = _fleet()
    _solve(n, ON, linearized_unit_commitment=True)
    assert any(str(c).startswith(scuc.ROW) for c in n.model.constraints)
    p = n.generators_t.p
    status = n.generators_t.status
    for g in p.columns:
        others = [x for x in p.columns if x != g]
        head = (status[others] * UNIT - p[others]).sum(axis=1)
        assert (head >= p[g] - 1e-6).all()


def test_runtime_is_reported():
    n = _fleet()
    _solve(n, ON)
    rec = n.meta[scuc.META_KEY]
    assert rec["response_min"] == scuc.DEFAULT_RESPONSE_MIN
    (build,) = rec["builds"]
    assert build["rows"] == 3 * len(n.snapshots)
    assert build["build_s"] >= 0 and build["solve_s"] >= 0
    assert "_built_at" not in build
    assert rec["build_s"] == pytest.approx(build["build_s"])
    assert rec["solve_s"] == pytest.approx(build["solve_s"])


# ── parity with the operating reserve's headroom forms (GK A S2) ───────────


def _aux_bounds(m, var: str):
    """Each auxiliary variable's tightest upper bound at the solved point, from every ≤ row it sits in:
    ``x + (rhs − lhs)/coef`` for its positive coefficient. Rows on other variables are ignored."""
    import xarray as xr

    x = m.variables[var]
    labels = x.labels
    best = xr.full_like(x.solution, np.inf, dtype=float)
    for name in m.constraints:
        c = m.constraints[name]
        if str(c.sign.values.flat[0]) != "<=" or "name" not in c.coeffs.dims:
            continue
        if "snapshot" not in c.coeffs.dims:
            continue
        lab = labels.sel(
            name=[nm for nm in labels.indexes["name"] if nm in c.coeffs.indexes["name"]]
        )
        if lab.sizes["name"] == 0:
            continue
        co = c.coeffs.sel(name=lab.indexes["name"])
        vs = c.vars.sel(name=lab.indexes["name"])
        k = co.where(vs == lab).fillna(0.0).sum("_term")
        if not bool((k > 0).any()):
            continue
        slack = c.rhs.sel(name=lab.indexes["name"]) - c.lhs.solution.sel(
            name=lab.indexes["name"]
        )
        bound = x.solution.sel(name=lab.indexes["name"]) + (slack / k).where(
            k > 0, np.inf
        )
        best.loc[dict(name=lab.indexes["name"])] = np.minimum(
            best.sel(name=lab.indexes["name"]), bound
        )
    return best


def _mixed_fleet():
    from tests.test_homer_operating_reserve import _mixed_fleet as fleet

    n = fleet()
    n.storage_units.loc["flex", "p_nom_min"] = (
        5.0  # a sized extendable battery, so its rows bound something
    )
    # The committable unit is the cheapest, so it is committed in some snapshots and its form bounds something.
    n.generators.loc["uc", "marginal_cost"] = 1.0
    return n


def _row_bound(m, con: str, var: str):
    """The bound one ≤ row puts on ``var`` at the solved point, per snapshot and name: x + (rhs − lhs)/coef."""
    x = m.variables[var]
    c = m.constraints[con]
    names = list(c.coeffs.indexes["name"])
    lab = x.labels.sel(name=names)
    k = c.coeffs.where(c.vars == lab).fillna(0.0).sum("_term")
    slack = c.rhs - c.lhs.solution
    return (x.solution.sel(name=names) + (slack / k).where(k > 0, np.inf)).transpose(
        "snapshot", "name"
    )


def test_each_response_row_matches_its_reserve_row():
    from services.solver import operating_reserve as opres

    n = _mixed_fleet()
    fn = build_lp_chain(n, SolverConfig(reserve_share_load=0.2, scuc=True), None)
    assert n.optimize(solver_name="highs", extra_functionality=fn)[0] == "ok"
    assert n.generators_t.status["uc"].sum() >= 1  # the committed form is exercised
    m = n.model
    pairs = [
        (f"{opres._AUX}-{t}", opres._AUX, f"{scuc._AUX_S}-{t}", scuc._AUX_S)
        for t in ("power-fixed", "power-ext", "energy", "energy-cancel")
    ] + [
        (
            f"{opres._AUX_G}-capacity",
            opres._AUX_G,
            f"{scuc._AUX_G}-capacity-committable",
            scuc._AUX_G,
        ),
        (
            f"{opres._AUX_G}-status",
            opres._AUX_G,
            f"{scuc._AUX_G}-status-committable",
            scuc._AUX_G,
        ),
    ]
    for res_con, res_var, our_con, our_var in pairs:
        ours = _row_bound(m, our_con, our_var)
        theirs = _row_bound(m, res_con, res_var).sel(name=list(ours.indexes["name"]))
        np.testing.assert_allclose(
            ours.values, theirs.values, atol=1e-6, err_msg=our_con
        )
    # The three forms the reserve holds inside its row, against their closed forms at the solved point.
    g, gt = n.generators, n.generators_t
    pmax = n.get_switchable_as_dense("Generator", "p_max_pu")
    expected = {
        ("status", "uc"): gt.status["uc"] * g.at["uc", "p_nom"] * pmax["uc"]
        - gt.p["uc"],
        ("capacity", "ext"): g.at["ext", "p_nom_opt"] * pmax["ext"] - gt.p["ext"],
        ("fixed", "fix"): g.at["fix", "p_nom"] * pmax["fix"] - gt.p["fix"],
    }
    for (tag, unit), want in expected.items():
        got = _row_bound(m, f"{scuc._AUX_G}-{tag}", scuc._AUX_G).sel(name=unit).values
        np.testing.assert_allclose(got, want.to_numpy(), atol=1e-6, err_msg=tag)


def test_the_response_forms_match_the_operating_reserve():
    from services.solver import operating_reserve as opres

    n = _mixed_fleet()
    a = 0.2
    fn = build_lp_chain(n, SolverConfig(reserve_share_load=a, scuc=True), None)
    status, _ = n.optimize(solver_name="highs", extra_functionality=fn)
    assert status == "ok"
    m = n.model
    row = m.constraints[opres.ROW]
    load = opres._load_mw(n, opres.assets(n)["loads"], n.snapshots).to_numpy()
    # The reserve row's headroom: its LHS with each auxiliary at its bound, plus the fixed units' constant.
    held = row.lhs.solution.to_numpy() + (a * load - row.rhs.to_numpy())
    for aux in (opres._AUX, opres._AUX_G):
        if aux in m.variables:
            held = held - m.variables[aux].solution.sum("name").to_numpy()
            held = held + _aux_bounds(m, aux).sum("name").to_numpy()
    # SCUC's per-unit response bounds, summed.
    resp = sum(
        _aux_bounds(m, aux).sum("name").to_numpy()
        for aux in (scuc._AUX_G, scuc._AUX_S)
        if aux in m.variables
    )
    assert set(m.variables[scuc._AUX_G].indexes["name"]) == {"fix", "ext", "uc", "both"}
    assert set(m.variables[scuc._AUX_S].indexes["name"]) == {"bess", "flex"}
    np.testing.assert_allclose(resp, held, atol=1e-6)


# ── fingerprints (GK A S8) ──────────────────────────────────────────────────


def test_a_default_config_keeps_the_master_fingerprint():
    from dataclasses import asdict

    from services.reliability_goal import goal_free_config

    cfg = goal_free_config(SolverConfig())
    assert SolverConfig().scuc_response_min is None
    assert not {"scuc", "scuc_contingencies", "scuc_response_min"} & set(cfg)
    assert {"scuc", "scuc_contingencies", "scuc_response_min"} <= set(
        asdict(SolverConfig())
    )


def test_the_import_loss_is_its_delivered_power():
    n = _import_site()
    _solve(n, {**ON, "scuc_contingencies": ["poc"]})
    c = n.model.constraints[f"{scuc._AUX_L}-poc"]
    t = n.snapshots[0]
    label = n.model.variables["Link-p"].labels.sel(name="poc", snapshot=t).item()
    row = c.vars.sel(snapshot=t).values.ravel()
    co = c.coeffs.sel(snapshot=t).values.ravel()
    assert float(co[row == label].sum()) == pytest.approx(-0.98)
    assert str(c.sign.sel(snapshot=t).item()) == ">="


def test_an_export_never_lowers_the_reserve_requirement():
    # Exporting, the import's loss is 0, not η·p < 0: the row holds the operating reserve in full.
    reserve = {"reserve_share_load": 0.5}
    plain = _import_site(export=True)
    fn = build_lp_chain(plain, SolverConfig(**reserve), None)
    plain.optimize(solver_name="highs", extra_functionality=fn)
    secure = _import_site(export=True)
    fn = build_lp_chain(
        secure, SolverConfig(**ON, **reserve, scuc_contingencies=["poc"]), None
    )
    secure.optimize(solver_name="highs", extra_functionality=fn)
    assert (secure.links_t.p0["poc"] < 0).all()
    assert secure.objective == pytest.approx(plain.objective, abs=1e-6)
    loss = secure.model.variables[f"{scuc._AUX_L}-poc"].solution
    assert float(loss.min()) >= -1e-9


# ── mutant killers: settings, sizes, snapshot length, the record ───────────


def test_off_refuses_nothing():
    assert scuc.issues(_fleet(), {"scuc": False, "scuc_contingencies": ["nope"]}) == []


def test_an_infinite_response_time_is_refused():
    codes = [
        c
        for _, c, _, _ in scuc.issues(
            _fleet(), {**ON, "scuc_response_min": float("inf")}
        )
    ]
    assert codes == ["scuc_response_time"]


def test_a_dict_config_without_a_list_takes_the_automatic_one():
    n = _fleet()
    assert scuc.contingencies(n, {"scuc": True}) == scuc.auto_contingencies(n)


def test_a_zero_size_unit_and_a_non_battery_are_not_listed():
    n = _fleet(units=0)
    n.add("Generator", "idle", bus="site", carrier="gas", committable=True, p_nom=0.0)
    n.add("Carrier", "hydro")
    n.add("StorageUnit", "dam", bus="site", carrier="hydro", p_nom=100.0)
    assert scuc.auto_contingencies(n) == []


def test_no_contingency_adds_no_row():
    n = _fleet(units=0)
    n.add("Generator", "pv", bus="site", carrier="gas", p_nom=200.0, marginal_cost=1.0)
    q: queue.SimpleQueue = queue.SimpleQueue()
    fn = scuc._wrap_with_scuc(n, None, SolverConfig(**ON), q)
    assert n.optimize(solver_name="highs", extra_functionality=fn)[0] == "ok"
    assert not any(str(c).startswith(scuc.ROW) for c in n.model.constraints)
    assert n.meta[scuc.META_KEY]["builds"][0]["rows"] == 0
    assert not any(str(v).startswith("SCUC") for v in n.model.variables)


def test_an_unbounded_committable_extendable_unit_holds_nothing():
    n = _fleet()
    n.add(
        "Generator",
        "open",
        bus="site",
        carrier="gas",
        committable=True,
        p_nom_extendable=True,
        marginal_cost=500.0,
        capital_cost=1.0,
    )
    q: queue.SimpleQueue = queue.SimpleQueue()
    fn = scuc._wrap_with_scuc(n, None, SolverConfig(**ON, scuc_contingencies=["g1"]), q)
    n.optimize(solver_name="highs", extra_functionality=fn)
    log = []
    while not q.empty():
        log.append(str(q.get_nowait()))
    assert any(
        "WARNING" in x and "open" in x and "hold no reserve here" in x for x in log
    )
    assert "open" not in set(n.model.variables[scuc._AUX_G].indexes["name"])


def _row(m, i, t) -> tuple[dict[int, float], float]:
    """``({variable label: coefficient}, right-hand side)`` of a loss's row, with what the fleet can still add
    (``_AUX_T``) put in by its own definition."""

    def terms(c):
        out: dict[int, float] = {}
        for v, k in zip(
            c.vars.sel(snapshot=t).values.ravel(),
            c.coeffs.sel(snapshot=t).values.ravel(),
            strict=True,
        ):
            if v >= 0:
                out[int(v)] = out.get(int(v), 0.0) + float(k)
        return out, float(c.rhs.sel(snapshot=t))

    row, rhs = terms(m.constraints[f"{scuc.ROW}-{i}"])
    spare, held = terms(m.constraints[scuc._AUX_T])
    label = int(m.variables[scuc._AUX_T].labels.sel(snapshot=t).item())
    assert row[label] == spare[label] == 1.0
    return {
        v: row.get(v, 0.0) - spare.get(v, 0.0) for v in {*row, *spare} - {label}
    }, rhs - held


def test_the_operating_reserve_requirement_is_on_the_row():
    n = _fleet()
    n.add("Carrier", "solar")
    n.add("Carrier", "onwind")
    n.add("Generator", "pv", bus="site", carrier="solar", p_nom=20.0)
    n.add("Generator", "wt", bus="site", carrier="onwind", p_nom=20.0)
    cfg = SolverConfig(
        **ON,
        scuc_contingencies=["g1"],
        reserve_share_load=0.2,
        reserve_share_pv=0.3,
        reserve_share_wind=0.4,
    )
    q: queue.SimpleQueue = queue.SimpleQueue()
    n.optimize.create_model()
    scuc._wrap_with_scuc(n, None, cfg, q)(n, n.snapshots)
    t = n.snapshots[0]
    coef, rhs = _row(n.model, 0, t)
    gp = n.model.variables["Generator-p"].labels.sel(snapshot=t)
    assert {
        g: coef.get(gp.sel(name=g).item(), 0.0) for g in ("pv", "wt", "g1")
    } == pytest.approx({"pv": -0.3, "wt": -0.4, "g1": -1.0})
    assert rhs == pytest.approx(0.2 * LOAD)
    log = []
    while not q.empty():
        log.append(str(q.get_nowait()))
    assert any("on top of the operating reserve" in x for x in log)


def test_without_the_reserve_the_row_has_no_requirement():
    n = _fleet()
    q: queue.SimpleQueue = queue.SimpleQueue()
    n.optimize.create_model()
    scuc._wrap_with_scuc(n, None, SolverConfig(**ON), q)(n, n.snapshots)
    assert _row(n.model, 0, n.snapshots[0])[1] == 0.0
    log = []
    while not q.empty():
        log.append(str(q.get_nowait()))
    assert not any("operating reserve" in x for x in log)


@pytest.mark.parametrize("weight, minutes", [(0.5, 30.0), (0.25, 15.0), (0.0, 60.0)])
def test_snapshots_that_are_not_timestamps_read_the_weighting(weight, minutes):
    n = pypsa.Network()
    n.set_snapshots(range(3))
    n.snapshot_weightings.loc[:, "generators"] = weight
    assert scuc.snapshot_minutes(n, n.snapshots) == minutes
    one = pypsa.Network()
    one.set_snapshots(pd.date_range("2030-01-01", periods=1, freq="h"))
    one.snapshot_weightings.loc[:, "generators"] = weight
    assert scuc.snapshot_minutes(one, one.snapshots) == minutes


def test_a_multi_period_restart_is_not_a_step():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="30min"))
    sns = pd.MultiIndex.from_product([[2030, 2040], n.snapshots])
    assert scuc.snapshot_minutes(n, sns) == 30.0


def test_the_record_closes_once():
    n = _fleet()
    assert scuc.finish(n) is None
    _solve(n, ON)
    first = n.meta[scuc.META_KEY]["builds"][0]["solve_s"]
    scuc.finish(n)
    assert n.meta[scuc.META_KEY]["builds"][0]["solve_s"] == first


def test_a_generator_and_a_battery_may_share_a_name():
    # Responders are keyed by (component, name): losing Generator "x" keeps StorageUnit "x" as a responder.
    n = _fleet(units=2, load=50.0)
    n.add(
        "Generator",
        "x",
        bus="site",
        carrier="gas",
        committable=True,
        p_nom=UNIT,
        p_min_pu=0.3,
        marginal_cost=10.0,
        stand_by_cost=100.0,
    )
    n.add(
        "StorageUnit",
        "x",
        bus="site",
        carrier="battery",
        p_nom=60.0,
        max_hours=2.0,
        cyclic_state_of_charge=False,
        state_of_charge_initial=120.0,
    )
    q: queue.SimpleQueue = queue.SimpleQueue()
    n.optimize.create_model()
    scuc._wrap_with_scuc(n, None, {"scuc": True}, q)(n, n.snapshots)
    m = n.model
    rows = [str(c) for c in m.constraints if str(c).startswith(scuc.ROW)]
    listed = n.meta[scuc.META_KEY]["contingencies"]
    i = listed.index({"component": "Generator", "name": "x"})
    t = n.snapshots[0]
    coef, _ = _row(m, i, t)
    su = m.variables[scuc._AUX_S].labels.sel(name="x", snapshot=t).item()
    gen = m.variables[scuc._AUX_G].labels.sel(name="x", snapshot=t).item()
    # The battery still responds to the generator's loss, the lost generator does not.
    assert (coef[su], coef[gen]) == (1.0, 0.0)
    assert rows


# ── the words the Issues panel shows (UX 40) ───────────────────────────────


def test_the_refusals_read_as_the_user_sees_them():
    from services.issue_titles import issue_title

    n = _fleet(units=1)
    n.add("StorageUnit", "g1", bus="site", carrier="battery", p_nom=5.0)
    msgs = {
        (code, name): msg
        for _, code, name, msg in scuc.issues(
            n, {**ON, "scuc_response_min": 0.0, "scuc_contingencies": ["gen_x", "g1"]}
        )
    }
    assert msgs == {
        (
            "scuc_response_time",
            "",
        ): "Response time: enter a positive number of minutes (it is 0 now).",
        ("scuc_contingency_unknown", "gen_x"): (
            "Losses to cover: “gen_x” is not a unit, battery or grid link of this network. "
            "Correct the name or remove it."
        ),
        ("scuc_contingency_unknown", "g1"): (
            "Losses to cover: “g1” names both a unit and a battery. Rename one of them."
        ),
    }
    assert issue_title("scuc_contingency_unknown") == (
        "Losses to cover names something that is not in the network"
    )
    assert (
        issue_title("scuc_response_time")
        == "Response time is not a positive number of minutes"
    )
    nan = scuc.issues(n, {**ON, "scuc_response_min": float("nan")})
    assert (
        nan[0][3]
        == "Response time: enter a positive number of minutes (it is not a number now)."
    )
    for text in [
        *msgs.values(),
        issue_title("scuc_contingency_unknown"),
        issue_title("scuc_response_time"),
    ]:
        assert "SCUC" not in text and "'" not in text and "; got" not in text
        assert not any(c in text for c in ("Generator", "StorageUnit", "Link"))


# ── every unit that runs is covered (E1-52) ─────────────────────────────────


def _covered(n) -> bool:
    """Whether, in every hour, the units still running can make up the loss of any one of them."""
    p, on = n.generators_t.p, n.generators_t.status
    size = n.generators["p_nom"]
    for g in p.columns:
        others = [x for x in p.columns if x != g]
        head = (on[others] * size[others] - p[others]).sum(axis=1)
        if (head < p[g] - 1e-6).any():
            return False
    return True


def _two_periods(big=True):
    """Three units of 60 MW in both periods, and one of 80 MW from 2040 that is dear and stays off."""
    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=4, freq="h")
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], hours]))
    n.investment_periods = [2030, 2040]
    n.add("Carrier", "gas")
    n.add("Bus", "site")
    n.add("Load", "dc", bus="site", p_set=LOAD)
    unit = {
        "bus": "site",
        "carrier": "gas",
        "committable": True,
        "p_min_pu": 0.3,
        "stand_by_cost": 100.0,
        "lifetime": 50.0,
    }
    for i in range(3):
        n.add(
            "Generator",
            f"g{i + 1}",
            p_nom=UNIT,
            marginal_cost=50.0 + i,
            build_year=2030,
            **unit,
        )
    if big:
        n.add(
            "Generator", "big", p_nom=80.0, marginal_cost=90.0, build_year=2040, **unit
        )
    return n


@pytest.mark.parametrize("big", [False, True])
def test_a_larger_unit_of_a_later_period_leaves_no_loss_uncovered(big):
    n = _two_periods(big)
    _solve(n, ON, multi_investment_periods=True)
    running = n.generators_t.status.sum(axis=1).groupby(level=0).min()
    assert running.to_dict() == {2030: 3, 2040: 3}
    assert _covered(n)
    # Four rows in each period for each of the three units, and the later one's in its own period only.
    assert n.meta[scuc.META_KEY]["builds"][0]["rows"] == 24 + (4 if big else 0)


def test_the_largest_unit_that_stays_off_leaves_no_loss_uncovered():
    n = _fleet()
    n.add(
        "Generator",
        "big",
        bus="site",
        carrier="gas",
        committable=True,
        p_nom=80.0,
        p_min_pu=0.3,
        marginal_cost=90.0,
        stand_by_cost=100.0,
    )
    _solve(n, ON)
    assert n.generators_t.status["big"].max() == 0
    assert _covered(n)


def test_the_loss_of_the_battery_that_runs_is_covered():
    """The larger battery is empty: only the smaller one can be lost."""

    def net():
        n = _fleet(units=2, load=50.0)
        for name, size, energy in (("large", 50.0, 0.0), ("small", 30.0, 60.0)):
            n.add(
                "StorageUnit",
                name,
                bus="site",
                carrier="battery",
                p_nom=size,
                max_hours=2.0,
                inflow=0.0,
                cyclic_state_of_charge=False,
                state_of_charge_initial=energy,
                p_min_pu=0.0,
            )
        return n

    n = net()
    _solve(n, ON)
    p, on = n.generators_t.p, n.generators_t.status
    head = (on * UNIT - p).sum(axis=1)
    assert n.storage_units_t.p["small"].max() > 1.0
    assert (head >= n.storage_units_t.p["small"] - 1e-6).all()
    assert ("StorageUnit", "small") in scuc.auto_contingencies(n)


def test_a_unit_of_modules_is_one_loss():
    n = _fleet(units=2)
    n.add(
        "Generator",
        "modules",
        bus="site",
        carrier="gas",
        committable=True,
        p_nom_extendable=True,
        p_nom_mod=20.0,
        p_nom_max=60.0,
        capital_cost=1.0,
    )
    assert [x for _, x in scuc.auto_contingencies(n)] == ["g1", "g2", "modules"]


def test_what_is_not_covered_is_named():
    n = _with_an_import()
    n.add("Carrier", "solar")
    n.add("Generator", "pv", bus="site", carrier="solar", p_nom=20.0)
    n.add("Generator", "always on", bus="site", carrier="gas", p_nom=10.0)
    n.add("Generator", "switched off", bus="site", p_nom=10.0, active=False)
    n.add("Generator", "__voll_dc", bus="site", carrier="load", p_nom=1e6)
    # behind the grid import, whose loss is covered
    n.add("Generator", "far pv", bus="grid", carrier="solar", p_nom=20.0)
    n.add("Generator", "no size", bus="site", carrier="solar", p_nom=0.0)
    n.add("StorageUnit", "no battery", bus="site", carrier="battery", p_nom=0.0)
    n.add("Link", "own feeder", bus0="site", bus1="grid", p_nom=1.0)
    want = [("Generator", "always on"), ("Generator", "pv")]
    assert scuc.not_covered(n) == want
    assert ("StorageUnit", "no battery") not in scuc.auto_contingencies(n)
    _solve(n, ON)
    held = n.meta[scuc.META_KEY]["not_covered"]
    assert [(x["component"], x["name"]) for x in held] == want
    assert scuc_view.read(n)["not_covered"] == [
        {"kind": "Unit", "name": "always on"},
        {"kind": "Unit", "name": "pv"},
    ]
    _solve(n, {**ON, "scuc_contingencies": ["g1"]})
    assert scuc_view.read(n)["not_covered"] == []


@pytest.mark.parametrize("held", [None, "x", [1, None], 5])
def test_a_record_from_before_names_nothing_that_is_not_covered(held):
    n = _fleet()
    n.meta[scuc.META_KEY] = {"contingencies": [], "not_covered": held}
    assert scuc_view.read(n)["not_covered"] == []


def test_a_plan_from_before_is_out_of_date_where_the_list_grew():
    def reached(n, **cfg):
        return "unit_loss_cover" in solve_rules.touching(
            n, SolverConfig(**{**ON, **cfg})
        )

    n = _fleet()
    assert not reached(n)  # equal units: every one was on the list
    n.add("Generator", "small", bus="site", carrier="gas", committable=True, p_nom=10.0)
    assert reached(n)
    assert not reached(n, scuc=False)
    assert not reached(n, scuc_contingencies=["g1"])
    n.generators.loc["small", "active"] = False
    assert not reached(n)
    for name, size in (("a", 5.0), ("b", 6.0)):
        n.add("StorageUnit", name, bus="site", carrier="battery", p_nom=size)
    assert reached(n)


def _with_supplies(on_off: bool = True) -> pypsa.Network:
    """Three gensets beside supplies of every other kind; the fuel cell with or without on/off decisions."""
    n = _with_an_import()
    n.add("Bus", "h2", carrier="H2")
    n.add("Bus", "cell", carrier="battery")
    n.add("Bus", "heat", carrier="heat")
    n.add("Generator", "h2 supply", bus="h2", p_nom=200.0, marginal_cost=1.0)
    n.add(
        "Link",
        "fuel cell",
        bus0="h2",
        bus1="heat",
        bus2="site",
        efficiency=0.3,
        efficiency2=0.5,
        p_nom=100.0,
        committable=on_off,
    )
    n.add("Load", "warmth", bus="heat", p_set=0.0)
    n.add("Generator", "cooler", bus="heat", p_nom=99.0, p_min_pu=-1.0, p_max_pu=0.0)
    n.add("Generator", "boiler", bus="heat", carrier="gas", p_nom=9.0, committable=True)
    n.add("Link", "electrolyser", bus0="site", bus1="h2", p_nom=5.0, committable=True)
    n.add("Generator", "river", bus="site", carrier="ror", p_nom=9.0)
    n.add("Generator", "offtake", bus="site", p_nom=9.0, sign=-1.0)
    n.add("StorageUnit", "pumped", bus="site", carrier="PHS", p_nom=15.0, max_hours=6.0)
    n.add("Store", "cells", bus="cell", e_nom=40.0)
    n.add("Store", "tank", bus="site", e_nom=1.0)
    n.add("Store", "h2 tank", bus="h2", e_nom=1.0)
    n.add("Link", "charge", bus0="site", bus1="cell", p_nom=20.0)
    n.add("Link", "discharge", bus0="cell", bus1="site", p_nom=20.0)
    n.add("Link", "two-way", bus0="site", bus1="cell", p_nom=20.0, p_min_pu=-1.0)
    n.add("Link", "off", bus0="h2", bus1="site", p_nom=20.0, active=False)
    n.add("Link", "no size", bus0="h2", bus1="site")
    return n


def test_a_unit_built_as_a_link_is_covered_and_the_other_supplies_are_named():
    n = _with_supplies()
    names = [x for _, x in scuc.auto_contingencies(n)]
    assert names == ["g1", "g2", "g3", "bess", "fuel cell", "poc"]
    rest = [
        ("Generator", "river"),
        ("StorageUnit", "pumped"),
        ("Store", "tank"),
        ("Link", "discharge"),
        ("Link", "two-way"),
    ]
    assert scuc.not_covered(n) == rest
    assert ("Link", "fuel cell") in scuc.not_covered(_with_supplies(on_off=False))
    _solve(n, ON)
    page = scuc_view.read(n)
    assert {"kind": "Unit", "name": "fuel cell"} in page["losses"]
    assert {"kind": "Grid link", "name": "poc"} in page["losses"]
    kinds = ["Unit", "Storage", "Energy store", "Battery", "Battery"]
    assert [x["kind"] for x in page["not_covered"]] == kinds
    assert [(x["kind"], x["name"]) for x in scuc.pickable_links(n)] == [
        ("Battery", "discharge"),
        ("Unit", "fuel cell"),
        ("Battery", "two-way"),
        ("Grid link", "poc"),
    ]


def test_a_fuel_bus_that_does_not_say_what_it_carries_is_no_site():
    n = _fleet()
    n.add("Bus", "fuel")
    n.add("Generator", "supply", bus="fuel", carrier="gas", p_nom=9.0)
    n.add("Link", "turbine", bus0="fuel", bus1="site", p_nom=9.0)
    assert scuc.not_covered(n) == [("Link", "turbine")]


@pytest.mark.parametrize("named", [[], ["fuel cell"]])
def test_the_loss_of_a_unit_built_as_a_link_is_what_it_gives_the_site(named):
    """The electric output is the third port; the first gives heat, which no unit has to make up."""
    n = _fleet()
    n.add("Bus", "h2", carrier="H2")
    n.add("Bus", "heat", carrier="heat")
    n.add("Generator", "h2 supply", bus="h2", p_nom=200.0, marginal_cost=1.0)
    n.add("Generator", "cooler", bus="heat", p_nom=99.0, p_min_pu=-1.0, p_max_pu=0.0)
    ports = {"bus0": "h2", "bus1": "heat", "bus2": "site"}
    sizes = {"efficiency": 0.3, "efficiency2": 0.5, "p_nom": 100.0}
    n.add("Link", "fuel cell", **ports, **sizes, committable=True)
    _solve(n, {**ON, "scuc_contingencies": named})
    gives = -n.links_t.p2["fuel cell"]
    assert gives.max() > 1.0
    spare = (n.generators_t.status[["g1", "g2", "g3"]] * n.generators.p_nom).sum(axis=1)
    spare = spare[gives.index] - n.generators_t.p[["g1", "g2", "g3"]].sum(axis=1)
    assert (spare >= gives - 1e-6).all()


def test_the_loss_of_a_two_way_battery_link_is_its_discharge():
    n = _fleet(load=50.0)
    n.add("Bus", "cell", carrier="battery")
    n.add("Store", "cells", bus="cell", e_nom=400.0, e_initial=400.0)
    n.add("Link", "two-way", bus0="site", bus1="cell", p_nom=40.0, p_min_pu=-1.0)
    _solve(n, {**ON, "scuc_contingencies": ["two-way"]})
    gives = -n.links_t.p0["two-way"]
    assert gives.max() > 1.0
    units = ["g1", "g2", "g3"]
    on = (n.generators_t.status[units] * n.generators.p_nom[units]).sum(axis=1)
    assert (on - n.generators_t.p[units].sum(axis=1) >= gives - 1e-6).all()


def test_a_plan_from_before_is_out_of_date_where_a_link_counts_differently():
    def reached(n, *named):
        cfg = SolverConfig(**{**ON, "scuc_contingencies": list(named)})
        return "unit_loss_cover" in solve_rules.touching(n, cfg)

    n = _with_an_import()
    assert not reached(n) and not reached(n, "poc")
    n.add("Generator", "boiler", bus="site", p_nom=70.0, committable=True)
    assert reached(n) and not reached(n, "g1")
    n = _with_supplies()
    assert reached(n) and reached(n, "fuel cell") and reached(n, "two-way")
    assert not reached(n, "discharge")


def test_the_picker_reads_the_links_of_the_project(client, install_network):
    install_network(_with_supplies())
    answer = client.get("/api/results/scuc/links")
    assert answer.status_code == 200
    assert {"kind": "Unit", "name": "fuel cell"} in answer.json()["links"]
    assert answer.json()["storage"] == ["pumped"]


def test_an_efficiency_that_varies_by_the_hour_counts_as_supply():
    n = _fleet()
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "turbine", bus0="h2", bus1="site", p_nom=9.0, efficiency=0.0)
    assert scuc.supply_links(n) == []
    n.links_t.efficiency["turbine"] = [0.0, 0.0, 0.4, 0.0]
    assert scuc.supply_links(n) == ["turbine"]
    n.links.loc["turbine", ["bus0", "bus1"]] = ["site", "h2"]  # it takes power
    assert scuc.supply_links(n) == []
    n.links_t.p_min_pu["turbine"] = [0.0, -1.0, 0.0, 0.0]  # and gives it for an hour
    assert scuc.supply_links(n) == ["turbine"]


def _named_by_voltage() -> pypsa.Network:
    """The site and the grid on buses whose carrier the app does not know."""
    n = _with_an_import()
    n.buses["carrier"] = "33 kV"
    n.links.loc["poc", "p_nom"] = 50.0
    n.generators.loc["far", ["p_nom", "marginal_cost"]] = [50.0, 1.0]
    n.add("Generator", "pv", bus="site", carrier="solar", p_nom=20.0)
    return n


def test_a_carrier_the_app_does_not_know_hides_no_loss():
    n = _named_by_voltage()
    assert [x for _, x in scuc.auto_contingencies(n)] == ["g1", "g2", "g3", "poc"]
    assert scuc.not_covered(n) == [("Generator", "pv"), ("StorageUnit", "bess")]
    n.buses.loc["site", "carrier"] = "heat"  # known not to be electric
    assert [x for _, x in scuc.auto_contingencies(n)] == ["poc"]
    n = _fleet()
    n.add("Bus", "tank", carrier="fluid 7")
    n.add("Link", "turbine", bus0="tank", bus1="site", p_nom=9.0, committable=True)
    n.add("Link", "maker", bus0="site", bus1="tank", p_nom=9.0, committable=True)
    assert [x for _, x in scuc.auto_contingencies(n)][-1] == "turbine"


@pytest.mark.parametrize("carrier", ["33 kV", "heat"])
def test_the_loss_of_an_import_is_what_it_gives_whatever_its_bus_is_called(carrier):
    n = _named_by_voltage()
    n.buses.loc["site", "carrier"] = carrier
    n.optimize.create_model()
    sns = n.snapshots
    scuc.add_rows(n, sns, [("Link", "poc")], 10.0, None)
    n.model.remove_constraints(f"{scuc.ROW}-0")  # nothing here can respond
    loss = n.model.variables[f"{scuc._AUX_L}-poc"]
    n.model.add_constraints(n.model["Link-p"].sel(name="poc") == 50.0, name="full")
    n.model.objective = n.model.objective.expression + loss.sum()
    n.model.solve(solver_name="highs", output_flag=False)
    assert loss.solution.min() == pytest.approx(50.0)


def test_a_site_whose_units_the_app_cannot_count_is_refused_in_words():
    """No unit counts there, so nothing can answer a loss or hold a reserve."""
    from services.solver.runtime import ValidationRefused
    from services.validation_service import validate_for_run

    n = _named_by_voltage()
    reserve = SolverConfig(reserve_share_load=0.2)
    with pytest.raises(ValidationRefused) as refused:
        scuc._wrap_with_scuc(n, None, SolverConfig(**ON), queue.SimpleQueue())
    (issue,) = refused.value.issues
    assert "“site” (carrier “33 kV”)" in issue.message
    assert "If it carries electricity, set its carrier to AC." in issue.message
    codes = {
        i.code
        for cfg in (SolverConfig(**ON), reserve)
        for i in validate_for_run(n, cfg)
        if i.severity == "error"
    }
    assert codes == {"scuc_nothing_covers_a_loss", "reserve_nothing_holds_it"}
    n.buses["carrier"] = "AC"
    assert scuc.issues(n, SolverConfig(**ON)) == []
    assert operating_reserve.issues(n, reserve) == []
    n.remove("Load", n.loads.index)
    n.buses["carrier"] = "33 kV"
    assert scuc.issues(n, SolverConfig(**ON)) == []
    assert operating_reserve.issues(n, reserve) == []


def test_a_site_with_nothing_that_can_hold_a_reserve_is_refused_in_words():
    n = _fleet(units=0)
    n.add("Generator", "pv", bus="site", carrier="solar", p_nom=500.0)
    ((*_, message),) = operating_reserve.issues(n, SolverConfig(reserve_share_load=0.2))
    assert "no unit that can be controlled and no battery" in message
    assert operating_reserve.issues(n, SolverConfig(reserve_share_wind=0.2)) == []
    assert operating_reserve.issues(n, SolverConfig(reserve_share_pv=0.2))
    assert operating_reserve.issues(n, SolverConfig()) == []


def _why(n) -> str:
    """What the reserve and the cover both say about it, without the name of the setting."""
    ((_, code, _, first),) = operating_reserve.issues(
        n, SolverConfig(reserve_share_load=0.2)
    )
    (second,) = [i[3] for i in scuc.issues(n, SolverConfig(**ON))]
    assert code == "reserve_nothing_holds_it"
    assert first.split(": ", 1)[1] == second.split(": ", 1)[1]
    return first.split(": ", 1)[1]


def test_a_unit_built_as_a_link_on_a_fuel_bus_is_not_told_to_call_the_fuel_electric():
    n = _fleet(units=0)
    n.add("Bus", "pipe", carrier="NG")
    n.add("Generator", "supply", bus="pipe", carrier="gas", p_nom=900.0)
    n.add("Link", "turbine", bus0="pipe", bus1="site", p_nom=300.0, efficiency=0.4)
    said = _why(n)
    assert "bus “pipe” (carrier “NG”)" in said and "If not, set it to what" in said
    n.buses.loc["pipe", "carrier"] = "gas"
    assert _why(n).startswith("units built as links and batteries built as stores")


def test_a_battery_built_as_a_store_is_named_as_what_does_not_count():
    n = _fleet(units=0)
    n.add("Bus", "cells", carrier="battery")
    n.add("Store", "pack", bus="cells", carrier="battery", e_nom=100.0)
    n.add("Link", "out", bus0="cells", bus1="site", p_nom=50.0)
    n.add("Link", "in", bus0="site", bus1="cells", p_nom=50.0)
    assert _why(n).startswith("units built as links and batteries built as stores")


def test_a_battery_on_the_load_side_is_said_to_hold_no_reserve():
    n = _fleet(units=0)
    n.add("StorageUnit", "pack", bus="site", carrier="battery", p_nom=50.0)
    n.storage_units["eh_bess_role"] = "load_side"
    said = _why(n)
    assert said.startswith("a battery on the load side") and "another role" in said
    n.add("Bus", "cells", carrier="battery")
    n.add("Store", "store", bus="cells", carrier="battery", e_nom=100.0)
    n.add("Link", "out", bus0="cells", bus1="site", p_nom=50.0)
    assert ", and a battery on the load side" in _why(n)
    n.storage_units["active"] = False
    assert "load side" not in _why(n)
    n.storage_units["active"], n.storage_units["eh_bess_role"] = True, "generation_side"
    assert scuc.issues(n, SolverConfig(**ON)) == []


def test_a_battery_role_the_app_does_not_know_is_left_to_the_run():
    n = _fleet(units=0)
    n.add("StorageUnit", "pack", bus="site", carrier="battery", p_nom=50.0)
    n.storage_units["eh_bess_role"] = "lood_side"
    cfg = SolverConfig(reserve_share_load=0.2)
    assert operating_reserve.issues(n, cfg) == [] == scuc.issues(n, SolverConfig(**ON))


@pytest.mark.parametrize("cfg", [ON, {"reserve_share_load": 0.2}])
def test_a_power_flow_is_not_refused_for_a_reserve_it_does_not_hold(cfg):
    from services.validation_service import validate_for_run

    def codes(mode):
        found = validate_for_run(n, SolverConfig(mode=mode, **cfg))
        return {i.code for i in found} & {
            "scuc_nothing_covers_a_loss",
            "reserve_nothing_holds_it",
        }

    n = _fleet(units=0)
    n.add("Generator", "pv", bus="site", carrier="solar", p_nom=500.0)
    assert len(codes("lopf")) == 1
    assert codes("pf") == set()


def test_a_bus_of_unknown_carrier_is_named_only_where_its_carrier_would_help():
    n = _fleet(units=0)
    n.add("Bus", "hall", carrier="33 kV")
    n.add("Generator", "pv", bus="hall", carrier="solar", p_nom=50.0)
    assert "hall" not in _why(n)
    n.add("StorageUnit", "pack", bus="hall", carrier="battery", p_nom=50.0)
    assert "bus “hall” (carrier “33 kV”)" in _why(n)


def test_units_that_are_switched_off_hold_nothing():
    n = _fleet()
    cfg = SolverConfig(reserve_share_load=0.2)
    assert operating_reserve.issues(n, cfg) == [] == scuc.issues(n, SolverConfig(**ON))
    n.generators["active"] = False
    n.add("Generator", "pv", bus="site", carrier="solar", p_nom=500.0)
    assert "no battery is in service" in _why(n)
    n.generators.loc["g1", "active"] = True
    assert operating_reserve.issues(n, cfg) == []
    n.generators.loc["g1", "active"] = False
    n.loads["active"] = False
    assert operating_reserve.issues(n, cfg) == []


def test_several_buses_of_unknown_carrier_are_named():
    n = _fleet(units=0)
    for i in range(5):
        n.add("Bus", f"b{i}", carrier="33 kV")
        n.add("Generator", f"u{i}", bus=f"b{i}", carrier="gas", p_nom=9.0)
    said = _why(n)
    assert "“b2” (carrier “33 kV”), and 2 more carry" in said and "b3" not in said


@pytest.mark.parametrize("cfg", [ON, {"reserve_share_load": 0.2}])
def test_the_plants_of_a_grid_whose_import_is_off_do_nothing_for_the_site(cfg):
    n = _with_an_import()
    n.add("Load", "town", bus="grid", p_set=10.0)
    n.links.loc["poc", "active"] = False
    assert operating_reserve.behind_imports(n) == {"grid"}
    assert "far" not in operating_reserve.assets(n)["dispatchable"]
    assert operating_reserve.reserve_changed(n, SolverConfig(**cfg))


def _named_by_voltage_beside_ac(grid_load=0.0) -> pypsa.Network:
    """Issue 34: the site says "33 kV", the grid "AC"; a plant behind the import, gensets on the site."""
    n = _named_by_voltage()
    n.buses.loc["grid", "carrier"] = "AC"
    if grid_load:  # then the plant behind the import is no fuel supply of it
        n.add("Load", "town", bus="grid", p_set=grid_load)
        n.generators.loc["far", "p_nom"] = 200.0
    return n


@pytest.mark.parametrize("town", [0.0, 10.0])
def test_the_units_of_the_site_answer_the_loss_of_its_import_and_the_plant_behind_it_does_not(
    town,
):
    n = _named_by_voltage_beside_ac(town)
    assert {"g1", "g2", "g3"} <= set(scuc.assets(n)["dispatchable"])
    _solve(n, ON)
    units = ["g1", "g2", "g3"]
    on = (n.generators_t.status[units] * n.generators.p_nom[units]).sum(axis=1)
    spare = on - n.generators_t.p[units].sum(axis=1) + n.storage_units.p_nom["bess"]
    assert (spare >= -n.links_t.p1["poc"] - 1e-6).all()
    assert operating_reserve.reserve_changed(n, SolverConfig(**ON))


def test_what_is_behind_an_import_is_what_reaches_the_site_only_through_it():
    n = _with_an_import()
    assert operating_reserve.behind_imports(n) == {"grid"}
    n.add("Bus", "farm", carrier="AC")
    n.add("Line", "overhead", bus0="grid", bus1="farm", s_nom=9.0, x=0.1)
    n.add("Link", "second", bus0="grid", bus1="site", p_nom=5.0, eh_role="grid_import")
    n.add("Link", "sale", bus0="site", bus1="grid", p_nom=5.0)
    assert operating_reserve.behind_imports(n) == {"grid", "farm"}
    n.add("Link", "cable", bus0="farm", bus1="site", p_nom=5.0)  # a way round
    assert operating_reserve.behind_imports(n) == set()
    n.links_t.p_max_pu["cable"] = [1.0, 0.0, 1.0, 1.0]  # shut in one hour
    assert operating_reserve.behind_imports(n) == {"grid", "farm"}
    n.links_t.p_max_pu = n.links_t.p_max_pu.drop(columns="cable")
    n.links.loc["cable", "active"] = False
    assert operating_reserve.behind_imports(n) == {"grid", "farm"}
    n.links.loc["sale", "p_min_pu"] = -1.0  # runs both ways
    assert operating_reserve.behind_imports(n) == set()


def test_a_way_round_counts_only_where_it_is_there_in_every_period():
    n = _with_an_import()
    n.set_investment_periods([2030, 2035])
    n.add("Link", "cable", bus0="grid", bus1="site", p_nom=5.0, build_year=2035)
    n.links["lifetime"] = 40.0
    n.links.loc["poc", "build_year"] = 2030
    assert operating_reserve.behind_imports(n) == {"grid"}
    n.links.loc["cable", "build_year"] = 2030
    assert operating_reserve.behind_imports(n) == set()
    n.links.loc["cable", "build_year"] = 0  # none entered: from the first period on
    assert operating_reserve.behind_imports(n) == set()
    n.links.loc["cable", "lifetime"] = 5.0
    assert operating_reserve.behind_imports(n) == {"grid"}


def test_a_unit_without_a_build_year_can_give_its_power_from_the_first_period():
    n = _fleet()
    n.set_investment_periods([2030, 2035])
    n.generators["build_year"], n.generators["lifetime"] = 0, 5.0
    there = operating_reserve._avail(n, "Generator", n.snapshots, ["g1"])["g1"]
    assert there.groupby(level=0).max().tolist() == [1.0, 0.0]


def test_a_stored_plan_reads_out_of_date_only_where_its_reserve_was_held_elsewhere():
    cover, plain = SolverConfig(**ON), SolverConfig()
    reserve = SolverConfig(reserve_share_load=0.1)
    target = SolverConfig(min_renewable_fraction=0.5)
    n = _with_an_import()
    assert not operating_reserve.reserve_changed(n, cover)
    n.add("Load", "town", bus="grid", p_set=1.0)  # "far" and the town counted
    for cfg in (cover, reserve):
        assert operating_reserve.reserve_changed(n, cfg)
    assert not operating_reserve.reserve_changed(n, target)
    n = _named_by_voltage_beside_ac()
    assert operating_reserve.reserve_changed(
        n, reserve
    ) and not operating_reserve.reserve_changed(n, plain)
    assert operating_reserve.reserve_changed(n, target)


def test_what_stands_behind_an_import_is_not_the_sites():
    """Its plant could answer the loss of a genset only as far as the import has room, so it answers none; the loss of
    the plant is no more for the site than the loss of the import."""
    n = _with_an_import()
    n.add("Load", "town", bus="grid", p_set=10.0)
    n.add("Generator", "park", bus="grid", carrier="solar", p_nom=9.0)
    n.add("StorageUnit", "far_bess", bus="grid", carrier="battery", p_nom=9.0)
    n.generators.loc["far", ["committable", "p_nom"]] = [True, 900.0]
    sel = operating_reserve.assets(n)
    assert sel["dispatchable"] == ["g1", "g2", "g3"] and sel["pv"] == []
    assert sel["storage_units"] == ["bess"] and "town" not in sel["loads"]
    listed = [x for _, x in scuc.auto_contingencies(n)]
    assert listed == ["g1", "g2", "g3", "bess", "poc"] and scuc.not_covered(n) == []
    n.add("Link", "cable", bus0="grid", bus1="site", p_nom=5.0)  # a way round
    assert "far" in operating_reserve.assets(n)["dispatchable"]


def _plant(modules=3, *, sized=False, ramp=float("nan"), load=(52.0,) * 4):
    """Issue 33: a plant of 20 MW modules beside two dear units of 20 MW."""
    n = _fleet(units=2)
    n.remove("Load", n.loads.index)
    n.add("Load", "load", bus="site", p_set=list(load))
    n.generators.loc[["g1", "g2"], ["p_nom", "marginal_cost"]] = [20.0, 200.0]
    n.generators["ramp_limit_up"] = float("nan")
    n.add(
        "Generator",
        "plant",
        bus="site",
        carrier="gas",
        committable=True,
        marginal_cost=20.0,
        p_nom=0.0 if sized else 20.0 * modules,
        p_nom_mod=20.0,
        p_nom_extendable=sized,
        p_nom_max=20.0 * modules,
        capital_cost=1.0 if sized else 0.0,
        ramp_limit_up=ramp,
    )
    return n


def _uncovered(n) -> float:
    """By hand, the most that is missing after any one loss where the modules that run share evenly."""
    g, p, s = n.generators, n.generators_t.p, n.generators_t.status.round()
    units = [u for u in g.index if u != "plant"]
    ramp = g.ramp_limit_up["plant"]
    most = ramp * 20.0 / 6 if np.isfinite(ramp) else 20.0  # in 10 minutes
    missing = []
    for t in n.snapshots:
        spare = {u: s.at[t, u] * g.p_nom[u] - p.at[t, u] for u in units}
        runs = int(s.at[t, "plant"])
        one = p.at[t, "plant"] / runs if runs else 0.0
        adds = min(20.0 - one, most)
        if runs:
            missing.append(one - (runs - 1) * adds - sum(spare.values()))
        for u in units:
            others = sum(spare[v] for v in units if v != u)
            missing.append(p.at[t, u] - others - runs * adds)
    return max(missing)


@pytest.mark.parametrize("sized", [False, True])
@pytest.mark.parametrize("ramp", [float("nan"), 0.6])
@pytest.mark.parametrize("modules", [1, 2, 3, 4])
def test_the_loss_of_a_plant_is_one_module_and_its_others_respond(modules, ramp, sized):
    load = (min(52.0, 20.0 * modules),) * 4
    n = _plant(modules, sized=sized, ramp=ramp, load=load)
    _solve(n, ON)
    assert _uncovered(n) <= 1e-5
    kinds = {x["name"]: x.get("kind") for x in n.meta["scuc"]["contingencies"]}
    assert kinds["plant"] == ("One module of" if modules > 1 else None)


def test_the_other_modules_add_no_more_than_their_room():
    """Three modules would be cheaper, but have 8 MW of room together, not the 20 MW they could ramp in time."""
    n = _plant(4, ramp=3.0)
    n.generators.loc["plant", "stand_by_cost"] = 100.0
    _solve(n, ON)
    assert _uncovered(n) <= 1e-5


def test_the_lost_module_does_not_help():
    """Four modules give 7.5 MW each, and 2.2 MW more in 10 minutes: three others are too few, four would do."""
    n = _plant(4, ramp=0.66, load=(30.0,) * 4)
    _solve(n, ON)
    assert _uncovered(n) <= 1e-5
    assert (n.generators_t.status[["g1", "g2"]].sum(axis=1) >= 1).all()


def test_a_plant_covers_itself_only_with_the_modules_that_run():
    """52 MW from three modules leave 8 MW: the loss of one needs a fourth, or a dear unit."""
    four = _plant(4)
    _solve(four, ON)
    assert (four.generators_t.status["plant"] == 4).all()
    assert four.generators_t.p["plant"].to_numpy() == pytest.approx(52.0)
    three = _plant(3)
    _solve(three, ON)
    assert (three.generators_t.status[["g1", "g2"]].sum(axis=1) >= 1).all()


def test_a_plant_that_is_off_asks_for_nothing():
    n = _plant(3, load=(14.0,) * 4)
    n.generators.loc["plant", ["marginal_cost", "stand_by_cost"]] = [900.0, 1e3]
    _solve(n, ON)
    assert (n.generators_t.status["plant"] == 0).all()
    assert _uncovered(n) <= 1e-5


def test_a_plant_of_modules_in_two_periods():
    n = _plant(3)
    n.set_investment_periods([2030, 2035])
    n.generators["lifetime"] = 40.0
    n.generators["build_year"] = 2030
    n.generators.loc["plant", "build_year"] = 2035
    n.add("Generator", "early", bus="site", p_nom=200.0, marginal_cost=999.0)
    _solve(n, ON, multi_investment_periods=True)
    s = n.generators_t.status["plant"]
    assert (s.loc[2030].fillna(0.0) == 0).all() and (s.loc[2035] > 0).any()


@pytest.mark.parametrize("ramp", [float("nan"), 0.6])
@pytest.mark.parametrize("sized", [False, True])
def test_the_operating_reserve_counts_the_modules_that_run(sized, ramp):
    from services.solver.operating_reserve import (
        _wrap_with_operating_reserve,
        operating_reserve_result,
    )

    n = _plant(4, sized=sized, ramp=ramp)
    cfg = SolverConfig(reserve_share_load=0.5)
    fn = _wrap_with_operating_reserve(n, None, cfg, queue.SimpleQueue())
    assert n.optimize(solver_name="highs", extra_functionality=fn)[0] == "ok"
    p, s = n.generators_t.p, n.generators_t.status
    size = pd.Series({"g1": 20.0, "g2": 20.0, "plant": 20.0})
    room = s[size.index] * size - p[size.index]
    if ramp == ramp:  # 2 of 20 MW in 10 minutes, of each module that runs
        room["plant"] = np.minimum(room["plant"], s["plant"] * 20.0 * ramp / 6)
    assert (room.sum(axis=1) >= 26.0 - 1e-5).all()
    held = operating_reserve_result(n, (0.5, 0.0, 0.0), cfg)["per_snapshot"]
    assert [x["held_mw"] for x in held] == pytest.approx(room.sum(axis=1).tolist())


def test_the_loss_of_a_plant_of_fuel_cells_is_one_of_them():
    n = _fleet()
    n.add("Bus", "h2", carrier="H2")
    n.add("Generator", "tank", bus="h2", p_nom=500.0, marginal_cost=1.0)
    cells = {"p_nom": 60.0, "p_nom_mod": 20.0, "efficiency": 0.5, "committable": True}
    n.add("Link", "cells", bus0="h2", bus1="site", **cells)
    _solve(n, ON)
    units = ["g1", "g2", "g3"]
    on = (n.generators_t.status[units] * n.generators.p_nom[units]).sum(axis=1)
    spare = on - n.generators_t.p[units].sum(axis=1)
    lost = np.minimum(10.0, -n.links_t.p1["cells"])
    assert (lost > 0).any() and (spare >= lost - 1e-6).all()


@pytest.mark.parametrize("hourly", [False, True])
def test_the_loss_of_reversible_fuel_cells_is_what_one_gives_run_backwards(hourly):
    """GK A: the site stands at bus0, so a module gives the most at the least of its output."""
    n = _fleet(load=30.0)
    n.add("Bus", "h2", carrier="H2")
    n.add("Generator", "tank", bus="h2", p_nom=500.0, marginal_cost=1.0)
    cells = {"p_nom": 30.0, "p_nom_mod": 10.0, "committable": True, "p_min_pu": -1.0}
    n.add("Link", "cells", bus0="site", bus1="h2", **cells)
    if hourly:
        n.links_t.p_min_pu["cells"] = [-1.0, -0.5, -1.0, -0.5]
    _solve(n, {**ON, "scuc_contingencies": ["cells"]})
    gives = -n.links_t.p0["cells"]
    one = pd.Series([10.0, 5.0, 10.0, 5.0] if hourly else 10.0, index=n.snapshots)
    units = ["g1", "g2", "g3"]
    on = (n.generators_t.status[units] * n.generators.p_nom[units]).sum(axis=1)
    spare = on - n.generators_t.p[units].sum(axis=1)
    assert gives.min() > 1.0 and (spare >= np.minimum(one, gives) - 1e-6).all()


def test_plans_with_a_plant_of_modules_read_out_of_date():
    cover, reserve = SolverConfig(**ON), SolverConfig(reserve_share_load=0.1)
    for cfg in (cover, reserve):
        assert scuc.module_response(_plant(3), cfg)
        assert scuc.module_response(_plant(3, sized=True), cfg)
        assert not scuc.module_response(_plant(1), cfg)
        assert not scuc.module_response(_fleet(), cfg)
    assert not scuc.module_response(_plant(3), SolverConfig())
    n = _plant(3)
    solve_rules.record(n, cover)
    assert solve_rules.outdated(n, cover) == ()
    n.meta[solve_rules.META_KEY]["module_response"] = (
        1  # before the exact cover (issue 37)
    )
    assert solve_rules.outdated(n, cover) == ("module_response",)
