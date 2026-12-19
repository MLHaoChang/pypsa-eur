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
import pydantic
import pypsa
import pytest
from pydantic import TypeAdapter

from models import schemas as S
from services.adequacy import copt as C
from services.adequacy import mc as MC
from services.adequacy import rbd
from services.adequacy.critical_feeders import NO_OUTAGE_DATA, critical_feeder_rows
from services.adequacy.link_supply import sampled_fleet
from services.adequacy.occurrence import (
    VALID_BASES,
    OutageBasisError,
    _is_set,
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
    n.add(
        "Generator",
        "good",
        bus="b",
        carrier="gas",
        p_nom=100.0,
        marginal_cost=10.0,
        outage_rate_value=0.1,
        outage_rate_basis="EFORd",
        mttr_hours=24.0,
    )
    n.add(
        "Generator",
        "imported",
        bus="b",
        carrier="gas",
        p_nom=100.0,
        marginal_cost=12.0,
        outage_rate_value=0.08,
        mttr_hours=24.0,
    )
    n.generators.at["imported", "outage_rate_basis"] = basis
    n.add("Load", "l", bus="b", p_set=150.0)
    return n


def _named(msg: str, asset: str, basis: str) -> None:
    assert asset in msg and f"'{basis}'" in msg, msg
    assert "[0, 1)" not in msg, msg  # not the rate-range refusal


# ── the rule and its one list ─────────────────────────────────────────────


def test_the_schema_literal_is_the_one_list():
    """B1: the typed schema refuses exactly what the engines refuse."""
    union = typing.get_args(S.OutageBasis)[0]
    (lit,) = [a for a in typing.get_args(union) if a is not type(None)]
    assert typing.get_args(lit) == VALID_BASES == ("FOR", "EFORd")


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
    msgs = validate_outage_params(resolve_outage_params(_gen_net(basis), "generators"))
    (m,) = [m for m in msgs if "imported" in m and "outage-rate basis" in m]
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
    n.add(
        "StorageUnit",
        "bat",
        bus="b",
        carrier="battery",
        p_nom=20.0,
        max_hours=2.0,
        marginal_cost=1.0,
        outage_rate_value=0.1,
        mttr_hours=12.0,
    )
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
    """E1: through a real route, the 422 body is the basis message."""
    install_network(_gen_net("EAF"))
    r = client.get("/api/results/copt")
    assert r.status_code == 422, r.text
    _named(r.json()["detail"], "imported", "EAF")


def test_mc_route_answers_422_naming_asset_and_basis(
    client, install_network, session_state
):
    import dataclasses

    install_network(_gen_net("EUOF"))
    st = session_state(client)
    st["solver_config"] = dataclasses.replace(st["solver_config"], voll=1000.0)
    r = client.post("/api/results/mc", json={"draws": 10})
    assert r.status_code == 422, r.text
    _named(r.json()["detail"], "imported", "EUOF")


# ── critical feeders: taken as out, the reason names the basis ────────────


@pytest.mark.parametrize("basis", REFUSED)
def test_critical_feeder_is_not_read(basis):
    n = _hub_with_one_critical_feeder()
    n.links["outage_rate_basis"] = ""
    n.links.at["crit_feeder", "outage_rate_basis"] = basis
    (r,) = critical_feeder_rows(
        n, hub_buses=["island", "crit"], import_links=["import_poc"]
    )
    assert r["model"] == NO_OUTAGE_DATA and r["q"] is None
    assert r["pocket_unavailability"] == 1.0
    _named(r["reason"], "", basis)
    assert "not known" not in r["reason"]


def test_critical_feeder_with_a_valid_basis_is_read():
    n = _hub_with_one_critical_feeder()
    n.links["outage_rate_basis"] = ""
    n.links.at["crit_feeder", "outage_rate_basis"] = "FOR"
    (r,) = critical_feeder_rows(
        n, hub_buses=["island", "crit"], import_links=["import_poc"]
    )
    assert r["model"] != NO_OUTAGE_DATA and r["q"] == 0.01


# ── reserve margin: unpriceable, the message names asset and basis ────────


@pytest.mark.parametrize("basis", REFUSED)
def test_margin_leaves_the_generator_unpriceable(basis):
    said: list[str] = []
    facts = reserve_margin_facts(
        _gen_net(basis), SolverConfig(reserve_margin=0.2), emit=said.append
    )
    assert "imported" in facts["unpriceable"]
    assert "imported" not in {r["name"] for r in facts["stash"]["assets"]}
    (m,) = said
    assert f"imported (basis '{basis}')" in m
    # Only a basis is refused: never read as no data or the rate range.
    assert "no outage data" not in m and "[0, 1)" not in m
    assert facts["refused_basis"] == {"imported": f"basis '{basis}'"}


@pytest.mark.parametrize("basis", REFUSED)
def test_margin_leaves_the_storage_unpriceable(basis):
    n = _gen_net("EFORd")
    n.add("Carrier", "battery")
    n.add(
        "StorageUnit",
        "bat",
        bus="b",
        carrier="battery",
        p_nom=20.0,
        max_hours=2.0,
        marginal_cost=1.0,
        outage_rate_value=0.1,
        mttr_hours=12.0,
    )
    n.storage_units.at["bat", "outage_rate_basis"] = basis
    said: list[str] = []
    facts = reserve_margin_facts(n, SolverConfig(reserve_margin=0.2), emit=said.append)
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


def test_a_netcdf_round_trip_of_an_unset_basis_reads_as_unset(tmp_path):
    """E2: NaN is where an unset basis reappears after netCDF; it stays
    unset (FOR for an asset rate) and is not refused."""
    path = tmp_path / "unset.nc"
    _gen_net(None).export_to_netcdf(path)
    n = pypsa.Network(str(path))
    p = resolve_outage_params(n, "generators")
    assert p.at["imported", "basis"] == "FOR"
    assert basis_refusal(p.loc["imported"]) is None
    units, _, _ = C.fleet_and_residual(n)
    assert [u.name for u in units] == ["good", "imported"]


# ── the import path reads a basis as the typed schema does (E2) ───────────


@pytest.mark.parametrize(
    "value",
    ["for", " FOR", "FOR ", "EAF", "", " ", "nan", "None", None, "FOR", "EFORd"],
)
def test_import_reading_matches_the_typed_schema(value):
    try:
        typed = ("accepted", TypeAdapter(S.OutageBasis).validate_python(value))
    except pydantic.ValidationError:
        typed = ("refused", None)
    if typed == ("accepted", None):
        typed = ("unset", None)
    row = resolve_outage_params(_gen_net(value), "generators").loc["imported"]
    if basis_refusal(row) is not None:
        imported = ("refused", None)
    elif _is_set(value):
        imported = ("accepted", row["basis"])
    else:
        imported = ("unset", None)
        assert row["basis"] == "FOR"
    assert imported == typed


# ── rbd: fails closed, the note names the basis (E6) ──────────────────────


@pytest.mark.parametrize("basis", REFUSED)
def test_rbd_component_fails_closed_naming_the_basis(basis):
    params = resolve_outage_params(_gen_net(basis), "generators")
    c = rbd._component("imported", params, 100.0)
    assert c.q == 1.0 and "assumed failed" in c.note
    _named(c.note, "", basis)
    ok = rbd._component("good", params, 100.0)
    assert (ok.q, ok.mttr_hours) == (0.1, 24.0)


# ── FOR / EFORd / unset: results unchanged (E4) ───────────────────────────

# Captured on master 0685a1f5 with the same network (GK A (32) 4): never the
# branch's code run twice.
MASTER = {
    "probs": {0: 0.008, 100: 0.16400000000000003, 200: 0.8280000000000001},
    "res": [150.0] * 8,
    "units": [["good", 100.0, 0.1], ["imported", 100.0, 0.08]],
    "storage": [["bat", 20.0, 40.0, 0.1]],
    "assets": [["good", 0.1, 0.9], ["imported", 0.08, 0.92], ["bat", 0.1, 0.45]],
    "unp": [],
}


@pytest.mark.parametrize("basis", ["FOR", "EFORd", None])
def test_valid_and_unset_bases_match_master(basis):
    n = _gen_net(basis)
    n.add("Carrier", "battery")
    n.add(
        "StorageUnit",
        "bat",
        bus="b",
        carrier="battery",
        p_nom=20.0,
        max_hours=2.0,
        marginal_cost=1.0,
        outage_rate_value=0.1,
        mttr_hours=12.0,
    )
    n.storage_units.at["bat", "outage_rate_basis"] = basis
    units, res, _ = C.fleet_and_residual(n)
    d = C.build_copt(units)
    i = MC.snapshot_inputs(n)
    f = reserve_margin_facts(n, SolverConfig(reserve_margin=0.2))
    got = {
        "probs": {k: float(p) for k, p in enumerate(d.probs) if p},
        "res": [float(x) for x in np.asarray(res)],
        "units": [[u.name, u.capacity_mw, u.q] for u in i.units],
        "storage": [[s.name, s.p_nom_mw, s.e_nom_mwh, s.q] for s in i.storage],
        "assets": [[r["name"], r["q"], r["derate"]] for r in f["stash"]["assets"]],
        "unp": f["unpriceable"],
    }
    assert got == MASTER


# ── order: the basis gate runs ahead of the rate gate at each site (E7) ───


def _both_bad(n, df, name):
    df.at[name, "outage_rate_value"] = 1.5
    df.at[name, "outage_rate_basis"] = "EAF"
    return n


def _storage_net():
    n = _gen_net("EFORd")
    n.add("Carrier", "battery")
    n.add(
        "StorageUnit",
        "bat",
        bus="b",
        carrier="battery",
        p_nom=20.0,
        max_hours=2.0,
        marginal_cost=1.0,
        outage_rate_value=0.1,
        mttr_hours=12.0,
    )
    return n


@pytest.mark.parametrize("site", ["copt", "mc_storage", "import_link", "firm_link"])
def test_a_row_with_both_faults_is_refused_for_its_basis(site):
    if site == "copt":
        n = _gen_net("EFORd")
        run, name = (
            (lambda: C.fleet_and_residual(_both_bad(n, n.generators, "imported"))),
            "imported",
        )
    elif site == "mc_storage":
        n = _storage_net()
        run, name = (
            (lambda: MC.snapshot_inputs(_both_bad(n, n.storage_units, "bat"))),
            "bat",
        )
    elif site == "import_link":
        n = _hub()
        n.links["outage_rate_basis"] = ""
        run, name = (
            (lambda: sampled_fleet(_both_bad(n, n.links, "grid_import"))),
            "grid_import",
        )
    else:
        n = _fuel_cell(_hub(), data=(0.05, 24.0))
        n.links["outage_rate_basis"] = ""
        run, name = (
            (lambda: sampled_fleet(_both_bad(n, n.links, "fuel_cell"))),
            "fuel_cell",
        )
    with pytest.raises(OutageBasisError) as ei:
        run()
    _named(str(ei.value), name, "EAF")


def test_margin_names_the_basis_before_the_rate():
    n = _gen_net("EFORd")
    _both_bad(n, n.generators, "imported")
    said: list[str] = []
    facts = reserve_margin_facts(n, SolverConfig(reserve_margin=0.2), emit=said.append)
    assert "imported" in facts["unpriceable"]
    assert "imported (basis 'EAF')" in said[0]


# ── margin import Link, and the truncated lists (E7 survivors) ────────────


@pytest.mark.parametrize("basis", REFUSED)
def test_margin_leaves_an_import_link_unpriceable(basis):
    from tests.test_margin_import_cap import _cfg
    from tests.test_margin_import_cap import _net as _poc_net

    n = _poc_net()
    n.links.at["poc", "outage_rate_basis"] = basis
    said: list[str] = []
    f = reserve_margin_facts(n, _cfg(), emit=said.append)
    assert "poc" in f["unpriceable"]
    (m,) = said
    assert f"poc (basis '{basis}')" in m
    # …and a valid basis is priced as before.
    n.links.at["poc", "outage_rate_basis"] = "FOR"
    assert "poc" not in reserve_margin_facts(n, _cfg())["unpriceable"]


@pytest.mark.parametrize("k,cut", [(10, False), (11, True)])
def test_refuse_bases_lists_ten_then_cuts(k, cut):
    from services.adequacy.occurrence import refuse_bases

    bad = [f"g{i} (basis 'EAF')" for i in range(k)]
    with pytest.raises(OutageBasisError) as ei:
        refuse_bases(bad, "generator(s)")
    msg = str(ei.value)
    assert f"on {k} generator(s)" in msg and ("…" in msg) is cut
    assert "g9 (basis 'EAF')" in msg and "g10 (basis" not in msg
    refuse_bases([], "generator(s)")  # nothing to refuse: no raise


@pytest.mark.parametrize("k,cut", [(20, False), (21, True)])
def test_margin_lists_twenty_refused_bases_then_cuts(k, cut):
    n = _gen_net("EFORd")
    for i in range(k):
        n.add(
            "Generator",
            f"x{i:02d}",
            bus="b",
            carrier="gas",
            p_nom=1.0,
            outage_rate_value=0.05,
            mttr_hours=24.0,
        )
        n.generators.at[f"x{i:02d}", "outage_rate_basis"] = "EAF"
    said: list[str] = []
    reserve_margin_facts(n, SolverConfig(reserve_margin=0.2), emit=said.append)
    m = said[0]
    assert m.count("(basis 'EAF')") == min(k, 20)
    assert ("…" in m) is cut


# ── review follow-ups ─────────────────────────────────────────────────────


@pytest.mark.parametrize("basis", REFUSED)
def test_a_zero_capacity_import_link_in_the_loop_superset_is_refused(basis):
    """The loops' `keep_zero_capacity=True` superset builds a 0 MW unit it
    resizes later; a refused basis must not be sampled there either."""
    n = _hub(import_mw=0.0)
    n.links["outage_rate_basis"] = ""
    n.links.at["grid_import", "outage_rate_basis"] = basis
    with pytest.raises(OutageBasisError) as ei:
        sampled_fleet(n, keep_zero_capacity=True)
    _named(str(ei.value), "grid_import", basis)
    n.links.at["grid_import", "outage_rate_basis"] = "FOR"
    units = sampled_fleet(n, keep_zero_capacity=True).units
    assert "link:grid_import" in {u.name for u in units}


def test_the_margin_names_both_reasons_when_both_are_present():
    n = _gen_net("EAF")
    n.add("Generator", "nodata", bus="b", carrier="unknown_carrier", p_nom=10.0)
    said: list[str] = []
    reserve_margin_facts(n, SolverConfig(reserve_margin=0.2), emit=said.append)
    (m,) = said
    assert "no outage data" in m and "imported (basis 'EAF')" in m
    assert "nodata" in m and "nodata (basis" not in m


def test_the_schema_json_is_master_bytes():
    """E3: the generated JSON schema of the field, captured on master."""
    import json

    got = json.dumps(TypeAdapter(S.OutageBasis).json_schema())
    assert got == (
        '{"anyOf": [{"enum": ["FOR", "EFORd"], "type": "string"}, {"type": "null"}]}'
    )


def test_preflight_margin_issue_names_asset_and_basis(
    client, install_network, session_state
):
    import dataclasses

    install_network(_gen_net("EAF"))
    st = session_state(client)
    st["solver_config"] = dataclasses.replace(st["solver_config"], reserve_margin=0.2)
    out = client.post("/api/simulation/preflight").json()
    codes = {i["code"]: i for i in out["issues"]}
    m = codes["reserve_margin_unpriceable_assets"]["message"]
    assert "imported (basis 'EAF')" in m
    assert "no outage data" not in m and "[0, 1)" not in m


def test_a_zero_capacity_import_link_is_only_refused_where_it_is_sampled():
    """The 0 MW gate refuses only where the unit would be sampled: outside
    the loops' superset, or with Link sampling off (the firm-block
    comparison), a 0 MW Link carries nothing and is islanded as before."""
    from models.energy_hub import default_strong_grid_pack
    from services.adequacy import eh_stages as ST

    n = _hub(import_mw=0.0)
    n.links["outage_rate_basis"] = ""
    n.links.at["grid_import", "outage_rate_basis"] = "EAF"
    overlay = default_strong_grid_pack().import_overlay
    for kw in (
        dict(keep_zero_capacity=False),
        dict(keep_zero_capacity=True, sample_links=False),
    ):
        scope = ST.hub_fleet_scope(n, overlay, **kw)
        (m,) = [m for m in scope.link_models if m.name == "grid_import"]
        assert m.model == "islanded", (kw, m)
    with pytest.raises(OutageBasisError):
        ST.hub_fleet_scope(n, overlay, keep_zero_capacity=True)


def test_the_margin_reason_names_the_basis_clause_only_when_present():
    said: list[str] = []
    reserve_margin_facts(
        _gen_net("EAF"), SolverConfig(reserve_margin=0.2), emit=said.append
    )
    assert "basis other than FOR or EFORd" in said[0]
    n = _gen_net("EFORd")
    n.add("Generator", "nodata", bus="b", carrier="unknown_carrier", p_nom=10.0)
    said.clear()
    reserve_margin_facts(n, SolverConfig(reserve_margin=0.2), emit=said.append)
    assert "no outage data" in said[0]
    assert "basis other than" not in said[0]
