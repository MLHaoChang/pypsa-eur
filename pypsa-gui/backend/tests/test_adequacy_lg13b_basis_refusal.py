"""LG-13b: an outage basis outside FOR / EFORd / unset is REFUSED by name.

Typed input already refuses it (the ``OutageBasis`` schema, LG-13-02). A
network loaded from a file bypasses the schema; there the basis used to be
kept as a string and read as FOR, so an EAF/EUOF-type value (planned and
maintenance outage included) entered the MC and the COPT as a FORCED rate,
next to the planned-outage windows that count the same outage again.

One owner: ``occurrence.basis_refusal`` / ``refuse_bases``. Each consumer's
catching site has a fail-closed test here (GK A (62) B3): the four engines
raise ``OutageBasisError`` (an ``OutageRateError``, so every route's 422
mapping carries it), the critical-feeder rows take the feeder as out, and
the reserve margin leaves the asset unpriceable — each naming the asset and
the basis.
"""
from __future__ import annotations

import typing

import numpy as np
import pandas as pd
import pypsa
import pytest

from models import schemas as S
from services.adequacy import copt as C
from services.adequacy import mc as MC
from services.adequacy.critical_feeders import NO_OUTAGE_DATA, critical_feeder_rows
from services.adequacy.link_supply import sampled_fleet
from services.adequacy.occurrence import (
    VALID_BASES,
    OutageBasisError,
    OutageRateError,
    basis_refusal,
    resolve_outage_params,
    validate_outage_params,
)
from services.solver_service import SolverConfig, reserve_margin_facts
from tests.test_adequacy_link_supply import _fuel_cell
from tests.test_adequacy_link_supply import _net as _hub
from tests.test_energy_hub_critical_feeder import _hub_with_one_critical_feeder

REFUSED = ["EAF", "EUOF", "EFOR"]


def _gen_net(basis: object = "EFORd") -> pypsa.Network:
    """One good unit and one whose basis is written straight to the frame —
    the netCDF / PyPSA-Eur path the schemas never see."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=8, freq="h"))
    n.add("Bus", "b", carrier="AC")
    n.add("Carrier", "gas")
    n.add("Generator", "good", bus="b", carrier="gas", p_nom=100.0,
          marginal_cost=10.0, outage_rate_value=0.1, outage_rate_basis="EFORd",
          mttr_hours=24.0)
    n.add("Generator", "imported", bus="b", carrier="gas", p_nom=100.0,
          marginal_cost=12.0, outage_rate_value=0.08, mttr_hours=24.0)
    n.generators.at["imported", "outage_rate_basis"] = basis
    n.add("Load", "l", bus="b", p_set=150.0)
    return n


def _named(msg: str, asset: str, basis: str) -> None:
    assert asset in msg and f"'{basis}'" in msg, msg
    assert "[0, 1)" not in msg, msg      # not the rate-range refusal


# ── the rule and its one list ─────────────────────────────────────────────

def test_the_schema_literal_is_the_one_list():
    """B1: the typed schema refuses exactly what the engines refuse."""
    lit = typing.get_args(S.OutageBasis)[0]
    assert set(typing.get_args(lit)) - {None} == set(VALID_BASES)


@pytest.mark.parametrize("basis", REFUSED)
def test_basis_refusal_names_the_basis(basis):
    row = resolve_outage_params(_gen_net(basis), "generators").loc["imported"]
    assert basis_refusal(row) == f"basis '{basis}'"


@pytest.mark.parametrize("basis", ["FOR", "EFORd", None, float("nan"), "", " "])
def test_valid_and_unset_bases_resolve_as_today(basis):
    p = resolve_outage_params(_gen_net(basis), "generators")
    assert p.at["imported", "basis"] == (basis if basis in VALID_BASES else "FOR")
    assert basis_refusal(p.loc["imported"]) is None


def test_a_missing_row_is_never_refused():
    p = resolve_outage_params(_gen_net("EAF"), "generators")
    row = p.loc["imported"].copy()
    row["source"] = "missing"
    assert basis_refusal(row) is None


@pytest.mark.parametrize("basis", REFUSED)
def test_preflight_says_refused_not_assumed(basis):
    msgs = validate_outage_params(
        resolve_outage_params(_gen_net(basis), "generators"))
    (m,) = [m for m in msgs if "imported" in m]
    assert f"'{basis}'" in m and "refused" in m and "assuming FOR" not in m


# ── engines: raise, naming asset and basis ────────────────────────────────

@pytest.mark.parametrize("basis", REFUSED)
def test_copt_walk_refuses(basis):
    with pytest.raises(OutageBasisError) as ei:
        C.fleet_and_residual(_gen_net(basis))
    assert isinstance(ei.value, OutageRateError)
    _named(str(ei.value), "imported", basis)
    assert "good" not in str(ei.value).split(":", 1)[-1]


@pytest.mark.parametrize("basis", REFUSED)
def test_mc_generators_refuse(basis):
    with pytest.raises(OutageBasisError) as ei:
        MC.snapshot_inputs(_gen_net(basis))
    _named(str(ei.value), "imported", basis)


@pytest.mark.parametrize("basis", REFUSED)
def test_mc_storage_refuses(basis):
    n = _gen_net("EFORd")
    n.add("Carrier", "battery")
    n.add("StorageUnit", "bat", bus="b", carrier="battery", p_nom=20.0,
          max_hours=2.0, marginal_cost=1.0, outage_rate_value=0.1,
          mttr_hours=12.0)
    n.storage_units.at["bat", "outage_rate_basis"] = basis
    with pytest.raises(OutageBasisError) as ei:
        MC.snapshot_inputs(n)
    _named(str(ei.value), "bat", basis)


@pytest.mark.parametrize("basis", REFUSED)
def test_eh_stages_import_link_refuses(basis):
    n = _hub()
    n.links.at["grid_import", "outage_rate_basis"] = basis
    with pytest.raises(OutageBasisError) as ei:
        sampled_fleet(n)
    _named(str(ei.value), "grid_import", basis)
    assert "import Link" in str(ei.value)


@pytest.mark.parametrize("basis", REFUSED)
def test_link_supply_firm_link_refuses(basis):
    n = _fuel_cell(_hub(), data=(0.05, 24.0))
    n.links.at["fuel_cell", "outage_rate_basis"] = basis
    with pytest.raises(OutageBasisError) as ei:
        sampled_fleet(n)
    _named(str(ei.value), "fuel_cell", basis)
    assert "firm Link" in str(ei.value)


def test_copt_route_answers_422_naming_asset_and_basis(client, install_network):
    install_network(_gen_net("EAF"))
    r = client.get("/api/results/copt")
    assert r.status_code == 422, r.text
    _named(r.json()["detail"], "imported", "EAF")


# ── critical feeders: taken as out, the reason names the basis ────────────

@pytest.mark.parametrize("basis", REFUSED)
def test_critical_feeder_is_not_read(basis):
    n = _hub_with_one_critical_feeder()
    n.links["outage_rate_basis"] = ""
    n.links.at["crit_feeder", "outage_rate_basis"] = basis
    (r,) = critical_feeder_rows(n, hub_buses=["island", "crit"],
                                import_links=["import_poc"])
    assert r["model"] == NO_OUTAGE_DATA and r["q"] is None
    assert r["pocket_unavailability"] == 1.0
    _named(r["reason"], "", basis)


def test_critical_feeder_with_a_valid_basis_is_read():
    n = _hub_with_one_critical_feeder()
    n.links["outage_rate_basis"] = ""
    n.links.at["crit_feeder", "outage_rate_basis"] = "FOR"
    (r,) = critical_feeder_rows(n, hub_buses=["island", "crit"],
                                import_links=["import_poc"])
    assert r["model"] != NO_OUTAGE_DATA and r["q"] == 0.01


# ── reserve margin: unpriceable, the message names asset and basis ────────

@pytest.mark.parametrize("basis", REFUSED)
def test_margin_leaves_the_generator_unpriceable(basis):
    said: list[str] = []
    facts = reserve_margin_facts(_gen_net(basis), SolverConfig(reserve_margin=0.2),
                                 emit=said.append)
    assert "imported" in facts["unpriceable"]
    assert "imported" not in {r["name"] for r in facts["stash"]["assets"]}
    (m,) = said
    assert "imported" in m and f"'{basis}'" in m


@pytest.mark.parametrize("basis", REFUSED)
def test_margin_leaves_the_storage_unpriceable(basis):
    n = _gen_net("EFORd")
    n.add("Carrier", "battery")
    n.add("StorageUnit", "bat", bus="b", carrier="battery", p_nom=20.0,
          max_hours=2.0, marginal_cost=1.0, outage_rate_value=0.1,
          mttr_hours=12.0)
    n.storage_units.at["bat", "outage_rate_basis"] = basis
    said: list[str] = []
    facts = reserve_margin_facts(n, SolverConfig(reserve_margin=0.2),
                                 emit=said.append)
    assert "bat" in facts["unpriceable"]
    (m,) = said
    assert "bat" in m and f"'{basis}'" in m


# ── imported via netCDF ───────────────────────────────────────────────────

def test_a_netcdf_round_trip_is_refused(tmp_path):
    path = tmp_path / "imported.nc"
    _gen_net("EAF").export_to_netcdf(path)
    n = pypsa.Network(str(path))
    with pytest.raises(OutageBasisError) as ei:
        C.fleet_and_residual(n)
    _named(str(ei.value), "imported", "EAF")


# ── FOR / EFORd / unset: results unchanged ────────────────────────────────

def test_valid_and_unset_bases_give_identical_results():
    """The basis is a label for FOR/EFORd/unset: COPT, MC inputs and the
    margin are byte-equal across the three."""
    outs = []
    for basis in ("FOR", "EFORd", None):
        n = _gen_net(basis)
        units, residual, _ = C.fleet_and_residual(n)
        d = C.build_copt(units)
        inputs = MC.snapshot_inputs(n)
        facts = reserve_margin_facts(n, SolverConfig(reserve_margin=0.2))
        outs.append((
            d.probs.tobytes(), np.asarray(residual).tobytes(),
            [(u.name, u.capacity_mw, u.q) for u in inputs.units],
            [(r["name"], r["q"], r["derate"]) for r in facts["stash"]["assets"]],
            facts["unpriceable"],
        ))
    assert outs[0] == outs[1] == outs[2]
