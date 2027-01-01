"""
The data-centre curtailable load (DC-07 S2; issue 07, GK A Q1-Q3, conditions C15-C21).

Fixture economics: the grid costs 50 EUR/MWh and curtailing 5, so the LP curtails as much as
the cap (C16) and the duration's energy proxy (Q3) let it. The project's spec is injected by
patching ``project_terms`` (the read through ``dc_backup.project_spec`` is DC-06's).
"""

from __future__ import annotations

import copy
import queue
import sys
import threading
import pathlib

import numpy as np
import pandas as pd
import pypsa
import pytest

from models.flex_archetypes import DataCentreLoadSpec
from services.adequacy import slack
from services.pypsa_service import PyPSAService
from services.solver import dc_curtailment as C
from services.solver import partial_dispatch
from services.solver_service import SolverConfig, reserve_margin_facts, run_simulation

BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "project_templates"))
import eh_templates as T  # noqa: E402

IT = np.array([75.0, 75, 75, 75, 75, 75, 75, 75, 75, 75, 75, 75])
COOL = np.array([25.0, 25, 10, 25, 30, 25, 25, 20, 25, 25, 25, 25])
GRID_MC = 50.0
PRICE = 5.0
SHARE = 0.2


def _network(hours: float = 1.0, cooling_bus: str = "dc_mv") -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=len(IT), freq=f"{int(hours)}h"))
    n.snapshot_weightings.loc[:, :] = hours
    n.add("Carrier", "AC")
    n.add("Bus", "dc_mv", carrier="AC")
    n.add("Bus", "it_bus", carrier="AC")
    n.add(
        "Generator",
        "grid",
        bus="dc_mv",
        carrier="AC",
        p_nom=1000.0,
        marginal_cost=GRID_MC,
    )
    n.add("Link", "ups", bus0="dc_mv", bus1="it_bus", p_nom=1000.0, efficiency=1.0)
    n.add("Load", "it_load", bus="it_bus", p_set=pd.Series(IT, index=n.snapshots))
    n.add("Load", "cooling", bus=cooling_bus, p_set=pd.Series(COOL, index=n.snapshots))
    return n


def _terms(d=None, price=PRICE, share=SHARE) -> C.Terms:
    return C.Terms(price, share, d)


def _solve(n, monkeypatch, terms, **cfg_kw):
    monkeypatch.setattr(C, "project_terms", lambda: terms)
    return _solve_with(n, monkeypatch, **cfg_kw)


def _solve_with(n, monkeypatch, **cfg_kw):
    PyPSAService.set_network(n)
    sink: dict = {}
    log_q: queue.SimpleQueue = queue.SimpleQueue()
    status, condition = run_simulation(
        SolverConfig(voll=cfg_kw.pop("voll", 3000.0), **cfg_kw),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        log_q,
        state_update=lambda **kw: sink.update(kw),
    )
    lines = []
    while True:
        try:
            lines.append(str(log_q.get_nowait()))
        except queue.Empty:
            break
    return status, condition, sink, lines


def _curtailed(sink) -> pd.Series:
    return sink["last_lost_load"][C.META_KEY]["p_t"]


# ── C15: off is byte-equal; the price's own checks ───────────────────────────


def _spec(**kw) -> DataCentreLoadSpec:
    base = {
        "phases": [{"cod": "2030-01-01", "it_mw": 80}],
        "pue_at_design": 1.3,
        "redundancy": "N+1",
        "critical_share": 0.75,
        "curtailable_share": SHARE,
    }
    return DataCentreLoadSpec.model_validate({**base, **kw})


def test_the_price_defaults_to_none_and_is_finite_and_not_negative():
    assert _spec().curtailment_price_eur_per_mwh is None
    assert _spec(curtailment_price_eur_per_mwh=0).curtailment_price_eur_per_mwh == 0.0
    for bad in (-1.0, float("inf"), float("nan")):
        with pytest.raises(ValueError):
            _spec(curtailment_price_eur_per_mwh=bad)


def test_no_price_or_a_zero_share_is_off():
    assert C.terms_of(_spec()) is None
    assert (
        C.terms_of(_spec(curtailable_share=0.0, curtailment_price_eur_per_mwh=5.0))
        is None
    )
    assert C.terms_of(_spec(curtailment_price_eur_per_mwh=0.0)) == C.Terms(
        0.0, SHARE, None
    )


def test_critical_plus_curtailable_above_one_is_refused():
    """C8 pin: ``_shares`` refuses it."""
    with pytest.raises(ValueError, match="critical_share \\+ curtailable_share"):
        _spec(critical_share=0.9, curtailable_share=0.2)


def _off_spec(off):
    return (
        _spec(curtailable_share=0.0, curtailment_price_eur_per_mwh=5.0)
        if off == "share0"
        else _spec()
    )


@pytest.mark.parametrize("off", ["no_price", "share0"])
def test_off_leaves_the_network_and_its_netcdf_byte_equal(monkeypatch, tmp_path, off):
    """The bind is a no-op: nothing added, network.nc byte-equal, the LP chain unchanged."""
    assert C.terms_of(_off_spec(off)) is None
    monkeypatch.setattr(C, "project_terms", lambda: C.terms_of(_off_spec(off)))
    n = _network()
    n.export_to_netcdf(tmp_path / "before.nc")
    undo: list = []
    C.apply(n, lambda _m: None, undo, {})
    marker = object()
    assert C._wrap_with_dc_curtailment(n, marker) is marker
    assert undo == []
    n.export_to_netcdf(tmp_path / "after.nc")
    assert (tmp_path / "before.nc").read_bytes() == (tmp_path / "after.nc").read_bytes()


@pytest.mark.parametrize("off", ["no_price", "share0"])
def test_off_solves_byte_equal_to_a_build_without_the_feature(
    monkeypatch, tmp_path, off
):
    """Solved through ``run_simulation`` with the spec off, and with the feature's three calls
    removed: the same LP chain, the same netCDF data and the same input fingerprint (only the
    sizing record's clock and revision differ between two solves)."""
    import json

    import xarray as xr

    monkeypatch.setattr(C, "project_terms", lambda: C.terms_of(_off_spec(off)))
    assert C._wrap_with_dc_curtailment(_network(), None) is None
    a, b = _network(), _network()
    status, _, _, _ = _solve_with(a, monkeypatch)
    assert status in ("ok", "optimal")
    monkeypatch.setattr(C, "apply", lambda *a, **k: None)
    monkeypatch.setattr(C, "_wrap_with_dc_curtailment", lambda n, fn, **k: fn)
    monkeypatch.setattr(C, "commit", lambda *a, **k: None)
    _solve_with(b, monkeypatch)
    a.export_to_netcdf(tmp_path / "a.nc")
    b.export_to_netcdf(tmp_path / "b.nc")
    da, db = xr.open_dataset(tmp_path / "a.nc"), xr.open_dataset(tmp_path / "b.nc")
    assert da.equals(db)
    ma, mb = json.loads(da.attrs["meta"]), json.loads(db.attrs["meta"])
    for m in (ma, mb):
        # The solve's own clock (workflow_tools._record_solve_inputs) differs between two solves.
        m.pop("assistant_solve_at", None)
        m.get("sizing_record", {}).pop("solved_at", None)
        m.get("sizing_record", {}).pop("revision", None)
    assert ma == mb and C.META_KEY not in ma
    assert (
        ma["assistant_solve_input_fingerprint"]
        == mb["assistant_solve_input_fingerprint"]
    )


# ── C16: the cap ─────────────────────────────────────────────────────────────


def test_the_cap_is_the_share_of_the_facility_and_never_above_cooling(monkeypatch):
    status, _, sink, _ = _solve(_network(), monkeypatch, _terms())
    assert status in ("ok", "optimal")
    p = _curtailed(sink).to_numpy()
    cap = np.minimum(SHARE * (IT + COOL), COOL)
    assert np.all(p <= cap + 1e-6)
    assert p == pytest.approx(cap, abs=1e-6)  # cheap: it runs at the cap
    assert p[2] == pytest.approx(10.0)  # the cooling load binds, not share · F
    assert C.GENERATOR not in _network().generators.index


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_datacenter_staged"])
def test_on_the_built_template_the_cap_stays_under_cooling_with_slope_and_ai_workload(
    tid,
):
    spec = T.dc_load_spec(
        tid,
        {
            "curtailable_share": 0.2,  # at most 1 − 1.03 / 1.3 (E6-04)
            "curtailment_price_eur_per_mwh": 5.0,
            "pue_temperature_slope_per_k": 0.05,
        },
    )
    assert spec.ai_workload is not None and spec.pue_temperature_slope_per_k > 0
    n = T.BUILDERS[tid](load_spec=spec)
    undo: list = []
    C.apply(n, lambda _m: None, undo, {}, terms=C.terms_of(spec))
    try:
        g = n.generators.loc[C.GENERATOR]
        assert g.bus == "dc_mv" and g.carrier == slack.DC_CURTAILMENT_CARRIER
        p_max = (
            n.get_switchable_as_dense("Generator", "p_max_pu")[C.GENERATOR] * g.p_nom
        )
        cooling = n.get_switchable_as_dense("Load", "p_set")["cooling"]
        assert (p_max <= cooling + 1e-9).all()
        assert (p_max > 0).any()
    finally:
        for _kind, fn in undo:
            fn()
    assert C.GENERATOR not in n.generators.index
    assert slack.DC_CURTAILMENT_CARRIER not in n.carriers.index


# ── C18: apart from unserved energy; the refusal ─────────────────────────────


def test_the_tier_is_a_slack_but_never_involuntary():
    gens = pd.DataFrame(
        {"carrier": [slack.DC_CURTAILMENT_CARRIER, "AC"]}, index=[C.GENERATOR, "grid"]
    )
    assert slack.slack_generator_mask(gens).tolist() == [True, False]
    assert slack.involuntary_slack_mask(gens).tolist() == [False, False]
    assert slack.DC_CURTAILMENT_CARRIER not in slack.INVOLUNTARY_SLACK_CARRIERS


def test_curtailed_energy_is_reported_apart_from_unserved_energy(monkeypatch):
    n = _network()
    n.generators.at["grid", "p_nom"] = (
        90.0  # 10 MW short at the hours the cap is below it
    )
    status, _, sink, _ = _solve(n, monkeypatch, _terms(), voll=1000.0)
    assert status in ("ok", "optimal")
    cap = sink["last_lost_load"]
    assert not any(
        str(c).startswith(slack.DC_CURTAILMENT_PREFIX)
        for c in cap["lost_load_t"].columns
    )
    lost = float(cap["lost_load_total_mwh"])
    curt = cap[C.META_KEY]["total_mwh"]
    assert curt == pytest.approx(
        float(np.minimum(SHARE * (IT + COOL), COOL).sum()), rel=1e-6
    )
    short = np.clip(
        IT + COOL - 90.0 - np.minimum(SHARE * (IT + COOL), COOL), 0, None
    ).sum()
    assert lost == pytest.approx(short, abs=1e-6)
    rec = n.meta[C.META_KEY]
    assert rec["curtailed_mwh"] == pytest.approx(curt)
    assert rec["counts_as_unserved_energy"] is False


def test_the_ens_cap_never_throttles_curtailment(monkeypatch):
    n = _network()
    n.generators.at["grid", "p_nom"] = (
        80.0  # 4 MWh short once curtailment is at its cap
    )
    # VoLL 20 < the grid's 50: shedding is cheap, so only the ENS cap (40 ‱ ≈ 4.7 MWh) holds
    # it; were curtailment counted there, the cap could not be met at full curtailment.
    status, _, sink, _ = _solve(
        n, monkeypatch, _terms(), voll=20.0, ens_cap_permyriad=40.0
    )
    assert status in ("ok", "optimal")
    assert _curtailed(sink).to_numpy() == pytest.approx(
        np.minimum(SHARE * (IT + COOL), COOL), abs=1e-6
    )


def test_the_reserve_margin_never_counts_it(monkeypatch):
    n = _network()
    n.remove("Generator", "grid")
    n.add("Carrier", "gas")
    n.add(
        "Generator",
        "grid",
        bus="dc_mv",
        carrier="gas",
        p_nom=300.0,
        marginal_cost=GRID_MC,
        outage_rate_value=0.05,
        outage_rate_basis="EFORd",
        mttr_hours=24.0,
    )
    undo: list = []
    C.apply(n, lambda _m: None, undo, {}, terms=_terms())
    try:
        facts = reserve_margin_facts(n, SolverConfig(reserve_margin=0.2))
        names = {r["name"] for r in facts["stash"]["assets"]}
        assert "grid" in names and C.GENERATOR not in names
    finally:
        for _kind, fn in undo:
            fn()


def test_it_never_takes_a_curtailment_cost_term():
    n = _network()
    undo: list = []
    C.apply(n, lambda _m: None, undo, {}, terms=_terms())
    try:
        cc = n.generators.get("curtailment_cost")
        assert cc is None or not float(cc.fillna(0.0).get(C.GENERATOR, 0.0)) > 0
    finally:
        for _kind, fn in undo:
            fn()


@pytest.mark.parametrize("where", ["missing", "it_bus", "no_it_load"])
def test_a_project_without_a_cooling_load_on_dc_mv_is_refused(monkeypatch, where):
    """No cooling load on dc_mv, or no it_load to read F from: refused, never placed elsewhere."""
    n = _network(cooling_bus="dc_mv" if where == "no_it_load" else "it_bus")
    if where == "missing":
        n.remove("Load", "cooling")
    if where == "no_it_load":
        n.remove("Load", "it_load")
    status, condition, _, lines = _solve(n, monkeypatch, _terms())
    assert status == "error"
    assert condition.startswith(f"curtailment_refused: {C.NO_COOLING_LOAD}")
    assert C.GENERATOR not in n.generators.index


# ── Q3, C19, C21: the duration's energy proxy ────────────────────────────────


def test_runs_are_measured_in_weighted_hours():
    hourly = pd.Series(1.0, index=range(6))
    assert C.runs(hourly, 2.0, hourly.index) == [(0, 2), (1, 3), (2, 4), (3, 5)]
    two = pd.Series(2.0, index=range(6))
    assert C.runs(two, 4.0, two.index) == [(0, 2), (1, 3), (2, 4), (3, 5)]
    assert C.runs(two, 2.0, two.index) == [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5)]
    assert C.runs(two, 11.0, two.index) == [(0, 5)]  # a bounded tail, but no full run:
    assert not C.fits(two, 11.0, two.index)  # the horizon is refused (C21)


def test_runs_never_cross_a_period():
    sns = pd.MultiIndex.from_product([[2030, 2035], range(3)])
    w = pd.Series(1.0, index=sns)
    assert C.runs(w, 1.0, sns) == [(0, 1), (1, 2), (3, 4), (4, 5)]


@pytest.mark.parametrize("hours,d", [(1.0, 2.0), (2.0, 4.0)])
def test_every_run_holds_its_energy_bound_and_one_binds(monkeypatch, hours, d):
    n = _network(hours=hours)
    status, _, sink, lines = _solve(n, monkeypatch, _terms(d=d))
    assert status in ("ok", "optimal")
    p = _curtailed(sink).to_numpy()
    w = np.full(len(p), hours)
    f = IT + COOL
    found = C.runs(pd.Series(w), d, pd.RangeIndex(len(p)))
    assert found
    slack_ = [
        d * SHARE * f[i : j + 1].max() - (w[i : j + 1] * p[i : j + 1]).sum()
        for i, j in found
    ]
    assert min(slack_) >= -1e-6
    assert min(slack_) == pytest.approx(0.0, abs=1e-6)
    assert p.sum() < np.minimum(SHARE * f, COOL).sum() - 1e-3  # the duration cut it
    assert any(
        f"{len(found)} energy-proxy rows" in ln and "nonzeros" in ln for ln in lines
    )
    assert n.meta[C.META_KEY]["claim_limit"] == C.CLAIM_LIMIT
    assert "consecutive hours are not enforced" in C.CLAIM_LIMIT


def test_a_duration_the_horizon_cannot_hold_is_refused(monkeypatch):
    n = _network()
    status, condition, _, _ = _solve(n, monkeypatch, _terms(d=12.0))
    assert status == "error"
    assert condition.startswith(f"curtailment_refused: {C.DURATION_EXCEEDS_HORIZON}")
    assert C.GENERATOR not in n.generators.index


def test_the_claim_limit_is_in_the_docs():
    doc = " ".join((BACKEND.parent / "CONTEXT.md").read_text().split())
    assert C.CLAIM_LIMIT in doc


def test_an_import_energy_cap_is_not_loosened(monkeypatch):
    """C17: curtailing serves load on dc_mv; it never adds room under a metered import cap."""
    n = _network()
    n.remove("Generator", "grid")
    n.add("Bus", "grid", carrier="AC")
    n.add(
        "Generator",
        "grid",
        bus="grid",
        carrier="AC",
        p_nom=1000.0,
        marginal_cost=GRID_MC,
    )
    n.add("Link", "poc", bus0="grid", bus1="dc_mv", p_nom=1000.0, efficiency=1.0)
    hours = float(n.snapshot_weightings["generators"].sum())
    cap_mwh_year = 900.0 * 8760.0 / hours  # 900 MWh over these 12 hours
    status, _, sink, _ = _solve(
        n,
        monkeypatch,
        _terms(),
        voll=1000.0,
        import_energy_cap_mwh_per_year=cap_mwh_year,
        import_energy_links=["poc"],
    )
    assert status in ("ok", "optimal")
    imported = float(n.links_t.p0["poc"].sum())
    assert imported <= 900.0 + 1e-6
    assert imported == pytest.approx(900.0, abs=1e-6)  # it binds
    curt = _curtailed(sink).to_numpy()
    assert curt == pytest.approx(np.minimum(SHARE * (IT + COOL), COOL), abs=1e-6)


# ── the spec read and the no-op edges ────────────────────────────────────────


def test_project_terms_reads_the_saved_spec(monkeypatch, tmp_path):
    """Read as DC-06 reads it: none without a project, none for a project with no DC spec, the
    spec's terms for a DC project."""
    import json
    import types

    from services.adequacy import dc_backup

    monkeypatch.setattr(
        PyPSAService, "solve_target_context", classmethod(lambda cls: None)
    )
    assert C.project_terms() is None
    ctx = types.SimpleNamespace(storage_dir=None)
    monkeypatch.setattr(
        PyPSAService, "solve_target_context", classmethod(lambda cls: ctx)
    )
    assert C.project_terms() is None
    ctx.storage_dir = str(tmp_path)
    assert C.project_terms() is None  # no template metadata
    spec = _spec(curtailment_price_eur_per_mwh=7.0, curtail_max_duration_h=3.0)
    (tmp_path / dc_backup.META_FILE).write_text(
        json.dumps(
            {"id": "eh_datacenter", "dc_load": {"spec": spec.model_dump(mode="json")}}
        )
    )
    assert C.project_terms() == C.Terms(7.0, SHARE, 3.0)


def test_terms_of_refuses_a_bad_price_by_itself():
    import types

    for bad in (-1.0, float("inf"), float("nan")):
        with pytest.raises(ValueError):
            C.terms_of(
                types.SimpleNamespace(
                    curtailment_price_eur_per_mwh=bad, curtailable_share=0.2
                )
            )


def test_a_cooling_load_of_zero_throughout_adds_nothing():
    n = _network()
    n.loads_t.p_set["cooling"] = 0.0
    undo: list = []
    C.apply(n, lambda _m: None, undo, {}, terms=_terms())
    assert undo == [] and C.GENERATOR not in n.generators.index


def test_an_uneven_tail_longer_than_d_is_bounded_too():
    w = pd.Series([1.0, 1, 1, 1, 3])
    assert C.runs(w, 2.0, w.index) == [(0, 2), (1, 3), (2, 4), (3, 4), (4, 4)]
    assert C.fits(w, 2.0, w.index)
    assert not C.fits(pd.Series([3.0, 1.0]), 2.0, pd.RangeIndex(2))
    assert C.fits(pd.Series([1.0, 3.0]), 2.0, pd.RangeIndex(2))


def test_the_terms_enter_the_fingerprint_only_when_on(tmp_path):
    """C15: off (no spec, no price, or a share of 0) adds nothing to the input fingerprint; on, a
    price or duration edit in the saved spec moves it."""
    import json
    import types

    from services.adequacy import dc_backup
    from services.workflow_tools import _network_input_fingerprint

    n = _network()

    def fp(spec):
        meta = tmp_path / dc_backup.META_FILE
        if spec is None:
            meta.unlink(missing_ok=True)
        else:
            meta.write_text(
                json.dumps(
                    {
                        "id": "eh_datacenter",
                        "dc_load": {"spec": spec.model_dump(mode="json")},
                    }
                )
            )
        return _network_input_fingerprint(
            types.SimpleNamespace(
                network=n,
                solver_state={"solver_config": SolverConfig()},
                user_ts={},
                storage_dir=str(tmp_path),
            )
        )

    base = fp(None)
    assert fp(_spec()) == base
    assert fp(_spec(curtailable_share=0.0, curtailment_price_eur_per_mwh=5.0)) == base
    on = fp(_spec(curtailment_price_eur_per_mwh=5.0))
    assert on != base
    assert fp(_spec(curtailment_price_eur_per_mwh=6.0)) != on
    assert (
        fp(_spec(curtailment_price_eur_per_mwh=5.0, curtail_max_duration_h=4.0)) != on
    )


def test_check_refuses_before_the_solve_and_fits_holds_at_the_boundary():
    """C21 at bind time, not only in the LP rows; D plus one snapshot exactly equal to the
    horizon still fits."""
    with pytest.raises(C.DcCurtailmentRefused) as exc:
        C.check(_network(), _terms(d=12.0))
    assert exc.value.kind == C.DURATION_EXCEEDS_HORIZON
    C.check(_network(), _terms(d=11.0))
    w = pd.Series([1.0, 1.0, 1.0])
    assert C.fits(w, 2.0, w.index)
    assert not C.fits(w, 2.5, w.index)


def test_the_carrier_is_added_for_the_solve_only_and_a_users_is_kept():
    n = _network()
    undo: list = []
    C.apply(n, lambda _m: None, undo, {}, terms=_terms())
    assert slack.DC_CURTAILMENT_CARRIER in n.carriers.index  # there while the row is
    for _kind, fn in undo:
        fn()
    assert slack.DC_CURTAILMENT_CARRIER not in n.carriers.index
    m = _network()
    m.add("Carrier", slack.DC_CURTAILMENT_CARRIER)
    undo = []
    C.apply(m, lambda _m: None, undo, {}, terms=_terms())
    for _kind, fn in undo:
        fn()
    assert slack.DC_CURTAILMENT_CARRIER in m.carriers.index  # not ours to remove


def test_an_existing_row_is_left_alone():
    n = _network()
    n.add("Generator", C.GENERATOR, bus="dc_mv", p_nom=1.0)
    undo: list = []
    C.apply(n, lambda _m: None, undo, {}, terms=_terms())
    assert undo == [] and n.generators.at[C.GENERATOR, "p_nom"] == 1.0


def test_a_failed_add_unmarks_the_row_and_raises(monkeypatch):
    n = _network()
    marks: list = []
    monkeypatch.setattr(
        PyPSAService,
        "mark_transient",
        classmethod(lambda cls, c, nm: marks.append(("+", nm))),
    )
    monkeypatch.setattr(
        PyPSAService,
        "unmark_transient",
        classmethod(lambda cls, c, nm: marks.append(("-", nm))),
    )
    real_add = n.add

    def add(cls, name, *a, **k):
        if cls == "Generator":
            raise RuntimeError("boom")
        return real_add(cls, name, *a, **k)

    monkeypatch.setattr(n, "add", add)
    with pytest.raises(RuntimeError, match="boom"):
        C.apply(n, lambda _m: None, [], {}, terms=_terms())
    assert marks == [("+", C.GENERATOR), ("-", C.GENERATOR)]


def test_add_rows_guards():
    """The LP-time guards: nothing without a duration or a row; a window D does not fit is
    refused (C21, the operational run's windows); a model over other snapshots is an error."""
    n = _network()
    assert C.add_rows(n, n.snapshots, _terms(), print) == (0, 0)  # no model is read
    assert C.add_rows(n, n.snapshots, _terms(d=2.0), print) == (0, 0)
    undo: list = []
    C.apply(n, lambda _m: None, undo, {}, terms=_terms(d=2.0))
    try:
        assert C.add_rows(n, n.snapshots, _terms(), print) == (0, 0)
        with pytest.raises(C.DcCurtailmentRefused) as exc:
            C.add_rows(n, n.snapshots[:2], _terms(d=2.0), print)
        assert exc.value.kind == C.DURATION_EXCEEDS_HORIZON
        n.optimize.create_model()
        with pytest.raises(RuntimeError, match="does not span"):
            C.add_rows(n, n.snapshots[:6], _terms(d=2.0), print)
        rows, nz = C.add_rows(n, n.snapshots, _terms(d=2.0), print)
        assert rows == len(
            C.runs(pd.Series(1.0, index=range(12)), 2.0, pd.RangeIndex(12))
        )
        assert nz == 3 * rows
    finally:
        for _kind, fn in undo:
            fn()


def test_without_a_duration_the_lp_chain_is_returned_unchanged():
    marker = object()
    assert C._wrap_with_dc_curtailment(_network(), marker, terms=_terms()) is marker
    assert (
        C._wrap_with_dc_curtailment(_network(), marker, terms=_terms(d=2.0))
        is not marker
    )


# ── GK A review asks 1-4: the series, the post-solve surfaces, stale and lost records ─────

SERVED = (
    IT + COOL - np.minimum(SHARE * (IT + COOL), COOL)
)  # the curtailment fixture's served MW
CURT_MWH = float(np.minimum(SHARE * (IT + COOL), COOL).sum())
RATE = 0.05  # EUR/kWh, flat


def _metered_solve(monkeypatch, terms=None, hours: float = 1.0):
    """``_network`` behind a metered import Link (the grid on its own bus), solved through the
    router state as the results endpoints read it."""
    import routers.simulation as sim_router
    from tests.conftest import install_network_into_backend

    n = _network(hours)
    n.remove("Generator", "grid")
    n.add("Bus", "grid", carrier="AC")
    n.add(
        "Generator",
        "grid_supply",
        bus="grid",
        carrier="AC",
        p_nom=1000.0,
        marginal_cost=GRID_MC,
    )
    n.add("Link", "import", bus0="grid", bus1="dc_mv", p_nom=1000.0)
    install_network_into_backend(n)
    com = {
        "poc_link": "import",
        "import_tariff": {
            "id": "t",
            "name": "t",
            "jurisdiction": "DE",
            "valid_from": "2029-01-01",
            "items": [
                {
                    "id": "energy",
                    "kind": "energy",
                    "unit": "per_kwh",
                    "periods": [{"name": "all", "rate": RATE}],
                }
            ],
        },
    }
    cfg = SolverConfig(commercial=com)
    sim_router._state["solver_config"] = cfg
    monkeypatch.setattr(
        C, "project_terms", lambda: _terms() if terms is None else terms
    )
    n = PyPSAService.get_network()
    sink: dict = {}
    status, cond = run_simulation(
        cfg,
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: sink.update(kw),
    )
    assert status in ("ok", "optimal"), (status, cond)
    sim_router._state.update(sink)
    return n, cfg, sink


def test_the_series_is_committed_with_its_axis_and_survives_netcdf(
    monkeypatch, tmp_path
):
    from services.commercial.settlement_inputs import axis_hash

    n = _network()
    status, _, sink, _ = _solve(n, monkeypatch, _terms())
    assert status in ("ok", "optimal")
    series, flags = C.curtailment_series(n)
    assert flags == []
    assert series.to_numpy() == pytest.approx(np.minimum(SHARE * (IT + COOL), COOL))
    assert n.meta[C.META_KEY]["axis_hash"] == axis_hash(n.snapshots)
    assert n.meta[C.META_KEY]["capture_failed"] is False
    path = tmp_path / "n.nc"
    n.export_to_netcdf(path)
    back = pypsa.Network(path)
    assert C.curtailment_series(back)[0].to_numpy() == pytest.approx(series.to_numpy())


def test_the_reader_refuses_another_axis_or_a_missing_series(monkeypatch):
    n = _network()
    _solve(n, monkeypatch, _terms())
    assert C.curtailment_series(n)[1] == []
    n.set_snapshots(n.snapshots[:6])  # another axis than the record's
    assert C.curtailment_series(n) == (None, [C.NOT_ESTABLISHED])
    n = _network()
    _solve(n, monkeypatch, _terms())
    n.buses_t[C.SERIES_ATTR].iloc[3, 0] = np.nan
    assert C.curtailment_series(n) == (None, [C.NOT_ESTABLISHED])
    n.buses_t[C.SERIES_ATTR] = pd.DataFrame(index=n.snapshots)
    assert C.curtailment_series(n) == (None, [C.NOT_ESTABLISHED])
    assert C.curtailed_by_load(n) == ({}, [C.NOT_ESTABLISHED])


def test_off_commits_no_series_and_clears_an_old_one(monkeypatch):
    n = _network()
    _solve(n, monkeypatch, _terms())
    assert not n.buses_t[C.SERIES_ATTR].empty
    _solve(n, monkeypatch, None)
    assert C.META_KEY not in n.meta
    assert n.buses_t[C.SERIES_ATTR].empty
    assert C.curtailed_by_load(n) == ({}, [])


def test_energy_flows_close_with_curtailment_apart_from_supply_import_and_unserved(
    monkeypatch,
):
    import routers.results as R
    from services.results.energy_flows import energy_flows

    n, _cfg, sink = _metered_solve(monkeypatch)
    out = energy_flows(n, result_df=R._result_df, lost_load=sink.get("last_lost_load"))
    assert out["status"] == "ok", out["flags"]
    assert out["conservation"]["residual_mwh"] == pytest.approx(0.0, abs=1e-6)
    imported = float(n.links_t.p0["import"].sum())
    assert imported == pytest.approx(SERVED.sum())
    assert out["conservation"]["generation_mwh"] == pytest.approx(
        imported
    )  # never supply
    assert out["curtailed_load_mwh"] == {
        "cooling": pytest.approx(CURT_MWH)
    }  # shown as itself
    assert not out["unserved_mwh"]  # never unserved
    served = sum(
        r["mwh"] for r in out["rows"] if r["destination"] in ("it_load", "cooling")
    )
    assert served == pytest.approx(SERVED.sum())


def test_load_shape_serves_less_by_the_curtailment_and_never_counts_it_as_supply(
    monkeypatch,
):
    import routers.results as R
    from services.results.load_shape import load_shape

    n, _cfg, sink = _metered_solve(monkeypatch)
    out = load_shape(n, result_df=R._result_df, lost_load=sink.get("last_lost_load"))
    assert out["status"] == "ok"
    (row,) = out["annual"]
    assert row["load_served"] == pytest.approx(SERVED.sum())
    supply = sum(
        v or 0.0 for k, v in row.items() if k in ("solar", "wind", "genset", "grid")
    )
    assert supply == pytest.approx(SERVED.sum())


def test_cfe_counts_only_the_served_load(monkeypatch):
    import routers.results as R
    from services.results.cfe_score import compute_cfe_score

    n, cfg, _ = _metered_solve(monkeypatch)
    out = compute_cfe_score(n, cfg, result_df=R._result_df)
    assert out["per_period"]["_"]["load_mwh"] == pytest.approx(SERVED.sum())
    assert C.NOT_ESTABLISHED not in out["flags"]


def test_billing_bills_the_import_never_the_curtailed_energy(monkeypatch):
    import routers.results as R
    from services.results.billing import compute_billing

    n, cfg, _ = _metered_solve(monkeypatch)
    out = compute_billing(n, cfg, state={}, result_df=R._result_df)
    billed = out["per_period"]["_"]["per_item"]["energy"]
    assert billed == pytest.approx(SERVED.sum() * RATE * 1000.0)


def test_site_generators_never_hold_the_transient(monkeypatch):
    from services.commercial.lp_bindings import _parse, site_generators

    n, cfg, _ = _metered_solve(monkeypatch)
    assert C.GENERATOR not in site_generators(n, _parse(cfg.commercial))
    assert C.GENERATOR not in n.generators.index


def _infeasible(n):
    n.generators.at["grid", "p_nom"] = 50.0  # below demand less the cap, with no VOLL
    return n


@pytest.mark.parametrize("failure", ["infeasible", "rolling_refusal"])
def test_a_run_that_wrote_nothing_leaves_the_record_of_the_last(monkeypatch, failure):
    """The last run's dispatch stays, so the record that describes it stays too (GridSpine coherence 01)."""
    n = _network()
    status, _, _, _ = _solve(n, monkeypatch, _terms(d=2.0))
    assert status in ("ok", "optimal") and C.META_KEY in n.meta
    record = copy.deepcopy(n.meta[C.META_KEY])
    series, flags = C.curtailment_series(n)
    dispatch = n.generators_t.p.copy()
    assert series.sum() > 0 and flags == []
    if failure == "infeasible":
        status, cond, _, _ = _solve(
            _infeasible(n), monkeypatch, _terms(d=2.0), voll=0.0
        )
    else:
        status, cond, _, _ = _solve(
            n,
            monkeypatch,
            _terms(d=2.0),
            solve_strategy="rolling",
            rolling_horizon=6,
            rolling_overlap=0,
        )
    assert status not in ("ok", "optimal"), cond
    assert n.meta[C.META_KEY] == record
    kept, flags = C.curtailment_series(n)
    pd.testing.assert_series_equal(kept, series, check_exact=True)
    assert flags == []
    pd.testing.assert_frame_equal(n.generators_t.p, dispatch, check_exact=True)
    assert not partial_dispatch.is_partial(n)


@pytest.mark.parametrize("earlier", [True, False])
def test_a_run_that_fails_after_its_first_window_leaves_the_record_of_the_last(
    monkeypatch, earlier
):
    """The plan before comes back whole, its record with it; without one there is no record (E1-62)."""
    n = _network()
    if earlier:
        status, _, _, _ = _solve(n, monkeypatch, _terms())
        assert status in ("ok", "optimal")
        assert C.curtailment_series(n)[0].sum() > 0
    record, series = copy.deepcopy(n.meta.get(C.META_KEY)), C.curtailment_series(n)
    p_max = pd.Series(1.0, index=n.snapshots)
    p_max.iloc[6:] = 0.05
    n.generators_t.p_max_pu["grid"] = p_max
    status, cond, _, _ = _solve(
        n,
        monkeypatch,
        _terms(),
        voll=0.0,
        solve_strategy="rolling",
        rolling_horizon=6,
        rolling_overlap=0,
    )
    assert status not in ("ok", "optimal"), cond
    assert not partial_dispatch.is_partial(n)
    assert n.meta.get(C.META_KEY) == record
    if earlier:
        pd.testing.assert_series_equal(C.curtailment_series(n)[0], series[0])
    else:
        assert C.curtailment_series(n) == series == (None, [C.NOT_ESTABLISHED])


def test_a_rolling_run_with_a_duration_is_refused_with_its_kind(monkeypatch):
    status, cond, _, lines = _solve(
        _network(),
        monkeypatch,
        _terms(d=2.0),
        solve_strategy="rolling",
        rolling_horizon=6,
        rolling_overlap=0,
    )
    assert status == "error"
    assert cond.startswith(f"curtailment_refused: {C.ROLLING_WITHOUT_CARRY_IN}:")
    assert any(C.ROLLING_WITHOUT_CARRY_IN in ln for ln in lines)
    with pytest.raises(C.DcCurtailmentRefused):
        C.refuse_rolling(_terms(d=2.0))
    C.refuse_rolling(_terms())  # no duration: rolling is fine


def test_a_rolling_run_without_a_duration_still_solves(monkeypatch):
    status, cond, _, _ = _solve(
        _network(),
        monkeypatch,
        _terms(),
        solve_strategy="rolling",
        rolling_horizon=6,
        rolling_overlap=0,
    )
    assert status in ("ok", "optimal"), cond


def test_a_failed_capture_warns_and_records_unknown_energy(monkeypatch):
    from services import period_utils

    def boom(*_a, **_k):
        raise RuntimeError("forced")

    n = _network()
    monkeypatch.setattr(period_utils, "snapshot_weights", boom)
    status, _, _, lines = _solve(n, monkeypatch, _terms())
    monkeypatch.undo()
    assert status in ("ok", "optimal")
    assert any("[CURTAIL] WARN" in ln and "forced" in ln for ln in lines)
    rec = n.meta[C.META_KEY]
    assert rec["curtailed_mwh"] is None and rec["capture_failed"] is True
    assert rec["counts_as_unserved_energy"] is False
    assert C.curtailment_series(n) == (None, [C.NOT_ESTABLISHED])
    assert C.curtailed_by_load(n) == ({}, [C.NOT_ESTABLISHED])


def test_a_capture_without_the_dispatch_column_is_a_failed_capture():
    n = _network()
    undo: list = []
    captured: dict = {}
    msgs: list = []
    C.apply(n, msgs.append, undo, captured, terms=_terms())
    for _kind, fn in undo:
        fn()
    assert captured[C.META_KEY]["capture_failed"] is True
    assert any("[CURTAIL] WARN" in m for m in msgs)
    C.commit(n, captured)
    assert n.meta[C.META_KEY]["curtailed_mwh"] is None


def test_the_curtailed_energy_is_weighted_by_the_snapshot_hours(monkeypatch):
    n = _network(hours=2.0)
    status, _, _, _ = _solve(n, monkeypatch, _terms())
    assert status in ("ok", "optimal")
    assert n.meta[C.META_KEY]["curtailed_mwh"] == pytest.approx(2.0 * CURT_MWH)
    assert C.curtailment_series(n)[0].sum() == pytest.approx(CURT_MWH)  # MW, not MWh


def test_energy_flows_weight_the_curtailed_energy_by_the_snapshot_hours(monkeypatch):
    import routers.results as R
    from services.results.energy_flows import energy_flows

    n, _cfg, sink = _metered_solve(monkeypatch, hours=2.0)
    out = energy_flows(n, result_df=R._result_df, lost_load=sink.get("last_lost_load"))
    assert out["status"] == "ok", out["flags"]
    assert out["curtailed_load_mwh"] == {"cooling": pytest.approx(2.0 * CURT_MWH)}


def _committed(p_t=None, failed=False):
    """A network with a committed record, without a solve."""
    n = _network()
    series = pd.Series(np.minimum(SHARE * (IT + COOL), COOL), index=n.snapshots)
    captured = {
        C.META_KEY: {
            "p_t": series if p_t is None else p_t,
            "total_mwh": CURT_MWH,
            "capture_failed": failed,
            "price_eur_per_mwh": PRICE,
            "share": SHARE,
            "max_duration_h": None,
        }
    }
    C.commit(n, captured)
    return n, series


def test_commit_treats_a_flagged_or_a_missing_series_as_a_failed_capture():
    n, _ = _committed(failed=True)  # a flag beside a series still fails
    assert n.meta[C.META_KEY]["capture_failed"] is True
    assert n.meta[C.META_KEY]["curtailed_mwh"] is None
    n = _network()
    rec = {
        "p_t": None,
        "total_mwh": 1.0,
        "capture_failed": False,
        "price_eur_per_mwh": PRICE,
        "share": SHARE,
        "max_duration_h": None,
    }  # no series, no flag
    C.commit(n, {C.META_KEY: rec})
    assert n.meta[C.META_KEY]["capture_failed"] is True
    n, series = _committed()
    assert n.meta[C.META_KEY]["capture_failed"] is False
    assert C.curtailment_series(n)[0].to_numpy() == pytest.approx(series.to_numpy())


def test_the_reader_refuses_each_unreadable_state_on_its_own():
    n, series = _committed()
    n.meta[C.META_KEY]["capture_failed"] = True  # the flag alone
    assert C.curtailment_series(n) == (None, [C.NOT_ESTABLISHED])
    n, series = _committed()
    n.buses_t[C.SERIES_ATTR] = pd.DataFrame({"it_bus": series})  # another column
    assert C.curtailment_series(n) == (None, [C.NOT_ESTABLISHED])
    n, _ = _committed()
    del n.buses_t[C.SERIES_ATTR]  # no frame at all
    assert C.curtailment_series(n) == (None, [C.NOT_ESTABLISHED])
    n, _ = _committed()
    n.meta[C.META_KEY]["axis_hash"] = "another"  # the hash alone
    assert C.curtailment_series(n) == (None, [C.NOT_ESTABLISHED])
    n = _network()
    assert C.curtailment_series(n) == (None, [C.NOT_ESTABLISHED])  # no record


def test_without_the_cooling_load_the_surfaces_get_no_reduction():
    n, _ = _committed()
    assert set(C.curtailed_by_load(n)[0]) == {C.COOLING_LOAD}
    n.remove("Load", C.COOLING_LOAD)
    assert C.curtailed_by_load(n) == ({}, [C.NOT_ESTABLISHED])


def test_refuse_rolling_reads_the_project_and_passes_when_off(monkeypatch):
    monkeypatch.setattr(C, "project_terms", lambda: None)
    C.refuse_rolling()
    monkeypatch.setattr(C, "project_terms", lambda: _terms(d=2.0))
    with pytest.raises(C.DcCurtailmentRefused) as exc:
        C.refuse_rolling()
    assert exc.value.kind == C.ROLLING_WITHOUT_CARRY_IN


def test_energy_flows_refuse_a_curtailment_they_cannot_read(monkeypatch):
    import json

    import routers.results as R
    from services.results.energy_flows import energy_flows
    from services.results.load_shape import load_shape

    n, _cfg, sink = _metered_solve(monkeypatch)
    n.meta[C.META_KEY]["capture_failed"] = True
    lost = sink.get("last_lost_load")
    out = energy_flows(n, result_df=R._result_df, lost_load=lost)
    assert out["status"] != "ok"
    text = json.dumps(out, default=str)
    assert C.NOT_ESTABLISHED in text and "bus balance does not close" not in text
    shape = load_shape(n, result_df=R._result_df, lost_load=lost)
    assert shape["status"] != "ok" and C.NOT_ESTABLISHED in json.dumps(
        shape, default=str
    )


# ── C20: carry-in under the operational run (GK A C20a-C20f) ─────────────────

from services.solver import operational as OP  # noqa: E402


def _op(n, monkeypatch, terms, horizon=6, overlap=2, **cfg_kw):
    return _solve(
        n,
        monkeypatch,
        terms,
        solve_strategy="rolling",
        fixed_sizes="nameplate",
        rolling_horizon=horizon,
        rolling_overlap=overlap,
        **cfg_kw,
    )


def _bounds(p, hours, d):
    """(first, last, whole-run bound, sum) of every full-horizon run of the stitched dispatch."""
    w = np.full(len(p), hours)
    f = IT + COOL
    return [
        (
            i,
            j,
            d * SHARE * f[i : j + 1].max(),
            float((w[i : j + 1] * p[i : j + 1]).sum()),
        )
        for i, j in C.runs(pd.Series(w), d, pd.RangeIndex(len(p)))
    ]


def _starts(horizon, overlap, count=len(IT)):
    return [s for i, s, _ in OP.windows(pd.RangeIndex(count), horizon, overlap) if i]


@pytest.mark.parametrize("hours,d", [(1.0, 2.0), (2.0, 4.0)])
def test_the_operational_run_carries_the_duration_in_and_it_binds(
    monkeypatch, hours, d
):
    """C20, C9: with O > 0 the stitched dispatch holds every full-horizon run's bound (C20a's
    whole-run right-hand side), and a run across a window start is tight with a nonzero
    final dispatch before the start: the carry-in binds."""
    n = _network(hours=hours)
    status, cond, sink, lines = _op(n, monkeypatch, _terms(d=d))
    assert status in ("ok", "optimal"), cond
    p = _curtailed(sink).to_numpy()
    rows = _bounds(p, hours, d)
    assert min(b - s for _, _, b, s in rows) >= -1e-6
    starts = _starts(6, 2)
    tight = [
        (i, j)
        for i, j, b, s in rows
        if any(i < st <= j and p[i:st].sum() > 1e-6 for st in starts)
        and s == pytest.approx(b, abs=1e-6)
    ]
    assert tight
    carried = [ln for ln in lines if "carried in" in ln]
    assert (
        len(carried) == 3
        and "window 1: " in carried[0]
        and "(0 carried in)" in carried[0]
    )
    assert all("(0 carried in)" not in ln for ln in carried[1:])
    assert n.meta[C.META_KEY]["claim_limit"] == C.CLAIM_LIMIT
    assert "carried across operational windows" in C.CLAIM_LIMIT


def test_without_the_carry_in_the_stitched_dispatch_breaks_a_run(monkeypatch):
    """The counterfactual of C20: windows that see no dispatch before their start curtail past
    a run's bound at a boundary (H = 3, O = 1); with it, every run holds."""
    status, cond, sink, _ = _op(_network(), monkeypatch, _terms(d=2.0), 3, 1)
    assert status in ("ok", "optimal"), cond
    rows = _bounds(_curtailed(sink).to_numpy(), 1.0, 2.0)
    assert min(b - s for _, _, b, s in rows) >= -1e-6
    monkeypatch.setattr(C, "_carried", lambda n, full, a, b, w: np.zeros(b - a))
    status, cond, sink, _ = _op(_network(), monkeypatch, _terms(d=2.0), 3, 1)
    assert status in ("ok", "optimal"), cond
    rows = _bounds(_curtailed(sink).to_numpy(), 1.0, 2.0)
    assert min(b - s for _, _, b, s in rows) < -1e-3


def test_a_run_ended_before_the_window_is_already_held_so_dropping_it_changes_nothing(
    monkeypatch,
):
    """C20d: a run that ends before a window's start would enter that window as a row with no
    variable, ``0 <= bound - its final dispatch``; it holds at every start, so keeping it
    would change no stitched result."""
    status, cond, sink, _ = _op(_network(), monkeypatch, _terms(d=2.0))
    assert status in ("ok", "optimal"), cond
    p = _curtailed(sink).to_numpy()
    dropped = [
        (b, s) for st in _starts(6, 2) for i, j, b, s in _bounds(p, 1.0, 2.0) if j < st
    ]
    assert dropped and all(s <= b + 1e-6 for b, s in dropped)


def _window_state(before, start=4, stop=10, written=6):
    n = _network()
    n.add("Generator", C.GENERATOR, bus=C.COOLING_BUS, p_nom=30.0)
    p = pd.Series(np.nan, index=n.snapshots)
    p.iloc[:start] = before
    n.generators_t.p[C.GENERATOR] = p
    window = {
        "network": n,
        "index": 1,
        "start": start,
        "stop": stop,
        "written": written,
    }
    return n, n.snapshots[start:stop], window


def test_window_rows_carry_the_whole_runs_bound_less_the_final_dispatch():
    """C20a: each row's right-hand side is D * share * max F over the whole run (the
    full-horizon facility), less the run's final dispatch before the start; rows past the
    window's end are cut at it; a carry-in row is feasible at zero curtailment."""
    before = np.array([20.0, 20.0, 0.0, 1.0])
    n, sns, window = _window_state(before)
    rows, carried = C._window_rows(n, sns, _terms(d=2.0), window, print)
    f = IT + COOL
    full = C.runs(pd.Series(1.0, index=range(12)), 2.0, pd.RangeIndex(12))
    live = [(i, j) for i, j in full if j >= 4 and i < 10]
    assert len(rows) == len(live) and carried == sum(i < 4 for i, _ in live)
    for (i, j), (a, b, bound) in zip(live, rows):
        assert (a, b) == (max(i, 4) - 4, min(j, 9) - 4)
        whole = 2.0 * SHARE * f[i : j + 1].max()
        assert bound == pytest.approx(whole - before[i:4].sum() if i < 4 else whole)
        assert bound >= 0.0
    assert any(
        j > 9 for _, j in live
    )  # a run cut at the window's end keeps its whole bound


@pytest.mark.parametrize(
    "over,options,clips",
    [
        (5e-7, {}, True),  # under the 1e-6 MWh floor: solver noise
        (2e-6, {}, False),  # above the floor (and above 1e-9 of the bound)
        (1e-3, {}, False),
        (5e-6, {"primal_feasibility_tolerance": 1e-6}, True),  # 10x a looser solver
        (2e-5, {"primal_feasibility_tolerance": 1e-6}, False),
        (5e-7, {"primal_feasibility_tolerance": "x"}, True),  # unreadable: the floor
        (2e-6, {"primal_feasibility_tolerance": float("nan")}, False),
    ],
)
def test_a_carry_in_overshoot_within_the_noise_floor_clips_and_a_larger_one_refuses(
    over, options, clips
):
    """C20a: an overshoot up to max(1e-9 * bound, CARRY_IN_FLOOR_MWH, 10x the solver's primal
    feasibility tolerance) clips to 0 with a log line naming the run; more raises typed."""
    whole = 2.0 * SHARE * (IT + COOL)[2:5].max()  # the run (2, 4) across start 4
    assert 1e-9 * whole < 5e-7  # the floor, not the relative term, decides here
    n, sns, window = _window_state(np.array([0.0, 0.0, whole / 2, whole / 2 + over]))
    window["solver_options"] = options
    lines: list[str] = []
    if clips:
        rows, _ = C._window_rows(n, sns, _terms(d=2.0), window, lines.append)
        assert rows[0] == (0, 0, 0.0)
        assert any("clipped to 0" in ln and str(n.snapshots[2]) in ln for ln in lines)
        return
    with pytest.raises(C.DcCurtailmentRefused) as exc:
        C._window_rows(n, sns, _terms(d=2.0), window, lines.append)
    assert exc.value.kind == C.CARRY_IN_OVER_BOUND


def test_the_carry_in_floor_is_ten_times_highs_default_tolerance():
    assert C.CARRY_IN_FLOOR_MWH == pytest.approx(10 * 1e-7)
    assert C._clip_floor({}) == C.CARRY_IN_FLOOR_MWH
    assert C._clip_floor(
        {"solver_options": {"primal_feasibility_tolerance": 1e-9}}
    ) == (C.CARRY_IN_FLOOR_MWH)


@pytest.mark.parametrize("fault", ["nan", "missing", "unwritten"])
def test_a_carry_in_with_no_final_dispatch_is_refused_typed(fault):
    """C20c: a NaN, a missing column, or a start the earlier windows did not reach."""
    n, sns, window = _window_state(np.array([20.0, 20.0, 0.0, 1.0]))
    if fault == "nan":
        n.generators_t.p.loc[n.snapshots[3], C.GENERATOR] = np.nan
    elif fault == "missing":
        n.generators_t.p = n.generators_t.p.drop(columns=C.GENERATOR)
    else:
        window["written"] = 3
    with pytest.raises(C.DcCurtailmentRefused) as exc:
        C._window_rows(n, sns, _terms(d=2.0), window, print)
    assert exc.value.kind == C.CARRY_IN_UNAVAILABLE


def test_a_window_whose_snapshots_are_not_the_lps_is_an_error():
    n, _sns, window = _window_state(np.zeros(4))
    with pytest.raises(RuntimeError, match="operational window"):
        C._window_rows(n, n.snapshots[4:9], _terms(d=2.0), window, print)


def test_outside_an_operational_window_a_mid_horizon_lp_reads_no_dispatch():
    """C20b: a sub-horizon LP built outside ``run_windows`` keeps today's rows over its own
    snapshots and never reads ``generators_t.p`` (a previous run's dispatch, here poisoned)."""
    n, sns, _window = _window_state(np.full(4, 1e6))
    n.generators_t.p.loc[:, C.GENERATOR] = np.nan
    n.optimize.create_model(snapshots=sns)
    lines: list[str] = []
    rows, nz = C.add_rows(n, sns, _terms(d=2.0), lines.append)
    assert rows == len(C.runs(pd.Series(1.0, index=range(6)), 2.0, pd.RangeIndex(6)))
    assert nz == 3 * rows and "carried in" not in lines[0]


def test_the_window_flag_names_its_network_and_is_reset_after_a_run(monkeypatch):
    a, b = _network(), _network()
    token = OP._WINDOW.set(
        {"network": a, "index": 0, "start": 0, "stop": 6, "written": 0}
    )
    try:
        assert OP.current_window(a)["stop"] == 6
        assert OP.current_window(b) is None
    finally:
        OP._WINDOW.reset(token)
    assert OP.current_window(a) is None
    seen: list = []
    real = OP.current_window
    monkeypatch.setattr(
        OP, "current_window", lambda n: seen.append(real(n)) or seen[-1]
    )
    status, cond, _, _ = _op(
        a,
        monkeypatch,
        _terms(d=2.0),
        solver_options={"primal_feasibility_tolerance": 1e-7},
    )
    assert status in ("ok", "optimal"), cond
    # DC-07 S3: the full-horizon reference solves first, with no window flagged (C23).
    ref, seen = seen[0], seen[1:]
    assert ref is None
    assert [w["index"] for w in seen] == [0, 1, 2]
    assert all(
        w["solver_options"]["primal_feasibility_tolerance"] == 1e-7 for w in seen
    )
    assert real(a) is None


def test_a_failed_window_is_never_a_carry_in_source(monkeypatch):
    """C20, C2: window 2 is infeasible; the run stops typed, window 3 builds no rows, and no
    curtailment record or flag is left."""
    n = _network()
    pmax = pd.Series(1.0, index=n.snapshots)
    pmax.iloc[7] = 0.01  # 10 MW of grid at snapshot 7, in window 2 only ([4, 10))
    n.generators_t.p_max_pu["grid"] = pmax
    status, cond, _, lines = _op(n, monkeypatch, _terms(d=2.0), voll=0.0)
    assert status not in ("ok", "optimal")
    assert "operational_window_failed: window 2" in cond
    windows = [ln for ln in lines if "carried in" in ln]
    assert [ln.split(":")[0] for ln in windows] == [
        "[CURTAIL] window 1",
        "[CURTAIL] window 2",
    ]
    assert OP.current_window(n) is None
    assert C.META_KEY not in n.meta
    assert C.curtailment_series(n) == (None, [C.NOT_ESTABLISHED])


@pytest.mark.parametrize(
    "hours,d,ok", [(2.0, 4.0, True), (2.0, 5.0, False), (1.0, 4.0, True)]
)
def test_a_duration_the_first_window_cannot_hold_is_refused_before_any_window(
    monkeypatch, hours, d, ok
):
    """C21 / C20e, in weighted hours: H = 3 two-hourly snapshots hold D = 4 plus one snapshot
    but not D = 5, refused before the first window. Hourly, H = 6 holds D = 4 though the last
    window ([8, 12)) is shorter than D plus one: its runs carry in."""
    n = _network(hours=hours)
    horizon, overlap = (3, 1) if hours == 2.0 else (6, 2)
    status, cond, sink, lines = _op(n, monkeypatch, _terms(d=d), horizon, overlap)
    if ok:
        assert status in ("ok", "optimal"), cond
        rows = _bounds(_curtailed(sink).to_numpy(), hours, d)
        assert min(b - s for _, _, b, s in rows) >= -1e-6
        return
    assert status == "error"
    assert cond.startswith(f"curtailment_refused: {C.DURATION_EXCEEDS_WINDOW}:")
    assert not any("carried in" in ln or "window(s) solved" in ln for ln in lines)
    assert C.GENERATOR not in n.generators.index
    with pytest.raises(C.DcCurtailmentRefused) as exc:
        C.check_window(n, 3, _terms(d=5.0))
    assert exc.value.kind == C.DURATION_EXCEEDS_WINDOW
    C.check_window(n, 3, _terms())  # no duration: nothing to fit
    C.check_window(n, 3, _terms(d=4.0))


def test_with_no_overlap_each_window_carries_in_from_the_last(monkeypatch):
    """C20 at O = 0: a window starts where the last one stopped (start == written); the
    carry-in still binds, so the stitched dispatch holds every full-horizon run."""
    status, cond, sink, lines = _op(_network(), monkeypatch, _terms(d=2.0), 4, 0)
    assert status in ("ok", "optimal"), cond
    rows = _bounds(_curtailed(sink).to_numpy(), 1.0, 2.0)
    assert min(b - s for _, _, b, s in rows) >= -1e-6
    assert sum("carried in" in ln and "(0 carried in)" not in ln for ln in lines) == 2


def test_check_window_without_project_terms_is_a_no_op(monkeypatch):
    monkeypatch.setattr(C, "project_terms", lambda: None)
    C.check_window(_network(), 1)
    C.refuse_rolling()


def test_a_window_carries_in_only_from_its_own_period():
    """Runs never cross a period: a window in the second period carries in from that period's
    snapshots before its start, never from the first period's."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=6, freq="h"))
    n.set_investment_periods([2030, 2040])
    n.add("Bus", "dc_mv")
    n.add("Bus", "it_bus")
    n.add("Load", "it_load", bus="it_bus", p_set=pd.Series(IT, index=n.snapshots))
    n.add("Load", "cooling", bus="dc_mv", p_set=pd.Series(COOL, index=n.snapshots))
    n.add("Generator", C.GENERATOR, bus="dc_mv", p_nom=30.0)
    p = pd.Series(np.nan, index=n.snapshots)
    p.iloc[:8] = 1.0
    n.generators_t.p[C.GENERATOR] = p
    window = {"network": n, "index": 1, "start": 8, "stop": 12, "written": 9}
    rows, carried = C._window_rows(n, n.snapshots[8:12], _terms(d=2.0), window, print)
    f = IT + COOL
    assert carried == 2  # the runs from 2040's positions 6 and 7
    assert rows[0] == (0, 0, pytest.approx(2.0 * SHARE * f[6:9].max() - 2.0))
    assert rows[1] == (0, 1, pytest.approx(2.0 * SHARE * f[7:10].max() - 1.0))


def test_a_carry_in_that_meets_its_bound_exactly_is_not_a_clip():
    """C20a: a bound of exactly 0 after the carry-in is no overshoot: no clip line."""
    whole = 2.0 * SHARE * (IT + COOL)[2:5].max()  # the run (2, 4) across start 4
    n, sns, window = _window_state(np.array([0.0, 0.0, whole, 0.0]))
    lines: list[str] = []
    rows, _ = C._window_rows(n, sns, _terms(d=2.0), window, lines.append)
    assert rows[0] == (0, 0, 0.0)
    assert not any("clipped" in ln for ln in lines)


def test_on_a_large_bound_the_relative_tolerance_decides():
    """C20a: with a bound above 1000 MWh, 1e-9 * bound exceeds the floor: an overshoot between
    the two clips; one past 1e-9 * bound raises."""
    scale = 1e4
    whole = 2.0 * SHARE * (IT + COOL)[2:5].max() * scale
    assert 1e-9 * whole > 1e2 * C.CARRY_IN_FLOOR_MWH
    for over, clips in ((1e-9 * whole / 2, True), (1e-9 * whole * 2, False)):
        n, sns, window = _window_state(
            np.array([0.0, 0.0, whole / 2, whole / 2 + over])
        )
        n.loads_t.p_set *= scale
        lines: list[str] = []
        if clips:
            rows, _ = C._window_rows(n, sns, _terms(d=2.0), window, lines.append)
            assert rows[0] == (0, 0, 0.0) and any("clipped" in ln for ln in lines)
        else:
            with pytest.raises(C.DcCurtailmentRefused) as exc:
                C._window_rows(n, sns, _terms(d=2.0), window, lines.append)
            assert exc.value.kind == C.CARRY_IN_OVER_BOUND


def test_with_a_fractional_duration_the_lookback_reaches_the_earliest_spanning_run():
    """C20 lookback: with unit weights, D = 2.5 h and the start at 6, the runs spanning the
    start are (3, 6), (4, 7) and (5, 8); the earliest starts D + one snapshot before the start,
    so the lookback must reach back by the longest snapshot too."""
    before = np.array([0.0, 0.0, 0.0, 9.0, 1.0, 1.0])
    n, sns, window = _window_state(before, start=6, stop=12, written=8)
    rows, carried = C._window_rows(n, sns, _terms(d=2.5), window, print)
    f = IT + COOL
    spanning = [
        (i, j)
        for i, j in C.runs(pd.Series(1.0, index=range(12)), 2.5, pd.RangeIndex(12))
        if i < 6 <= j
    ]
    assert spanning == [(3, 6), (4, 7), (5, 8)]
    assert carried == 3
    assert rows[0] == (0, 0, pytest.approx(2.5 * SHARE * f[3:7].max() - 11.0))


def test_an_operational_run_with_a_fractional_duration_holds_every_run(monkeypatch):
    """The same lookback through the operational run (H 6, O 2, D 2.5 h): the stitched
    dispatch holds every full-horizon run, including those starting 3 snapshots before a
    window."""
    status, cond, sink, lines = _op(_network(), monkeypatch, _terms(d=2.5))
    assert status in ("ok", "optimal"), cond
    rows = _bounds(_curtailed(sink).to_numpy(), 1.0, 2.5)
    assert min(b - s for _, _, b, s in rows) >= -1e-6
    assert [ln.count("(3 carried in)") for ln in lines if "carried in" in ln][1:] == [
        1,
        1,
    ]


# ── asset-walk-followups 01 (GK A F4): the EH report's sizing never counts it ─


def _sizing_with_the_old_slack_set(n, monkeypatch) -> dict:
    """The EH report's sizing under eh_report's old private slack set."""
    from services.adequacy import eh_report as R

    with monkeypatch.context() as m:
        m.setattr(
            R,
            "_is_slack",
            lambda name, carrier: (
                str(name).startswith("__voll")
                or carrier in {"voll", "load_shedding", "dsr", "demand_response"}
            ),
        )
        return R.sizing_summary_from_network(n)


def test_the_eh_report_sizing_drops_the_curtailable_load_mid_solve(monkeypatch):
    """With the generator in the network (between apply and restore), the report
    differs from the old slack set only by the dc_curtailment entry."""
    from services.adequacy import eh_report as R

    n = _network()
    C.apply(n, lambda _m: None, [], {}, terms=_terms())
    assert C.GENERATOR in n.generators.index
    old = _sizing_with_the_old_slack_set(n, monkeypatch)
    new = R.sizing_summary_from_network(n)
    peak = float(n.generators.at[C.GENERATOR, "p_nom"])
    assert old["by_carrier"] == {"AC": 1000.0, "dc_curtailment": peak}
    assert new["by_carrier"] == {"AC": 1000.0}
    assert old["total_p_nom_mw"] == pytest.approx(1000.0 + peak)
    assert new["total_p_nom_mw"] == pytest.approx(1000.0)
    assert new["assets"] == old["assets"] == []


def test_the_eh_report_sizing_of_a_solved_dc07_network_is_unchanged(monkeypatch):
    """After a real solve the restore has removed the generator, so the report on
    the solved network is the same under the old and the new slack sets."""
    from services.adequacy import eh_report as R

    n = _network()
    status, _, sink, _ = _solve(n, monkeypatch, _terms())
    assert status in ("ok", "optimal")
    assert _curtailed(sink).sum() > 0
    assert C.GENERATOR not in n.generators.index
    new = R.sizing_summary_from_network(n)
    assert new == _sizing_with_the_old_slack_set(n, monkeypatch)
    assert new["by_carrier"] == {"AC": 1000.0}
