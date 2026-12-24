"""
P11 — mc_certify stage (spec decisions 1–2, §4 amendment; plan P11).

Certifying fixtures run ≥ 168 h with every unit's MTTR (gas default 50 h)
inside the horizon — the MVP-B 4 h / 12 h fixtures are refused by design (Q2).
"""
from __future__ import annotations

import queue
import threading

import numpy as np
import pandas as pd
import pypsa
import pytest

from models.energy_hub import (
    AvailabilityTarget,
    default_off_grid_pack,
    default_strong_grid_pack,
    default_weak_flexible_pack,
)
from services.adequacy import archetypes as A
from services.adequacy import eh_study as S
from services.adequacy import mc as MC
from services.solver_service import SolverConfig

CERT_STAGES = ("apply_pack", "ens_solve", "mc_certify", "assemble")


def _cert_network(*, hours: int = 168, units: int = 4, unit_mw: float = 40.0,
                  load_mw: float = 100.0, tag: str = "role") -> pypsa.Network:
    """Hub (bus `hub`) behind one grid-import Link from `grid`.

    `units` local gas units (carrier default: EFORd 0.05, MTTR 50 h); a 300 MW
    `remote` gas plant on the far side — which the copper-plate MC must NOT
    count once the import boundary is applied.
    """
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    n.snapshot_weightings.loc[:, :] = 1.0
    n.add("Carrier", "gas")
    n.add("Carrier", "AC")
    n.add("Bus", "hub", carrier="AC")
    n.add("Bus", "grid", carrier="AC")
    n.add("Load", "hub_load", bus="hub", p_set=load_mw)
    for i in range(units):
        n.add("Generator", f"local{i}", bus="hub", carrier="gas",
              p_nom=unit_mw, marginal_cost=50.0)
    n.add("Generator", "remote", bus="grid", carrier="gas",
          p_nom=300.0, marginal_cost=10.0)
    n.add("Link", "import", bus0="grid", bus1="hub", p_nom=100.0,
          p_nom_max=100.0, efficiency=1.0, carrier="AC")
    n.links["eh_role"] = ""
    n.buses["eh_poc"] = False
    n.buses["eh_critical"] = False
    n.buses.at["hub", "eh_critical"] = True
    if tag == "role":
        n.links.at["import", "eh_role"] = "grid_import"
    elif tag == "poc":
        n.buses.at["grid", "eh_poc"] = True
    return n


def _pack(kind: str = "off_grid", *, target: float | None = 3.0,
          ens: float = 5000.0):
    factory = {"off_grid": default_off_grid_pack,
               "weak_flexible": default_weak_flexible_pack,
               "strong_grid": default_strong_grid_pack}[kind]
    return factory().model_copy(update={
        "availability": AvailabilityTarget(
            ens_cap_permyriad=ens, target_lole_h=target,
            certification_metric="mc_lole" if target is not None else "none"),
    })


def _run(n, pack, *, stages=CERT_STAGES, cfg=None, **kw):
    from services.pypsa_service import PyPSAService
    PyPSAService.set_network(n)
    kw.setdefault("stop_event", threading.Event())
    return S.run_eh_study(
        n, pack, cfg or SolverConfig(voll=5000.0),
        lock=PyPSAService.get_lock(), log_queue=queue.SimpleQueue(),
        stages=stages, **kw)


def _cert(report):
    return report.sections["certification"]


# ── fleet boundary (B1 / R1 / Q7) ───────────────────────────────────────────


@pytest.mark.live_solve
def test_off_grid_certifies_on_the_hub_side_only():
    n = _cert_network()
    report = _run(n, _pack())
    sec = _cert(report)
    assert sec.status == "ok", sec.note
    fb = sec.payload["fleet_boundary"]
    assert "remote" in fb["removed_generators"]
    assert fb["hub_buses"] == ["hub"]
    # Same LOLE as the network with the grid side deleted by hand.
    manual = _cert_network()
    manual.remove("Link", ["import"])
    manual.remove("Generator", ["remote"])
    manual.remove("Bus", ["grid"])
    inputs = MC.snapshot_inputs(manual)
    assert "remote" not in {u.name for u in inputs.units}
    # Drawn as the study draws, until its goal is decided (E4-32).
    from services.adequacy.enough_draws import draw_plan, study_seed

    ref = draw_plan(lambda inputs, _areas, **kw: MC.mc_adequacy(inputs, **kw),
                    inputs,
                    sec.payload["target_lole_h"] * sec.payload["horizon_years"],
                    first=S.DEFAULT_MC_DRAWS, seed=S.DEFAULT_MC_SEED,
                    seeded=study_seed)
    assert ref["n_samples"] == sec.payload["n_samples"]
    assert sec.payload["lole_h_per_horizon"] == pytest.approx(ref["lole_hours"])


@pytest.mark.live_solve
def test_eh_poc_tagging_establishes_the_same_boundary():
    report = _run(_cert_network(tag="poc"), _pack())
    fb = _cert(report).payload["fleet_boundary"]
    assert fb["rule"] == "eh_poc"
    assert fb["removed_buses"] == ["grid"]


@pytest.mark.live_solve
def test_carrier_only_selection_is_refused_with_a_tagging_instruction():
    report = _run(_cert_network(tag="none"), _pack())
    sec = _cert(report)
    assert sec.status == "not_established"
    assert "eh_role" in (sec.note or "") and "eh_poc" in (sec.note or "")
    assert report.certified is None


def test_every_component_holding_a_poc_bus_is_ambiguous():
    n = _cert_network(tag="poc")
    n.buses.at["hub", "eh_poc"] = True
    with pytest.raises(A.HubBoundaryError, match="ambiguous"):
        A.hub_boundary_copy(n, _pack())


def test_import_link_without_outage_data_is_excluded_from_the_mc_fleet():
    mc, info = A.hub_boundary_copy(_cert_network(), _pack("weak_flexible"))
    assert info["import_units"] == []
    assert info["excluded_import_links"][0]["link"] == "import"
    assert "decision 6" in info["excluded_import_links"][0]["reason"]
    assert not any(str(g).startswith(A.IMPORT_UNIT_PREFIX)
                   for g in mc.generators.index)


def test_import_link_with_outage_data_enters_as_one_two_state_unit():
    n = _cert_network()
    n.links["outage_rate_value"] = float("nan")
    n.links["mttr_hours"] = float("nan")
    n.links.at["import", "outage_rate_value"] = 0.02
    n.links.at["import", "mttr_hours"] = 10.0
    pack = _pack("weak_flexible")
    undo = A.apply_archetype_pack(n, pack)          # import capped at 50 MW
    try:
        mc, info = A.hub_boundary_copy(n, pack)
    finally:
        undo()
    (unit,) = info["import_units"]
    assert unit["capacity_mw"] == pytest.approx(50.0)
    assert unit["bus"] == "hub"
    names = {u.name for u in MC.snapshot_inputs(mc).units}
    assert f"{A.IMPORT_UNIT_PREFIX}import" in names
    assert "remote" not in names


def test_off_grid_closed_import_never_enters_even_with_outage_data():
    n = _cert_network()
    n.links["outage_rate_value"] = 0.02
    n.links["mttr_hours"] = 10.0
    pack = _pack("off_grid")
    undo = A.apply_archetype_pack(n, pack)
    try:
        _, info = A.hub_boundary_copy(n, pack)
    finally:
        undo()
    assert info["import_units"] == []
    assert "closed" in info["excluded_import_links"][0]["reason"]


# ── verdict (Q1) and decision 2 ─────────────────────────────────────────────


@pytest.mark.live_solve
def test_lole_failure_fails_certification_even_when_ens_is_met():
    # 4 × 40 MW gas for 100 MW: two outages already short → LOLE ≫ 3 h/yr.
    report = _run(_cert_network(units=4), _pack(target=3.0))
    assert report.completeness["target"] == "ok"            # ENS met
    sec = _cert(report)
    assert sec.status == "ok"
    assert sec.payload["verdict"] == "fail"
    assert sec.payload["lole_ci"][0] > sec.payload["target_lole_h_per_horizon"]
    assert report.certified is False
    assert report.mc_lole_h == pytest.approx(
        sec.payload["lole_h_per_horizon"] / sec.payload["horizon_years"])


@pytest.mark.live_solve
def test_a_comfortable_fleet_passes_with_ci_under_the_target():
    report = _run(_cert_network(units=8), _pack(target=3.0))
    sec = _cert(report)
    assert sec.payload["verdict"] == "pass", sec.payload
    assert sec.payload["confident"] is True
    assert report.certified is True


@pytest.mark.live_solve
def test_a_target_below_the_resolution_floor_is_inconclusive():
    report = _run(_cert_network(units=8), _pack(target=1e-9))
    sec = _cert(report)
    assert sec.payload["verdict"] == "inconclusive"
    # No longer called too small a goal: the draws that would decide it (E4-32).
    assert "too few draws" in (sec.note or "")
    assert report.certified is False


@pytest.mark.live_solve
def test_no_lole_target_reports_lole_without_a_verdict():
    pack = _pack(target=None)
    report = _run(_cert_network(), pack)
    sec = _cert(report)
    assert sec.status == "ok"
    assert sec.payload["verdict"] is None
    assert report.certified is None
    assert report.mc_lole_h is not None


# ── time basis (Q2) ─────────────────────────────────────────────────────────


@pytest.mark.live_solve
def test_a_horizon_shorter_than_the_largest_mttr_is_refused():
    report = _run(_cert_network(hours=12), _pack())
    sec = _cert(report)
    assert sec.status == "not_established"
    assert "MTTR" in (sec.note or "")
    assert report.certified is None and report.mc_lole_h is None


@pytest.mark.live_solve
def test_a_repair_longer_than_the_modelled_week_is_noted_not_refused():
    """A week that stands for the year passes the check above on its weights; its repairs are still cut off."""
    n = _cert_network()
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = 8760 / 168
    p = _cert(_run(n, _pack())).payload
    assert "repair_note" not in p
    n = _cert_network()
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = 8760 / 168
    n.generators["mttr_hours"] = 1000.0
    n.generators["outage_rate_value"] = 0.05
    sec = _cert(_run(n, _pack()))
    assert sec.status == "ok"
    assert "1,000 h) is longer than the 168 h modelled" in sec.payload["repair_note"]
    from services.reports.evidence import _t_certification
    assert "1,000 h" in str(_t_certification(sec.payload))


def test_a_long_repair_beside_a_battery_is_right_on_average_too():
    """E4-35: the battery enters the week as the week before left it."""
    n = _cert_network()
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = 8760 / 168
    n.generators["mttr_hours"] = 1000.0
    n.generators["outage_rate_value"] = 0.05
    n.add("StorageUnit", "bat", bus=n.generators.bus.iloc[0], p_nom=1.0, max_hours=2.0)
    payload = _cert(_run(n, _pack())).payload
    assert payload["repair_note"].endswith("The yearly hours stay right on average.")
    assert payload["run_up"]["repeats"] >= 5 * 1000 / 168


def test_the_repair_note_goes_by_the_hours_modelled_at_a_time():
    from types import SimpleNamespace
    inputs = SimpleNamespace(residual=np.zeros(336), step_h=None, periods=(("a", 0, 168), ("b", 168, 336)))
    assert S.repair_note(inputs, 168.0) is None
    assert "right on average" in S.repair_note(inputs, 169.0)  # one period, not both
    inputs.step_h = np.full(336, 3.0)
    assert S.repair_note(inputs, 504.0) is None and S.repair_note(inputs, 505.0)
    inputs.periods, inputs.step_h = (), None  # one block over the whole horizon, as the simulation reads it
    assert S.repair_note(inputs, 336.0) is None and S.repair_note(inputs, 337.0)
    inputs.residual = np.zeros(8760)  # a year starts with full batteries
    assert "on average" not in S.repair_note(inputs, 9000.0)
