"""DC 21 PR 1a: GK A (64)'s NOT OK on c2d12d30, items A1-A7 and T2.

Whole-asset removal keeps what a role keeps and what is built (A1), takes a
dedicated fuel bus with its supply (A2); a padded technology is refused (A3);
a mix fork pins its class assignment (A4); a scenario-bundle fork reads no
candidate mix (A5); a None CO2 or CFE is flagged (A6); a tied pick is named
(A7); the rounding edge and the None ordering are pinned (T2).
"""

from __future__ import annotations

import json

import pandas as pd
import pypsa
import pytest

from services.study import option_ranking as R
from services.study_chain import bundle as B
from services.study_chain import mix as M
from tests.test_dc21_technology_writes import _bulk, _put, _tech, net  # noqa: F401
from tests.test_mix_ranking import _fork, _order, _rank, _ranks


def _net() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "dc_load", bus="b", p_set=10.0)
    return n


def _role(n, store, role):
    if "eh_bess_role" not in n.stores.columns:
        n.stores["eh_bess_role"] = ""
    n.stores.at[store, "eh_bess_role"] = role


def _shared_bus(*, keep_e=20.0):
    """P1: two Stores on one bus with untagged battery Links."""
    n = _net()
    n.add("Bus", "sb", carrier="battery")
    n.add(
        "Store",
        "keep",
        bus="sb",
        carrier="battery",
        e_nom=keep_e,
        e_nom_extendable=True,
    )
    n.add("Store", "st", bus="sb", carrier="battery", e_nom=0.0, e_nom_extendable=True)
    _role(n, "keep", "load_side")
    _role(n, "st", "generation_side")
    n.add(
        "Link",
        "ch",
        bus0="b",
        bus1="sb",
        carrier="battery charger",
        p_nom=0.0,
        p_nom_extendable=True,
    )
    n.add(
        "Link",
        "dis",
        bus0="sb",
        bus1="b",
        carrier="battery discharger",
        p_nom=0.0,
        p_nom_extendable=True,
    )
    return n


def _gone(n) -> set[str]:
    return {name for _cls, name in (n.meta or {}).get(M.REMOVED_META, [])}


def _no_dangling(n, gone):
    """No component names a removed bus, and the network is consistent."""
    n.consistency_check()
    for _cls, attr in (*M._ONE_PORTS, *M._BRANCHES):
        df = getattr(n, attr)
        for col in M._bus_columns(df):
            assert not set(df[col].astype(str)) & gone, (attr, col)


# ── A1: kept and built Stores are never swept ─────────────────────────────


def test_p1_a_load_side_store_on_a_shared_bus_is_kept_with_its_links():
    n = _shared_bus()
    M.apply_mix(n, M.SCGT_HEAVY)
    assert _gone(n) == {"st"}
    assert "keep" in n.stores.index and bool(n.stores.at["keep", "e_nom_extendable"])
    assert float(n.stores.at["keep", "e_nom"]) == 20.0
    assert {"ch", "dis"} <= set(n.links.index)
    assert bool(n.links.at["ch", "p_nom_extendable"])
    assert "sb" in n.buses.index
    _no_dangling(n, _gone(n))


def test_p1_with_nothing_built_on_the_kept_store_still_keeps_it():
    n = _shared_bus(keep_e=0.0)
    M.apply_mix(n, M.SCGT_HEAVY)
    assert "keep" in n.stores.index and "sb" in n.buses.index
    assert {"ch", "dis"} <= set(n.links.index)


def test_p3_a_built_store_is_fixed_and_only_its_unbuilt_links_go():
    n = _net()
    n.add("Bus", "sb", carrier="battery")
    n.add(
        "Store", "bat", bus="sb", carrier="battery", e_nom=20.0, e_nom_extendable=True
    )
    n.add(
        "Link",
        "ch",
        bus0="b",
        bus1="sb",
        carrier="battery charger",
        p_nom=0.0,
        p_nom_extendable=True,
    )
    n.add(
        "Link",
        "dis",
        bus0="sb",
        bus1="b",
        carrier="battery discharger",
        p_nom=0.0,
        p_nom_extendable=True,
    )
    notes = M.apply_mix(n, M.SCGT_HEAVY)
    assert "bat" in n.stores.index
    assert not bool(n.stores.at["bat", "e_nom_extendable"])
    assert float(n.stores.at["bat", "e_nom"]) == 20.0
    assert "sb" in n.buses.index
    assert _gone(n) == {"ch", "dis"}
    assert "bat" in notes[0]  # held at its built size
    _no_dangling(n, _gone(n))


def test_an_unbuilt_store_takes_its_unbuilt_links_and_its_bus():
    n = _net()
    n.add("Bus", "sb", carrier="battery")
    n.add("Store", "bat", bus="sb", carrier="battery", e_nom=0.0, e_nom_extendable=True)
    n.add(
        "Link",
        "ch",
        bus0="b",
        bus1="sb",
        carrier="battery charger",
        p_nom=0.0,
        p_nom_extendable=True,
    )
    n.add(
        "Link",
        "dis",
        bus0="sb",
        bus1="b",
        carrier="battery discharger",
        p_nom=0.0,
        p_nom_extendable=True,
    )
    M.apply_mix(n, M.SCGT_HEAVY)
    assert _gone(n) == {"bat", "ch", "dis", "sb"}
    _no_dangling(n, _gone(n))


# ── A2: a removed Link's dedicated fuel bus goes with its supply ──────────


def _ccgt_link_net():
    n = _net()
    n.add("Bus", "gas", carrier="gas")
    n.add(
        "Generator",
        "gas_supply",
        bus="gas",
        carrier="gas",
        p_nom=100.0,
        marginal_cost=30.0,
    )
    n.add(
        "Link",
        "ccgt",
        bus0="gas",
        bus1="b",
        carrier="CCGT",
        efficiency=0.55,
        p_nom=0.0,
        p_nom_extendable=True,
    )
    return n


def test_a2_a_removed_ccgt_link_takes_its_gas_bus_and_supply():
    n = _ccgt_link_net()
    notes = M.apply_mix(n, M.FC_PV_BESS)
    assert _gone(n) == {"ccgt", "gas", "gas_supply"}
    assert "gas" not in n.buses.index and "gas_supply" not in n.generators.index
    assert "b" in n.buses.index and "dc_load" in n.loads.index
    said = next(s for s in notes if M.NOT_BUILT in s)
    assert "ccgt" in said and "gas_supply" not in said  # it was built (A1b)
    assert any(s.endswith("removed with ccgt: gas_supply") for s in notes)
    _no_dangling(n, _gone(n))


def test_a2_a_fuel_bus_another_asset_still_uses_stays():
    n = _ccgt_link_net()
    n.add(
        "Link", "ocgt", bus0="gas", bus1="b", carrier="OCGT", efficiency=0.4, p_nom=30.0
    )
    M.apply_mix(n, M.FC_PV_BESS)
    assert _gone(n) == {"ccgt"}
    assert "gas" in n.buses.index and "gas_supply" in n.generators.index


def test_a2_a_bus_with_a_load_never_goes():
    n = _ccgt_link_net()
    M.apply_mix(n, M.FC_PV_BESS)
    assert "b" in n.buses.index


# ── A3: a padded technology is refused on every write path ────────────────


@pytest.mark.parametrize("value", ["ccgt ", " ccgt", "  "])
def test_a3_technology_problem_refuses_padding(value):
    problem = M.technology_problem(value)
    assert problem is not None and "spaces" in problem


def test_a3_put_refuses_a_padded_technology(client, net):  # noqa: F811
    r = _put(client, "ccgt ")
    assert r.status_code == 422, r.text
    assert _tech(net, "gas") == "scgt"


@pytest.mark.parametrize("row_form", [False, True])
def test_a3_bulk_refuses_a_blank_padding(client, net, row_form):  # noqa: F811
    r = _bulk(client, "  ", row_form=row_form)
    assert r.status_code == 422, r.text
    assert _tech(net, "gas") == "scgt"


def test_a3_a_stored_padded_value_classifies_as_its_stripped_one():
    assert (
        M.class_of("Generator", {M.TECHNOLOGY: "ccgt ", "carrier": "gas"}) == M.GAS_CC
    )
    assert M.class_of("Generator", {M.TECHNOLOGY: "  ", "carrier": "solar"}) == M.PV


# ── A4: a mix fork pins its class assignment ──────────────────────────────


def _saved(tmp_path, n):
    n.export_to_netcdf(str(tmp_path / "network.nc"))
    return tmp_path


def test_a4_the_class_row_moves_with_the_technology_and_only_with_it(tmp_path):
    n = _ccgt_link_net()
    n.links[M.TECHNOLOGY] = ""
    row, problem = M.classes_row(_saved(tmp_path, n))
    assert problem is None and row["key"] == M.CLASSES_KEY
    n.links.at["ccgt", M.TECHNOLOGY] = "scgt"
    moved, _ = M.classes_row(_saved(tmp_path, n))
    assert moved["value"] != row["value"]
    n.links.at["ccgt", M.TECHNOLOGY] = "ccgt"  # same class as the carrier's
    back, _ = M.classes_row(_saved(tmp_path, n))
    assert back["value"] == row["value"]


def test_a4_a_mix_fork_ledger_carries_the_class_row(tmp_path):
    _saved(tmp_path, _ccgt_link_net())
    meta = {B.OVERRIDES_KEY: {B.CANDIDATE_MIX: M.CC_BESS}}
    (tmp_path / "metadata.json").write_text(json.dumps(meta))
    out, problem = B.ledger_for(tmp_path, [])
    assert problem is None
    assert [r["key"] for r in out if r["key"] == M.CLASSES_KEY] == [M.CLASSES_KEY]


def test_a4_a_mix_fork_without_a_saved_network_is_a_named_problem(tmp_path):
    meta = {B.OVERRIDES_KEY: {B.CANDIDATE_MIX: M.CC_BESS}}
    (tmp_path / "metadata.json").write_text(json.dumps(meta))
    out, problem = B.ledger_for(tmp_path, [])
    assert out is None and "no saved network" in problem


# ── A5: the read keys are per family ──────────────────────────────────────


def test_a5_a_scenario_read_refuses_a_candidate_mix(tmp_path):
    meta = {B.OVERRIDES_KEY: {"load_growth": 1.2, "candidate_mix": "cc_bess"}}
    (tmp_path / "metadata.json").write_text(json.dumps(meta))
    got, problem = B.read_overrides(tmp_path, B.SCENARIO_READ_KEYS)
    assert got is None and "candidate_mix" in problem
    mix, problem = B.read_overrides(tmp_path, B.MIX_READ_KEYS)
    assert mix is None and "load_growth" in problem


def test_a5_each_family_reads_with_its_own_keys():
    from services.study_chain import bundle_run as BR

    assert BR.SCENARIO.read_keys == B.OVERRIDE_KEYS
    assert BR.MIX.read_keys == (B.CANDIDATE_MIX,)


# ── A6: a None CO2 or CFE is flagged ──────────────────────────────────────


@pytest.mark.parametrize("key,flag", [("co2", R.NO_CO2), ("cfe", R.NO_CFE)])
def test_a6_a_none_criterion_is_flagged(key, flag):
    out = _rank(_fork("a", **{key: None}), _fork("b"))
    rows = {r["option_id"]: r for r in out["rows"]}
    assert flag in rows["a"]["flags"]
    assert rows["b"]["flags"] == []


# ── A7: a tied pick is named ──────────────────────────────────────────────


def test_a7_a_tied_pick_names_the_tie():
    out = _rank(_fork("b"), _fork("a"), _fork("c", cost=2e6))
    assert out["recommended"] == "a"
    assert (
        out["tie"]
        == "Mix a is tied with Mix b; the pick goes to the first by option id."
    )


def test_a7_no_tie_no_note():
    out = _rank(_fork("a"), _fork("b", cost=2e6))
    assert out["tie"] is None


def test_a7_a_tie_with_a_mix_that_misses_the_target_is_no_tie():
    out = _rank(_fork("a"), _fork("b", meets=False))
    assert out["tie"] is None


# ── T2: the rounding edge and the None ordering ───────────────────────────


@pytest.mark.parametrize(
    "key,base,tie,apart",
    [
        ("cost", 1.23456e6, 1.2345649999e6, 1.2345650001e6),
        ("avail", 0.999730, 0.9997304999, 0.9997305001),
        ("co2", 412.700, 412.7004999, 412.7005001),
        ("cfe", 0.613000, 0.6130004999, 0.6130005001),
    ],
)
def test_t2_the_rounding_edge_on_both_sides(key, base, tie, apart):
    assert R.same(base, tie)
    assert not R.same(base, apart)
    assert set(
        _ranks(_rank(_fork("b", **{key: base}), _fork("a", **{key: tie}))).values()
    ) == {1}
    split = _rank(_fork("a", **{key: base}), _fork("b", **{key: apart}))
    assert sorted(_ranks(split).values()) == [1, 2]


@pytest.mark.parametrize("key", ["avail", "co2", "cfe"])
def test_t2_a_none_sorts_after_zero(key):
    # "a" comes first by option id, so only the None rule puts it last.
    out = _rank(
        _fork("a", **{key: None}, meets=False), _fork("b", **{key: 0.0}, meets=False)
    )
    assert _order(out) == ["b", "a"]
    assert len(set(_ranks(out).values())) == 2


# ── the workbook round trip keeps the technology (CI on c2d12d30) ─────────


def _workbook(n):
    from services import excel_workbook as X

    return X._write(n, None, template=False)


def test_a_workbook_round_trip_keeps_the_technology():
    from project_templates.eh_templates import build_eh_datacenter
    from services import excel_workbook as X

    n = build_eh_datacenter()
    back = X.prepare(_workbook(n), "x.xlsx", new_project=True).network
    for attr in ("generators", "storage_units"):
        live = getattr(n, attr)[M.TECHNOLOGY].map(M._text)
        read = getattr(back, attr)[M.TECHNOLOGY]
        assert read.to_dict() == live.to_dict(), attr
    assert set(live) - {""}  # a stamped candidate went through


@pytest.mark.parametrize("value", ["nuclear-fusion", "ccgt "])
def test_an_import_with_a_technology_the_edit_refuses_is_refused(value):
    from fastapi import HTTPException

    from project_templates.eh_templates import build_eh_datacenter
    from services import excel_workbook as X

    n = build_eh_datacenter()
    name = n.generators.index[n.generators[M.TECHNOLOGY] != ""][0]
    n.generators.at[name, M.TECHNOLOGY] = value
    with pytest.raises(HTTPException) as exc:
        X.prepare(_workbook(n), "x.xlsx", new_project=True)
    assert exc.value.status_code == 422
    assert exc.value.detail["error_kind"] == "invalid_edit_value"
    assert name in exc.value.detail["message"]


# ── GK A (65) A1b: a built Generator is never swept ───────────────────────


def test_p4_a_built_dc_coupled_pv_stays_with_its_bus():
    n = _net()
    n.add("Bus", "pvdc", carrier="DC")
    n.add("Bus", "sb", carrier="battery")
    n.add("Generator", "pv", bus="pvdc", carrier="solar", p_nom=50.0)
    n.add("Store", "bat", bus="sb", carrier="battery", e_nom=0.0, e_nom_extendable=True)
    n.add(
        "Link",
        "ch",
        bus0="pvdc",
        bus1="sb",
        carrier="battery charger",
        p_nom=0.0,
        p_nom_extendable=True,
    )
    n.add(
        "Link",
        "dis",
        bus0="sb",
        bus1="b",
        carrier="battery discharger",
        p_nom=0.0,
        p_nom_extendable=True,
    )
    notes = M.apply_mix(n, M.SCGT_HEAVY)
    assert "pv" in n.generators.index and "pvdc" in n.buses.index
    assert float(n.generators.at["pv", "p_nom"]) == 50.0
    assert "pv" not in M.removed_names(n) and "pv" not in " ".join(notes)
    assert _gone(n) == {"ch", "dis", "bat", "sb"}


@pytest.mark.parametrize("p_nom", [40.0, 0.0])
def test_a_generator_on_an_electric_bus_left_alone_keeps_it(p_nom):
    n = _net()
    n.add("Bus", "far", carrier="AC")
    n.add(
        "Generator",
        "far_gen",
        bus="far",
        carrier="solar",
        p_nom=p_nom,
        p_nom_extendable=not p_nom,
    )
    n.add(
        "Link",
        "ocgt",
        bus0="b",
        bus1="far",
        carrier="OCGT",
        p_nom=0.0,
        p_nom_extendable=True,
    )
    M.apply_mix(n, M.FC_PV_BESS)
    assert _gone(n) == {"ocgt"}
    assert "far" in n.buses.index and "far_gen" in n.generators.index


def test_p5_every_supply_of_the_removed_ccgt_reads_removed_with_it():
    n = _ccgt_link_net()
    n.add("Generator", "gas_fixed", bus="gas", carrier="gas", p_nom=40.0)
    notes = M.apply_mix(n, M.FC_PV_BESS)
    assert _gone(n) == {"ccgt", "gas", "gas_supply", "gas_fixed"}
    assert M.removed_with(n) == {"gas_supply": "ccgt", "gas_fixed": "ccgt"}
    said = [s for s in notes if "removed with" in s or M.NOT_BUILT in s]
    assert said == [
        f"mix {M.label(M.FC_PV_BESS)}: {M.NOT_BUILT}: ccgt",
        f"mix {M.label(M.FC_PV_BESS)}: removed with ccgt: gas_supply, gas_fixed",
    ]


def test_a_supply_bus_whose_link_did_not_draw_from_it_stays():
    # The removed Link only delivers into the gas bus: nothing there fed it.
    n = _net()
    n.add("Bus", "gas", carrier="gas")
    n.add("Generator", "gas_supply", bus="gas", carrier="gas", p_nom=100.0)
    n.add(
        "Link",
        "ocgt",
        bus0="b",
        bus1="gas",
        carrier="OCGT",
        p_nom=0.0,
        p_nom_extendable=True,
    )
    M.apply_mix(n, M.FC_PV_BESS)
    assert _gone(n) == {"ocgt"}
    assert "gas_supply" in n.generators.index


def test_a_sidecar_naming_a_removed_supply_says_removed_with():
    n = _ccgt_link_net()
    M.apply_mix(n, M.FC_PV_BESS)
    got = M.named_not_built(n, {"island_config.json": {"x": ["gas_supply", "ccgt"]}})
    assert got == [
        f"island_config.json names ccgt: {M.NOT_BUILT}; gas_supply: removed with ccgt"
    ]
    assert M.said(n, ["gas_supply"]) == "gas_supply: removed with ccgt"
