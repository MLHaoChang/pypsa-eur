"""Generator-contingency SCUC (DC study chain 22): `services/solver/scuc.py`."""

from __future__ import annotations

import queue

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.solver import scuc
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


def test_the_automatic_list_names_every_tied_largest_unit():
    n = _fleet()
    n.add("Generator", "small", bus="site", carrier="gas", committable=True, p_nom=10.0)
    assert scuc.auto_contingencies(n) == [
        ("Generator", "g1"),
        ("Generator", "g2"),
        ("Generator", "g3"),
    ]


def test_an_extendable_unit_is_sized_by_its_finite_p_nom_max():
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
    )  # p_nom_max = inf: sized by p_nom
    assert scuc.auto_contingencies(n) == [("Generator", "big")]


def test_the_largest_battery_and_the_grid_import_are_listed():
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
        ("StorageUnit", "bess-b"),
        ("Link", "poc"),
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
    assert secure.objective == pytest.approx(plain.objective)


# ── the response-time ramp cap ──────────────────────────────────────────────


def _coef(n, con, name):
    c = n.model.constraints[con]
    coeffs = c.coeffs.sel(name=name).isel(snapshot=0).values
    return sorted(
        float(abs(x)) for x in np.ravel(coeffs) if np.isfinite(x) and abs(x) != 1.0
    )


def test_the_ramp_cap_reads_the_snapshot_length():
    # 30-minute snapshots, ramp 1 p.u. per snapshot, 10-minute response: 60 × 1 × 10/30 = 20 MW (10 if hourly).
    n = _fleet(freq="30min", ramp=1.0)
    assert scuc.snapshot_minutes(n, n.snapshots) == 30.0
    _solve(n, ON)
    assert _coef(n, f"{scuc._AUX_G}-ramp-status", "g1") == [pytest.approx(20.0)]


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

    return fleet()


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
