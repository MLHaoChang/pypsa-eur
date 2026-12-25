"""DC study chain 02: the committable CCGT candidate in the defaults pack and both DC templates
(owner decision DC-CHAIN-D4; GK A plan C3-C5)."""

from __future__ import annotations


import pandas as pd
import pypsa
import pytest

from project_templates import eh_templates as T
from services import co2_override, fuel_curve
from services.solver import process_uc as U
from services.solver_service import SolverConfig


GAS_CO2 = 0.20  # the template's gas carrier, t CO2 per MWh of fuel


def _on(tid):
    """The template with the CCGT offered: it is off by default (GK A on #2310)."""
    from models.flex_archetypes import DataCentreLoadSpec

    spec = {**T.dc_load_preset(tid), "ccgt_candidate": True}
    return T.BUILDERS[tid](load_spec=DataCentreLoadSpec.model_validate(spec))


def _run_sim(n):
    import queue
    import threading

    from services.pypsa_service import PyPSAService
    from services.solver_service import run_simulation

    PyPSAService.set_network(n)
    status, cond = run_simulation(
        SolverConfig(),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: None,
    )
    assert status in ("ok", "optimal"), cond
    return n


def test_pack_rows_carry_the_dea_and_technology_data_values():
    from services.library.defaults_pack.loader import load_defaults_pack

    pack = load_defaults_pack(T.TEMPLATE_PACK_VERSION)
    v = {
        p: pack.value(f"ccgt.investment.{p}")
        for p in (
            "overnight",
            "fom_share",
            "lifetime",
            "efficiency",
            "vom",
            "min_load",
            "efficiency_min_load",
            "start_time_hot",
            "start_time_warm",
            "start_time_cold",
            "ramp",
            "start_cost",
        )
    }
    assert (
        v["overnight"].value == pytest.approx(1108716.6)
        and v["overnight"].currency_year == 2025
    )
    assert v["vom"].value == pytest.approx(5.6104) and v["vom"].currency == "EUR"
    assert (
        v["min_load"].value,
        v["start_time_warm"].value,
        v["start_time_cold"].value,
        v["ramp"].value,
    ) == pytest.approx((0.40, 1.0, 2.5, 0.15))
    assert {k for k, r in v.items() if r.illustrative} == {
        "efficiency_min_load",
        "start_time_hot",
        "start_cost",
    }
    assert v["start_cost"].currency_year == 2025


def test_the_candidate_is_committable_modular_and_extendable():
    n = _on("eh_datacenter")
    g = n.generators.loc["ccgt_new"]
    assert bool(g.committable) and bool(g.p_nom_extendable)
    assert g.p_nom_mod == g.p_nom_max == T.CCGT_UNIT_MW == 20.0
    assert g.p_min_pu == pytest.approx(0.40)
    assert g.start_up_cost == pytest.approx(
        60.0 * 20.0
    )  # EUR/MW per start x the module
    assert g.up_time_before == 0  # never on before it is built
    assert g.overnight_cost == pytest.approx(1108716.6)
    staged = _on("eh_datacenter_staged")
    assert sorted(x for x in staged.generators.index if x.startswith("ccgt")) == [
        "ccgt_new_2027",
        "ccgt_new_2030",
        "ccgt_new_2035",
    ]
    assert "ccgt_new" not in staged.generators.index


def test_the_candidate_is_off_unless_the_toggle_is_true():
    from models.flex_archetypes import DataCentreLoadSpec

    for tid in ("eh_datacenter", "eh_datacenter_staged"):
        raw = dict(T.dc_load_preset(tid))
        assert not any(
            x.startswith("ccgt") for x in T.BUILDERS[tid]().generators.index
        ), tid
        for flag in (None, False):
            spec = DataCentreLoadSpec.model_validate({**raw, "ccgt_candidate": flag})
            off = T.BUILDERS[tid](load_spec=spec)
            assert not any(x.startswith("ccgt") for x in off.generators.index), (
                tid,
                flag,
            )
        assert any(x.startswith("ccgt_new") for x in _on(tid).generators.index), tid
        # Its assumed ledger rows come with it, and only with it.
        on_spec = DataCentreLoadSpec.model_validate({**raw, "ccgt_candidate": True})
        assert any(
            "ccgt" in str(r.get("entity", ""))
            for r in T.template_meta(tid, load_spec=on_spec)["ledger"]
        ), tid
        assert not any(
            "ccgt" in str(r.get("entity", "")) for r in T.template_meta(tid)["ledger"]
        ), tid
        # Unset, the stored spec dumps as before the toggle existed.
        assert "ccgt_candidate" not in DataCentreLoadSpec.model_validate(
            raw
        ).model_dump(mode="json")


def test_the_unit_can_start_at_one_hour_snapshots():
    # GK A C4: no start or ramp limit is set (`_add_ccgt`), so nothing stops a start from 0 to its minimum load.
    g = _on("eh_datacenter").generators.loc["ccgt_new"]
    for col in (
        "ramp_limit_up",
        "ramp_limit_down",
        "ramp_limit_start_up",
        "ramp_limit_shut_down",
    ):
        assert pd.isna(g.get(col)), col
    assert (
        60.0 * T._ccgt_row("ramp") >= 1.0
    )  # 15 %/min reaches full load within the hour
    assert T._ccgt_row("start_time_hot") < 1.0  # a hot start ends inside the snapshot


def test_two_segment_heat_rate_and_co2_follow_the_efficiency():
    no_load, slope = T.ccgt_heat_rate()
    assert (no_load, slope) == pytest.approx((0.183908, 1.540230), abs=1e-6)
    size = T.CCGT_UNIT_MW
    n = _on("eh_datacenter")
    g = n.generators.loc["ccgt_new"]
    per_mwh = co2_override.flat_t_per_mwh(g, GAS_CO2)

    def t_per_mwh_el(load_pu):
        return (per_mwh * load_pu * size + GAS_CO2 * fuel_curve.no_load_fuel(g)) / (
            load_pu * size
        )

    assert t_per_mwh_el(1.0) == pytest.approx(
        GAS_CO2 / 0.58
    )  # full load: co2 / efficiency
    assert t_per_mwh_el(0.4) == pytest.approx(
        GAS_CO2 / 0.50
    )  # min load: co2 / part-load efficiency
    # The slope's gas plus the pack's variable O&M: 1.54023 x 67.65 + 5.6104.
    assert g.marginal_cost == pytest.approx(slope * T.ccgt_fuel_price() + 5.6104)
    assert g.marginal_cost == pytest.approx(109.807, abs=1e-3)
    assert g.stand_by_cost == pytest.approx(no_load * size * T.ccgt_fuel_price())


def test_no_load_fuel_counts_the_modules_on():
    # GK A C5: two modules on burn twice one module's no-load fuel.
    n = pypsa.Network()
    n.set_snapshots(range(3))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=[20.0, 10.0, 20.0])
    n.add(
        "Generator",
        "g",
        bus="b",
        p_nom_extendable=True,
        p_nom_mod=10.0,
        p_nom_max=20.0,
        committable=True,
        p_min_pu=0.5,
        up_time_before=0,
        capital_cost=1.0,
        fuel_curve_slope=2.0,
        fuel_curve_no_load=0.3,
        fuel_price=10.0,
    )
    assert fuel_curve.check(n.generators.loc["g"]) is None
    fuel_curve.apply(n, stamp=False)
    assert n.generators.at["g", "stand_by_cost"] == pytest.approx(0.3 * 10.0 * 10.0)
    n.optimize(solver_name="highs", solver_options={"output_flag": False})
    status = n.generators_t.status["g"].round().tolist()
    assert status == [2.0, 1.0, 2.0]
    assert fuel_curve.no_load_fuel_t(n)["g"].tolist() == pytest.approx([6.0, 3.0, 6.0])


def test_an_extendable_curve_without_a_module_is_still_refused():
    row = pd.Series(
        {
            "committable": True,
            "p_nom_extendable": True,
            "p_nom_mod": 0.0,
            "fuel_curve_slope": 2.0,
            "fuel_curve_no_load": 0.3,
            "fuel_price": 10.0,
        }
    )
    assert "module size" in fuel_curve.check(row)


@pytest.mark.parametrize(("fuel_price", "built"), [(10.0, 20.0), (None, 0.0)])
def test_the_template_builds_the_ccgt_when_gas_is_cheap(fuel_price, built):
    n = _on("eh_datacenter")
    if fuel_price is not None:
        n.generators.at["ccgt_new", fuel_curve.PRICE] = fuel_price
    _run_sim(n)
    assert n.generators.at["ccgt_new", "p_nom_opt"] == pytest.approx(built, abs=1e-6)
    if not built:
        return
    p = n.generators_t.p["ccgt_new"]
    on = n.generators_t.status["ccgt_new"].round()
    # Minimum stable load is active: never below 0.40 x 20 MW while on, and nothing while off.
    assert (p[on > 0] >= 0.40 * 20.0 - 1e-6).all() and (p[on == 0] <= 1e-6).all()
    # The start cost is active: a start is priced at the week's weight (52.14), as the objective priced it.
    starts = n.generators_t.start_up["ccgt_new"]
    assert (
        round(float(starts.sum())) >= 1
    )  # the MIP returns 0.9999999999999998 for one start
    assert U.priced_start_cost(
        n, "Generator", "ccgt_new", "start_up_cost", starts
    ) == pytest.approx(1200.0 * T.WEIGHT * float(starts.sum()))


def test_a_sizing_loop_round_carries_the_start_cost_weighting():
    # GK A C3: the loop builds its LP from build_lp_chain, so its objective weights a start.
    from services.adequacy.sizing_loop_runner import _prepare

    n = pypsa.Network()
    n.set_snapshots([0, 1])
    n.snapshot_weightings.loc[:, "objective"] = [1.0, 3.0]
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=[0.0, 10.0])
    n.add(
        "Generator",
        "g",
        bus="b",
        p_nom=10.0,
        marginal_cost=1.0,
        committable=True,
        p_min_pu=1.0,
        up_time_before=0,
        start_up_cost=100.0,
    )
    kw = _prepare(n, SolverConfig(), [])
    n.optimize(
        solver_name="highs",
        include_objective_constant=False,
        solver_options={"output_flag": False},
        **kw,
    )
    assert float(n.objective) == pytest.approx(330.0)


def test_module_size_needs_commitment_and_a_positive_size():
    curve = {"fuel_curve_slope": 2.0, "fuel_curve_no_load": 0.3, "fuel_price": 10.0}
    fixed = pd.Series(
        {
            "committable": True,
            "p_nom_extendable": False,
            "p_nom": 10.0,
            "p_nom_mod": 0.0,
            **curve,
        }
    )
    assert fuel_curve.check(fixed) is None
    assert fuel_curve.committed_size(fixed) == 10.0
    assert fuel_curve.derived_costs(fixed)["stand_by_cost"] == pytest.approx(
        0.3 * 10.0 * 10.0
    )
    free = pd.Series({"committable": False, "p_nom": 10.0, "p_nom_mod": 5.0})
    assert fuel_curve.committed_size(free) == 10.0  # no commitment: no module count
    assert (
        fuel_curve.committed_size(pd.Series({"committable": True, "p_nom_mod": 5.0}))
        == 5.0
    )
    assert fuel_curve.committed_size(pd.Series({"committable": True})) == 0.0


def test_run_hours_say_the_module_size():
    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=[20.0, 10.0])
    n.add(
        "Generator",
        "g",
        bus="b",
        p_nom_extendable=True,
        p_nom_mod=10.0,
        p_nom_max=20.0,
        committable=True,
        up_time_before=0,
        capital_cost=1.0,
        om_cost_per_run_hour=7.0,
    )
    fuel_curve.apply(n, stamp=False)
    n.optimize(solver_name="highs", solver_options={"output_flag": False})
    (row,) = fuel_curve.run_hours(n)
    assert row["module_mw"] == 10.0 and row["hours_run"] == pytest.approx(
        3.0
    )  # module-hours
    assert row["om_cost_eur"] == pytest.approx(21.0)


def test_a_zero_module_size_is_no_module():
    assert (
        fuel_curve.module_size(pd.Series({"committable": True, "p_nom_mod": 0.0}))
        is None
    )
    assert (
        fuel_curve.module_size(
            pd.Series({"committable": True, "p_nom_mod": float("nan")})
        )
        is None
    )


@pytest.mark.parametrize(
    ("p_nom_mod", "committable", "refused"),
    [
        (
            0.0,
            True,
            True,
        ),  # continuous build + commitment: u·p_nom is bilinear, refused with its reason
        (20.0, True, False),  # whole modules: exact in PyPSA 1.1.2
        (20.0, False, False),  # no commitment: nothing to refuse
    ],
)
def test_committable_extendable_needs_a_module_size(p_nom_mod, committable, refused):
    from services.validation_service import _check_lopf

    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=[5.0, 5.0])
    n.add(
        "Generator",
        "g",
        bus="b",
        p_nom_extendable=True,
        p_nom_max=20.0,
        p_nom_mod=p_nom_mod,
        committable=committable,
        capital_cost=1.0,
    )
    hits = [
        i
        for i in _check_lopf(n, SolverConfig())
        if i.code == "gen_committable_extendable"
    ]
    assert bool(hits) is refused
    if refused:
        assert hits[0].name == "g" and "module size (p_nom_mod)" in hits[0].message


def test_unit_commitment_results_price_a_start_at_the_week_weight():
    from services.results.unit_commitment import compute_unit_commitment

    n = pypsa.Network()
    n.set_snapshots(range(2))
    for col in ("objective", "generators"):
        n.snapshot_weightings[col] = [1.0, 3.0]
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=[0.0, 10.0])
    n.add(
        "Generator",
        "g",
        bus="b",
        p_nom=10.0,
        marginal_cost=1.0,
        committable=True,
        p_min_pu=1.0,
        up_time_before=0,
        start_up_cost=100.0,
    )
    n.optimize(
        solver_name="highs",
        extra_functionality=U.wrap_start_cost_weighting(n, None),
        solver_options={"output_flag": False},
    )
    out = compute_unit_commitment(
        n,
        None,
        None,
        result_df=lambda net, comp, attr, kind: getattr(getattr(net, comp), attr),
    )
    (row,) = out["generators"]
    assert row["n_starts"] == 1 and row["total_uc_cost_eur"] == pytest.approx(300.0)


@pytest.mark.parametrize(
    "tid, master",
    [
        ("eh_datacenter", "ec2b9df7e5b11324"),
        ("eh_datacenter_staged", "96c84cd37259fae3"),
    ],
)
def test_the_default_build_is_masters_apart_from_the_pack_stamp(
    tid, master, monkeypatch
):
    """GK A on #2310, condition 5: with the CCGT off by default, both DC templates build master's network
    (every component's frames and time series and the weightings, digest taken on master 6c3bbedb) apart
    from the pack stamp, the DC chain 04 battery roles and smoothing unit (digests re-pinned for those) and the
    batteries' yearly cost at the real rate (REAL-RATE-1: at the nominal rate the digests are master's).
    Only the provenance stamps move, to the 2026-12-03 pack. E5-31 moved the gas gensets alone: the digests hold with
    them set back."""
    import json

    from tests._outage_data_before import with_former_outage_data
    from tests.test_energy_hub_template_staged import (
        _digest,
        _without_technology,
        at_the_nominal_rate,
        before_the_smoothing_mark,
    )
    from tests.test_library_defaults_pack_gas_engine import before_the_engine

    before_the_engine(monkeypatch)
    n = before_the_smoothing_mark(T.BUILDERS[tid]())
    # DC 21 M1: without the `eh_technology` label, master's digest.
    assert (
        _digest(_without_technology(with_former_outage_data(at_the_nominal_rate(n))))
        == master
    )
    stamps = {
        e["source"].split("#")[0]
        for comp in n.meta["asset_params"].values()
        for fields in comp.values()
        for e in fields.values()
    }
    assert (
        f"generic_defaults@{T.TEMPLATE_PACK_VERSION}" in stamps
        and "2026-10-26" not in json.dumps(sorted(stamps))
    )


def test_linearised_uc_with_the_ccgt_on_is_refused_by_name(monkeypatch):
    # GK A on #2310: our guard, not PyPSA's "cannot be used with modular committable components".
    import queue
    import threading

    from services.pypsa_service import PyPSAService
    from services.solver_service import run_simulation

    n = _on("eh_datacenter")
    with pytest.raises(U.LinearisedModularRefusal, match="Generator:ccgt_new") as e:
        U.refuse_linearised_modular(n, {"linearized_unit_commitment": True})
    assert "linearized_unit_commitment=True" in str(
        e.value
    ) and "CCGT candidate off" in str(e.value)
    U.refuse_linearised_modular(n, {})  # no linearised UC: nothing to refuse
    U.refuse_linearised_modular(
        T.BUILDERS["eh_datacenter"](), {"linearized_unit_commitment": True}
    )

    # The solve path refuses before the LP: the process units' planning UC asks for linearised UC here.
    monkeypatch.setattr(
        U, "planning_uc_kwargs", lambda _n, _cfg: {"linearized_unit_commitment": True}
    )
    q: queue.SimpleQueue = queue.SimpleQueue()
    PyPSAService.set_network(n)
    status, _ = run_simulation(
        SolverConfig(),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        q,
        state_update=lambda **kw: None,
    )
    logs = []
    while not q.empty():
        logs.append(str(q.get_nowait()))
    assert status == "error"
    assert any("Linearised unit commitment" in m and "ccgt_new" in m for m in logs), (
        logs[-3:]
    )
    assert not any("cannot be used with modular committable" in m for m in logs)
    # GK A N2: logged as a refusal, not a failure with a traceback.
    assert any(
        m.startswith("[PHASE] Refused: Linearised unit commitment") for m in logs
    ), logs[-3:]
    assert not any("Traceback" in m for m in logs)


def _island_linearised():
    """The DC template's island sidecar with the linearised UC on (GK A G1 on #2310)."""
    from services.adequacy import island_config as IC

    island = IC.validate(T.ISLAND_CONFIG["eh_datacenter"])
    island["requirements"]["linearised_uc"] = True
    return island


def _never_solve(*_a, **_kw):
    raise AssertionError("the refusal comes before the solve")


def test_the_island_linearised_uc_refuses_the_ccgt_by_name():
    from services.solver import island as I

    n = _on("eh_datacenter")
    p_min = n.generators["p_min_pu"].copy()
    committable = n.generators["committable"].copy()
    with pytest.raises(
        I.IslandLinearisedModularRefusal, match="Generator:ccgt_new"
    ) as e:
        with I.linearised_uc(n, _island_linearised()):
            pass
    assert isinstance(e.value, I.IslandRefusal) and isinstance(
        e.value, U.LinearisedModularRefusal
    )
    # The gensets it committed for the solve are restored.
    pd.testing.assert_series_equal(n.generators["p_min_pu"], p_min)
    pd.testing.assert_series_equal(n.generators["committable"], committable)
    # Without the CCGT the island's linearised UC runs as before.
    with I.linearised_uc(T.BUILDERS["eh_datacenter"](), _island_linearised()) as kw:
        assert kw == {"linearized_unit_commitment": True}


def test_the_campus_island_study_records_the_refusal_in_our_words():
    from services.solver import island as I

    out = I.island_study(
        _on("eh_datacenter"),
        _island_linearised(),
        solve=lambda n, ef, **kw: (
            _never_solve() if ef is not None else ("warning", "skipped")
        ),
    )
    (sc,) = _island_linearised()["requirements"]["scenarios"]
    v = out["variants"][sc]
    assert v["status"] == "refused" and v["objective"] is None
    assert (
        "Linearised unit commitment" in v["reason"]
        and "Generator:ccgt_new" in v["reason"]
    )


def test_the_island_survival_check_is_not_evaluated_in_our_words(monkeypatch):
    from services.adequacy import island_survival as S

    monkeypatch.setattr(S, "_solved", lambda _n: True)
    monkeypatch.setattr(S, "fix_design", lambda _c: [])
    out = S.survival(_on("eh_datacenter"), _island_linearised(), solve=_never_solve)
    assert out["state"] == S.NOT_EVALUATED
    assert out["reason"].startswith(
        "the island rows could not be built: Linearised unit commitment"
    )
    assert "Generator:ccgt_new" in out["reason"]


def test_run_simulation_refuses_the_island_linearised_uc_with_the_ccgt(monkeypatch):
    # GK A G2: the plan's island path; the refusal is the island's own, raised in _island_solve_uc.
    import queue
    import threading

    from services.pypsa_service import PyPSAService
    from services.solver import island as I
    from services.solver_service import run_simulation

    monkeypatch.setattr(I, "load_project_island", _island_linearised)
    n = _on("eh_datacenter")
    q: queue.SimpleQueue = queue.SimpleQueue()
    PyPSAService.set_network(n)
    status, cond = run_simulation(
        SolverConfig(island_constraints=True),
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        q,
        state_update=lambda **kw: None,
    )
    logs = []
    while not q.empty():
        logs.append(str(q.get_nowait()))
    assert status == "error" and cond.startswith(
        "island_refused: Linearised unit commitment"
    ), cond
    assert any(
        m.startswith("[PHASE] Refused: Linearised unit commitment") for m in logs
    ), logs[-3:]
    assert not any(
        "cannot be used with modular committable" in m or "Traceback" in m for m in logs
    )


def test_the_staged_ccgt_degradation_entries_ship_only_with_the_toggle(tmp_path):
    # GK A N1 on #2310: the default staged settings are master's; the toggle adds one entry per stage.
    import json

    from models.flex_archetypes import DataCentreLoadSpec

    tid = "eh_datacenter_staged"
    on = DataCentreLoadSpec.model_validate(
        {**T.dc_load_preset(tid), "ccgt_candidate": True}
    )
    T.write_sidecars(tmp_path / "off", tid)
    T.write_sidecars(tmp_path / "on", tid, load_spec=on)
    off_cfg = json.loads((tmp_path / "off" / T.SOLVER_FILE).read_text())
    on_cfg = json.loads((tmp_path / "on" / T.SOLVER_FILE).read_text())
    assert off_cfg == T.solver_config(tid)
    assert not any(
        k.startswith("ccgt_new") for k in off_cfg["finance"]["degradation_by_asset"]
    )
    stages = {f"ccgt_new_{y}" for y in T.NATIVE_PLANNING[tid].years}
    built = set(_on(tid).generators.index)
    assert stages <= built
    for block in (
        on_cfg["finance"]["degradation_by_asset"],
        on_cfg["finance_assumed"]["degradation_by_asset"]["value"],
    ):
        assert {k: block[k] for k in stages} == dict.fromkeys(stages, 0.0)
