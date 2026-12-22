# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
A stated rated power factor sets the drafted unit's MVA.

The island plan (the backend's ``services/solver/island.py``) rates a unit at
MW / ``cos_phi_r`` (a genset) or MW / ``pf_rated`` (a converter). The drafted
campus must give the same MVA (GridSpine coherence review 2026-12-22, issue
19). The oracle is that division, done by hand here.
"""

import pytest

from gridspine.ingest.campus import build_campus
from gridspine.producers.campus import (
    GENSET_PF,
    INVERTER_PF,
    draft_campus,
    rated_mva,
)
from gridspine.schema.island import select_preset, validate_island_config
from tests.gridspine import test_campus_du_layout as DU
from tests.gridspine.test_campus_draft_island import (
    built_hub,
    by_pypsa,
    drafted,
    sidecar,
)
from tests.gridspine.test_island_schema import t


def _mva(unit):
    return unit["s_mva"]["value"]


def test_a_stated_power_factor_sets_the_mva_of_a_genset_and_a_battery():
    cfg = sidecar()
    cfg["units"]["genset_1"]["cos_phi_r"] = t(0.95, "datasheet")
    cfg["units"]["bess_new"]["pf_rated"] = t(0.8, "datasheet")
    spec = drafted(cfg).spec
    units = by_pypsa(spec["campus"]["units"])
    gen_id, gen = units["genset_1"]
    bess_id, bess = units["bess_new"]
    assert _mva(gen) == pytest.approx(10.0 / 0.95)
    assert _mva(bess) == pytest.approx(20.0 / 0.8)
    built = build_campus(spec).units
    assert built.at[gen_id, "s_mva"] == pytest.approx(10.0 / 0.95)
    assert built.at[bess_id, "s_mva"] == pytest.approx(20.0 / 0.8)


def test_units_that_state_none_keep_the_assumed_power_factor():
    units = by_pypsa(drafted().spec["campus"]["units"])
    plain = by_pypsa(draft_campus(built_hub()).spec["campus"]["units"])
    for name, mw, pf in (
        ("genset_new", 12.0, GENSET_PF),
        ("rooftop_pv", 4.0, INVERTER_PF),
        ("ups_battery", 15.0, INVERTER_PF),  # a UPS block has no power factor
    ):
        assert _mva(units[name][1]) == _mva(plain[name][1]) == mw / pf


def test_the_project_preset_s_power_factor_sets_the_mva():
    cfg, _ = select_preset(sidecar(), "voltage_support")
    pv = by_pypsa(drafted(cfg).spec["campus"]["units"])["rooftop_pv"][1]
    assert pv["island"]["pf_rated"]["value"] == 0.9
    assert _mva(pv) == pytest.approx(4.0 / 0.9)


def test_a_link_source_follows_its_stated_power_factor():
    n = built_hub()
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "fc", bus0="h2", bus1="dc_mv", carrier="H2", p_nom=20.0)
    n.links.loc["fc", ["efficiency", "p_nom_opt"]] = [0.5, 20.0]
    cfg = sidecar()
    cfg["units"]["fc"] = {"kind": "fuel_cell", "control": "gfl_pq", "pf_rated": t(0.8)}
    draft = draft_campus(n, island=validate_island_config(cfg))
    fc = by_pypsa(draft.spec["campus"]["units"])["fc"][1]
    assert _mva(fc) == pytest.approx(20.0 * 0.5 / 0.8)


def test_every_split_of_a_battery_follows_its_stated_power_factor():
    n = DU.du_hub()
    n.storage_units.loc["bess_new", "p_nom_opt"] = 20.0
    cfg = sidecar()
    cfg["units"]["bess_new"]["pf_rated"] = t(0.8, "datasheet")
    draft = draft_campus(n, island=validate_island_config(cfg), layout=DU.layout())
    split = [
        u
        for u in draft.spec["campus"]["units"].values()
        if u.get("pypsa_name") == "bess_new"
    ]
    assert len(split) > 1
    assert sum(_mva(u) for u in split) == pytest.approx(20.0 / 0.8)


def test_the_mva_stays_assumed_when_the_power_factor_is_stated():
    """The MW it is divided from is the expansion's, never a stated one."""
    cfg = sidecar()
    cfg["units"]["genset_1"]["cos_phi_r"] = t(0.95, "datasheet")
    gen = by_pypsa(drafted(cfg).spec["campus"]["units"])["genset_1"][1]
    assert gen["island"]["cos_phi_r"]["source"] == "datasheet"
    assert gen["s_mva"]["source"] == "assumed"


def test_a_block_that_names_only_its_preset_is_rated_at_the_preset_s_power_factor():
    unit = {"kind": "pv", "p_mw": t(9.0), "island": {"preset": "voltage_support"}}
    assert rated_mva(unit) == pytest.approx(9.0 / 0.9)
    assert rated_mva({"kind": "pv", "p_mw": t(9.5)}) == pytest.approx(9.5 / INVERTER_PF)
    assert rated_mva({"kind": "genset", "p_mw": t(8.0)}) == 8.0 / GENSET_PF
