"""
I2c of the campus island plan (2026-10-07): linearised unit commitment,
the islanding variants as separate solves, and the cost of island
capability (``services/solver/island.py``).

Every case is a tiny hand network (the I2a/I2b fixtures) with the answer
worked by hand:

- linearised UC commits the fixed-size gensets; their online capacity
  u_g(t)·p_nom_g replaces the ``spinning`` flag at the instant of islanding
  (headroom, RoCoF inertia, GFM MVA at 0⁺), and PyPSA's own
  p ≥ u·p_min_pu·p_nom makes it cost minimum-load fuel;
- ``island_study`` solves the project without the island rows and once per
  scenario, and reports each cost, their differences, and the binding rows
  with their hours and duals.
"""
from __future__ import annotations

import pytest

from gridspine.schema.island import validate_island_config
from services.solver.island import (
    IslandRefusal,
    _wrap_with_island,
    island_extra_functionality,
    island_study,
    linearised_uc,
)
from services.solver_service import SolverConfig
from tests.test_island_rows import (
    SLACK,
    TOL,
    _VSM,
    T,
    _a,
    _extendable_genset,
    _genset,
    _hub,
    _island,
    _net,
    _p_nom,
    _run,
    _seamless,
    _units,
)


def _uc(units, **kw):
    """A seamless sidecar with linearised UC on."""
    island = _seamless(units, **kw)
    island["requirements"]["linearised_uc"] = True
    return island


def _solve_uc(n, island, **kw):
    with linearised_uc(n, island) as uc_kw:
        status, cond = n.optimize(
            solver_name="highs", extra_functionality=island_extra_functionality(island, **kw),
            **uc_kw)
    assert (status, cond) == ("ok", "optimal")
    return n


def _infeasible_hint(n, island, *, uc=True, **kw) -> str:
    """Solve a case the event rows make infeasible; the solver's
    infeasibility hints, as one text."""
    import contextlib
    import queue

    from services.solver.diagnostics import _diagnose_infeasibility

    with (linearised_uc(n, island) if uc else contextlib.nullcontext({})) as uc_kw:
        status, cond = n.optimize(
            solver_name="highs", extra_functionality=island_extra_functionality(island, **kw),
            **uc_kw)
    assert status != "ok" and "infeasible" in str(cond).lower(), (status, cond)
    log = queue.SimpleQueue()
    _diagnose_infeasibility(n, None, log)
    return " ".join(log.get() for _ in range(log.qsize()))


def _status(n, g="g"):
    return n.generators_t.status[g]


def _committed_genset(**extra):
    return _genset(p_min_pu=_a(0.3), **extra)


# ── linearised UC (Q7) ──────────────────────────────────────────────────────


def test_linearised_uc_buys_exactly_the_online_capacity_headroom_needs():
    """10 MW load, the BESS capped at 7 MW. A committed 6 MW genset at
    p_min_pu 0.3 runs at p ≥ 1.8·u, which the import no longer carries, so
    the step is 10 − p. The genset is credited at min(6u − p, its 50 % step
    3u: frequency.py:632), so the row is 7 + min(4.2u, 3u) ≥ 10 − 1.8u at
    p = 1.8u: u = 3/4.8 = 5/8, and it burns its minimum load p = 1.125 MW.

    With the event rows the 10 MW load is also E2's step, which the genset's
    running does not shrink, and the genset is credited at min(6u − p, its
    50 % step 3u) = 3u: 7 + 3u ≥ 10, so u = 1 (p = 1.8 MW)."""
    island = _uc(_units(gensets={"g": _committed_genset()}))
    for event_rows, u in ((False, 5 / 8), (True, 1.0)):
        n = _hub(load=10.0, gensets=[("g", 6.0)])
        n.storage_units.at["bess", "p_nom_max"] = 7.0
        n = _solve_uc(n, island, event_rows=event_rows)
        assert _p_nom(n) == pytest.approx(7.0, abs=TOL)
        assert _status(n).to_numpy() == pytest.approx([u] * 4, abs=TOL)
        assert n.generators_t.p["g"].to_numpy() == pytest.approx([1.8 * u] * 4, abs=TOL)
        uc = n._island_facts["uc"]
        assert uc["committed"] == ["g"] and uc["status"].startswith("linearised")


def test_without_uc_the_genset_must_run_to_cut_the_step():
    """The same case with UC off: the cold genset is not online at 0⁺, so it
    can only help by running 3 MW to cut the import to the 7 MW the BESS
    covers. UC buys the same cover at 1.125 MW of minimum load, cheaper.

    With the event rows the cold case cannot hold E2, the 10 MW load as a
    step: running the genset does not shrink it, and a cold genset gives
    nothing at 0⁺, so the capped 7 MW BESS is 3 MW short. The hints say so."""
    def case():
        n = _hub(load=10.0, gensets=[("g", 6.0)])
        n.storage_units.at["bess", "p_nom_max"] = 7.0
        return n
    cold = case()
    status, _ = cold.optimize(solver_name="highs", extra_functionality=island_extra_functionality(
        _seamless(_units(gensets={"g": _committed_genset()})), event_rows=False))
    assert status == "ok"
    assert cold.generators_t.p["g"].to_numpy() == pytest.approx([3.0] * 4, abs=TOL)
    warm = _solve_uc(case(), _uc(_units(gensets={"g": _committed_genset()})), event_rows=False)
    # 4 h × (3 − 1.125) MW × (1000 − 10) of fuel over import.
    assert cold.objective - warm.objective == pytest.approx(4 * 1.875 * 990.0, abs=1e-3)
    hint = _infeasible_hint(case(), _seamless(_units(gensets={"g": _committed_genset()})), uc=False)
    assert "Island-e2-up: the largest load step is 10.00 MW" in hint
    assert "only 7.00 MW" in hint and "charge at 3.00 MW or more" in hint


def test_a_committed_gensets_headroom_is_scaled_by_its_availability():
    """p_max_pu 0.5: online capacity is u·0.5·6, so with the BESS capped at
    8 MW the row 8 + 3u − p ≥ 10 − p gives u = 2/3 (1/3 if p_max_pu were
    ignored).

    With the event rows E2's 10 MW step gets 8 + min(3u − 1.8u, 3u) ≤ 9.2 MW
    at u = 1: infeasible, 0.8 MW short, and the hints say so."""
    def case():
        n = _hub(load=10.0, gensets=[("g", 6.0)])
        n.generators.at["g", "p_max_pu"] = 0.5
        n.storage_units.at["bess", "p_nom_max"] = 8.0
        return n
    island = _uc(_units(gensets={"g": _committed_genset()}))
    n = _solve_uc(case(), island, event_rows=False)
    assert _status(n).to_numpy() == pytest.approx([2 / 3] * 4, abs=TOL)
    hint = _infeasible_hint(case(), island)
    assert "Island-e2-up: the largest load step is 10.00 MW" in hint
    assert "only 9.20 MW" in hint and "charge at 0.80 MW or more" in hint


def test_linearised_uc_counts_the_committed_inertia_in_rocof():
    """4 MW load at 1 Hz/s: 2M ≥ 50·ΔP⁺. A VSM BESS (H_v 4 s, pf 1) capped at
    23.5 MW gives 188; a committed 6 MW genset (H 1.5 s, cos φ 0.8) adds
    2·1.5·6/0.8·u = 22.5·u and, at its minimum load p = 1.8·u, cuts the step
    to 4 − 1.8·u. So 188 + 22.5·u ≥ 200 − 90·u: u = 12/112.5 = 8/75."""
    n = _hub(load=4.0, gensets=[("g", 6.0)])
    n.storage_units.at["bess", "p_nom_max"] = 23.5
    n.storage_units.at["bess", "marginal_cost"] = 1.0  # idle: else it may shift u between the hours at no cost
    n = _solve_uc(n, _uc(_units(bess=_VSM, gensets={"g": _committed_genset()}), rocof=1.0))
    assert _status(n).to_numpy() == pytest.approx([8 / 75] * 4, abs=TOL)


def test_linearised_uc_counts_the_committed_mva_at_the_instant():
    """10 MW critical load at a 0 margin, the step overridden to 0: the BESS
    (pf 0.95) capped at 4.75 MW gives 5 MVA, and the committed genset adds
    u·6/0.8 = 7.5·u, so u = 2/3.

    With the event rows the 10 MW critical load is also E2's step (the
    override is the islanding step's only): 4.75 + min(4.2u, 3u) ≤ 7.75 MW,
    infeasible, 2.25 MW short, and the hints say so."""
    def case():
        n = _hub(crit=10.0, gensets=[("g", 6.0)])
        n.storage_units.at["bess", "p_nom_max"] = 4.75
        return n
    island = _uc(_units(gensets={"g": _committed_genset()}))
    n = _solve_uc(case(), island, delta_p_plus=0.0, event_rows=False)
    assert _status(n).to_numpy() == pytest.approx([2 / 3] * 4, abs=TOL)
    hint = _infeasible_hint(case(), island, delta_p_plus=0.0)
    assert "Island-e2-up: the largest load step is 10.00 MW" in hint
    assert "only 7.75 MW" in hint and "charge at 2.25 MW or more" in hint


def test_a_committed_genset_takes_its_minimum_load_from_pypsa_not_the_spinning_row():
    """UC replaces the spinning flag: no Island-min-load row, and PyPSA's own
    p ≥ u·p_min_pu·p_nom holds instead. With the event rows u = 1, as in
    ``test_linearised_uc_buys_exactly_the_online_capacity_headroom_needs``."""
    for event_rows, u in ((False, 5 / 8), (True, 1.0)):
        n = _hub(load=10.0, gensets=[("g", 6.0)])
        n.storage_units.at["bess", "p_nom_max"] = 7.0
        n = _solve_uc(n, _uc(_units(gensets={"g": _committed_genset(spinning=True)})),
                      event_rows=event_rows)
        assert not any(c.startswith("Island-min-load") for c in n.model.constraints)
        assert _status(n).to_numpy() == pytest.approx([u] * 4, abs=TOL)


def test_the_sidecar_p_min_pu_is_written_for_the_solve_and_restored():
    n = _hub(load=10.0, gensets=[("g", 6.0)])
    n.storage_units.at["bess", "p_nom_max"] = 7.0
    _solve_uc(n, _uc(_units(gensets={"g": _committed_genset()})))
    assert not bool(n.generators.at["g", "committable"])
    assert float(n.generators.at["g", "p_min_pu"]) == 0.0


def test_a_committed_genset_needs_a_minimum_load():
    """Without p_min_pu a committed genset's headroom is free (review B4)."""
    n = _hub(load=10.0, gensets=[("g", 6.0)])
    with pytest.raises(IslandRefusal, match="p_min_pu"):
        with linearised_uc(n, _uc(_units(gensets={"g": _genset()}))):
            pass


def test_an_extendable_genset_is_not_committed():
    """PyPSA models committable-extendable units with big-M, so u·p_nom is
    bilinear: an extendable genset is never committed, and the facts say so.
    It may still be spinning (I2b)."""
    n = _hub(load=10.0, gensets=[("g", 6.0)])
    _extendable_genset(n, "gx", p_nom_max=10.0)
    units = _units(gensets={"g": _committed_genset(),
                            "gx": _committed_genset(unit_mw=_a(5.0), spinning=True)})
    n = _solve_uc(n, _uc(units))
    uc = n._island_facts["uc"]
    assert uc["committed"] == ["g"]
    assert uc["not_committed"]["gx"] == "not committed: extendable (big-M bilinear)"
    assert "Island-min-load-gx" in n.model.constraints
    assert not bool(n.generators.at["gx", "committable"])


def test_uc_on_without_a_committed_genset_is_refused_at_the_rows():
    """The rows read u from the model: a fixed genset left uncommitted (the
    solve did not go through ``linearised_uc``) is a refusal, not a silent
    fall-back to the spinning flag."""
    n = _hub(load=10.0, gensets=[("g", 6.0)])
    with pytest.raises(IslandRefusal, match="committ"):
        n.optimize(solver_name="highs", extra_functionality=island_extra_functionality(
            _uc(_units(gensets={"g": _committed_genset()}))))


def test_a_committed_link_genset_counts_its_electrical_output():
    """A Link genset (fuel → site, η 0.4, p_nom 15 on the fuel side = 6 MW
    out): u·6 of online output, as for the Generator, so u = 5/8. With the
    event rows E2's 10 MW step against 7 + its 50 % step credit 3u: u = 1."""
    for event_rows, u in ((False, 5 / 8), (True, 1.0)):
        n = _hub(load=10.0)
        n.add("Bus", "fuel")
        n.add("Generator", "diesel", bus="fuel", p_nom=1000.0, marginal_cost=400.0)
        n.add("Link", "g", bus0="fuel", bus1="site", p_nom=15.0, efficiency=0.4)
        n.links.at["g", "eh_role"] = ""
        n.storage_units.at["bess", "p_nom_max"] = 7.0
        n = _solve_uc(n, _uc(_units(gensets={"g": _committed_genset()})), event_rows=event_rows)
        assert n.links_t.status["g"].to_numpy() == pytest.approx([u] * 4, abs=TOL)


@pytest.mark.parametrize("strategy,sclopf", [("rolling", False), ("full", True),
                                             ("myopic", False)])
def test_uc_on_rolling_scopf_and_myopic_is_refused_with_a_reason(strategy, sclopf,
                                                                  monkeypatch):
    from services.solver import island as island_mod
    monkeypatch.setattr(island_mod, "_effective_path",
                        lambda n, cfg: {"solve_strategy": strategy, "sclopf": sclopf})
    with pytest.raises(IslandRefusal, match="linearised unit commitment"):
        _wrap_with_island(_net(), None, SolverConfig(island_constraints=True),
                          island=_uc(_units()))


@pytest.mark.parametrize("event_rows, u", [(False, 5 / 8), (True, 1.0)])
def test_run_simulation_passes_linearised_uc_and_restores_the_network(monkeypatch, event_rows, u):
    """The run_simulation path; u as in the first linearised-UC toy (1 with the
    event rows). The test seam reaches it through island_extra_functionality's
    default; run_simulation itself takes no such keyword."""
    import functools

    from services.solver import island as island_mod

    monkeypatch.setattr(island_mod, "island_extra_functionality", functools.partial(
        island_mod.island_extra_functionality, event_rows=event_rows))
    n = _hub(load=10.0, gensets=[("g", 6.0)])
    n.storage_units.at["bess", "p_nom_max"] = 7.0
    island = _uc(_units(gensets={"g": _committed_genset()}))
    status, condition, _ = _run(n, SolverConfig(island_constraints=True), monkeypatch, island)
    assert status in ("ok", "optimal"), condition
    assert _status(n).to_numpy() == pytest.approx([u] * 4, abs=TOL)
    assert not bool(n.generators.at["g", "committable"])
    assert float(n.generators.at["g", "p_min_pu"]) == 0.0


# ── the variants and the cost of island capability ─────────────────────────


def _both(units, **kw):
    """Both unplanned scenarios; blocks small enough that a 20 MW genset
    passes ups_bridged on its own."""
    return _island(units=units, k=0, scenarios=("ups_bridged", "seamless"), blocks=[1.0],
                   sustained_h=1.0, bridge_s=1.0, **{**SLACK, **kw})


def test_the_cost_of_seamless_is_the_extra_bess_headroom():
    """10 MW import, a cold 20 MW genset. ups_bridged: the genset carries the
    1 MW block and no BESS is bought. seamless: the BESS needs 10 MW of
    headroom at 100/MW, so seamless costs 1000 more."""
    n = _hub(load=9.0, crit=1.0, gensets=[("g", 20.0)])
    out = island_study(n, _both(_units(gensets={"g": _genset()})))
    v = out["variants"]
    assert v["ups_bridged"]["objective"] == pytest.approx(v["baseline"]["objective"], abs=TOL)
    assert out["cost_of_island_capability"]["ups_bridged"] == pytest.approx(0.0, abs=TOL)
    assert out["cost_of_island_capability"]["seamless"] == pytest.approx(1000.0, abs=TOL)
    assert out["cost_of_seamless"] == pytest.approx(1000.0, abs=TOL)
    assert v["seamless"]["facts"]["instant"]["scenarios"] == ["seamless"]
    assert _p_nom(n) == 0.0                       # the study solves copies


def test_the_cost_of_island_capability_is_the_reserve():
    """The I2a energy case: 20 MW of BESS at 100/MW that the unconstrained
    solve does not buy."""
    out = island_study(_net(), _island())
    assert out["cost_of_island_capability"]["planned"] == pytest.approx(2000.0, abs=TOL)
    assert out["cost_of_seamless"] is None


def test_binding_rows_report_their_hours_and_duals():
    """The seamless headroom row binds, and its duals sum to the BESS's
    capital cost (p_nom sits in every hour's row; the LP may put the whole
    dual on one hour, since every hour asks for the same 10 MW)."""
    n = _hub(load=9.0, crit=1.0, gensets=[("g", 20.0)])
    out = island_study(n, _both(_units(gensets={"g": _genset()})))
    rows = {r["row"]: r for r in out["variants"]["seamless"]["binding"]}
    up = rows["Island-headroom-up"]
    assert up["hours"] and len(up["hours"]) == len(up["duals"])
    # A slack row (the steady-island MVA, with 1 MW of critical load) is built but
    # not binding, and no reported hour has a zero dual.
    assert "Island-mva-steady" in out["variants"]["seamless"]["facts"]["instant"]["rows"]
    assert "Island-mva-steady" not in rows
    assert all(abs(d) > 1e-6 for r in rows.values() for d in r["duals"])
    assert sum(up["duals"]) == pytest.approx(100.0, abs=TOL)
    assert all(not r["row"].startswith("Island-headroom")
               for r in out["variants"]["ups_bridged"]["binding"])


def test_a_static_row_reports_its_dual_without_hours():
    """ups_bridged pickup against an extendable genset: Σ ls·p_nom ≥ block is
    one static row; its dual is the genset's capital cost per MW of block."""
    n = _hub(crit=1.0)
    _extendable_genset(n, "gx", p_nom_max=100.0)
    units = _units(bess=None, gensets={"gx": _genset(unit_mw=_a(50.0))})
    island = _island(units=units, k=0, scenarios=("ups_bridged",), blocks=[10.0],
                     sustained_h=1.0, bridge_s=1.0, **SLACK)
    out = island_study(n, island)
    rows = {r["row"]: r for r in out["variants"]["ups_bridged"]["binding"]}
    assert rows["Island-pickup"]["hours"] is None
    # ls 50 %: 0.5·p ≥ 10 → p = 20 at capital 1/MW, so the dual is 2.
    assert rows["Island-pickup"]["duals"] == pytest.approx([2.0], abs=TOL)
    assert out["cost_of_island_capability"]["ups_bridged"] == pytest.approx(20.0, abs=TOL)


def test_a_refused_variant_is_reported_and_has_no_cost():
    """seamless without a tagged import Link is refused; the study records
    the reason and keeps the other variant."""
    n = _net()
    island = _island(scenarios=("planned", "seamless"), **SLACK)
    out = island_study(n, island)
    assert out["variants"]["seamless"]["status"] == "refused"
    assert "grid_import" in out["variants"]["seamless"]["reason"]
    assert "seamless" not in out["cost_of_island_capability"]
    assert out["cost_of_island_capability"]["planned"] == pytest.approx(2000.0, abs=TOL)


def test_the_study_can_compare_scenarios_the_sidecar_does_not_ship():
    n = _hub(load=9.0, crit=1.0, gensets=[("g", 20.0)])
    island = _island(units=_units(gensets={"g": _genset()}), k=0, scenarios=("ups_bridged",),
                     blocks=[1.0], sustained_h=1.0, bridge_s=1.0, **SLACK)
    out = island_study(n, island, scenarios=("ups_bridged", "seamless"))
    assert out["cost_of_seamless"] == pytest.approx(1000.0, abs=TOL)


#: E5-31 made the gas gensets engines: 148.9523 instead of 165 EUR per MWh, and genset_new 2,446 EUR more per MW and
#: year (the pack's price, yearly share and life at 7 %). Every plan stays the same, so each new figure below is the
#: old one minus 16.0477 times the gensets' MWh plus 2,446 times the MW of genset_new:
#: baseline 61,311 MWh, 0 MW; ups_bridged 61,311 MWh, 36.667 MW; seamless 386,555 MWh, 8.498 MW.
BEFORE_AND_AFTER_THE_ENGINE = pytest.mark.parametrize("engine", [False, True], ids=["turbine", "engine"])


def _gensets_of(engine, monkeypatch):
    from tests.test_library_defaults_pack_gas_engine import before_the_engine

    if not engine:
        before_the_engine(monkeypatch, T)


@BEFORE_AND_AFTER_THE_ENGINE
def test_the_template_cost_of_island_capability(engine, monkeypatch):
    """The Data Center template ships ups_bridged. With no island rows it
    solves at 3.754e7 and buys no genset_new; with the ups_bridged rows it
    buys genset_new and the objective is 3.975e7 (I2b as built; its 3.882e7
    was the I2a rows alone, which is the planned variant). Re-pinned for IC S3
    seeds (owner 2026-10-13, Q2 a): genset_new is priced from defaults pack
    2026-10-13 (gas-genset), not the old literal; it was 3.981e7.
    With the gas engine: 3.6554e7 and 3.8853e7."""
    _gensets_of(engine, monkeypatch)
    baseline, ups_bridged = (3.6554e7, 3.8853e7) if engine else (3.754e7, 3.975e7)
    island = validate_island_config(T.ISLAND_CONFIG["eh_datacenter"])
    out = island_study(T.build_eh_datacenter(), island)
    v = out["variants"]
    assert v["baseline"]["objective"] == pytest.approx(baseline, rel=1e-3)
    assert v["ups_bridged"]["objective"] == pytest.approx(ups_bridged, rel=1e-3)
    assert out["cost_of_island_capability"]["ups_bridged"] == pytest.approx(
        v["ups_bridged"]["objective"] - v["baseline"]["objective"])
    assert "Island-rocof-block" in {r["row"] for r in v["ups_bridged"]["binding"]}


@pytest.mark.parametrize(
    ("engine", "nominal", "seamless"),
    [(False, True, 7.174e7), (False, False, 7.095e7), (True, True, 6.549e7), (True, False, 6.469e7)],
    ids=["before REAL-RATE-1", "real rate", "engine, before REAL-RATE-1", "engine, real rate"],
)
def test_the_template_cost_of_seamless_with_the_bess_cap_lifted(engine, nominal, seamless, monkeypatch):
    """seamless runs the site on its gensets: about 7.174e7 against 3.975e7 (7.128e7
    before the site's losses and the batteries' energy were held, E3-10)
    (6.87e7 against 3.981e7 before genset_new was pack-priced, IC S3 seeds). The batteries' yearly
    cost is all that REAL-RATE-1 changed: at 7 % the old figure stands.
    The gas engine: see BEFORE_AND_AFTER_THE_ENGINE."""
    from tests.test_energy_hub_template_staged import at_the_nominal_rate

    _gensets_of(engine, monkeypatch)
    n = T.build_eh_datacenter()
    if nominal:
        at_the_nominal_rate(n)
    n.storage_units.at["bess_new", "p_nom_max"] = 1e4
    island = validate_island_config(T.ISLAND_CONFIG["eh_datacenter"])
    out = island_study(n, island, scenarios=("ups_bridged", "seamless"))
    assert out["variants"]["seamless"]["objective"] == pytest.approx(seamless, rel=5e-3)
    assert out["cost_of_seamless"] == pytest.approx(seamless - (3.8853e7 if engine else 3.975e7), rel=1e-2)


def test_a_unit_commitment_solve_reports_its_binding_rows_as_not_available():
    """DC study chain 02 (GK A on #2310): with the CCGT on, the solve is mixed-integer and has no duals, so
    the binding rows read as not available, never as an empty list (none binding)."""
    from models.flex_archetypes import DataCentreLoadSpec
    from services.solver.island import BINDING_NOT_AVAILABLE

    island = validate_island_config(T.ISLAND_CONFIG["eh_datacenter"])
    spec = DataCentreLoadSpec.model_validate({**T.dc_load_preset("eh_datacenter"), "ccgt_candidate": True})
    out = island_study(T.build_eh_datacenter(load_spec=spec), island)
    v = out["variants"]["ups_bridged"]
    assert v["status"] == "ok"
    assert v["binding"] is None and v["binding_note"] == BINDING_NOT_AVAILABLE
    # The linear default keeps its rows (test_the_template_cost_of_island_capability).
    assert "binding_note" not in island_study(T.build_eh_datacenter(), island)["variants"]["ups_bridged"]


def test_the_report_says_not_available_rather_than_no_limit_reached():
    from services.campus_island_report import _binding
    from services.solver.island import BINDING_NOT_AVAILABLE

    study = {"variants": {"baseline": {"status": "ok", "binding": []},
                          "ups_bridged": {"status": "ok", "binding": None, "binding_note": BINDING_NOT_AVAILABLE}}}
    assert _binding(study)["rows"] == [["ups_bridged", BINDING_NOT_AVAILABLE, None, None]]
