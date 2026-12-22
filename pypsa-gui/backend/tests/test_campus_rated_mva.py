# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The drafted campus and the island plan rate a unit at the same MVA (GridSpine
coherence review 2026-12-22, issue 19), and a rating refresh keeps the MVA and
the power factor in the campus file in step.
"""

import copy
import json

import pytest
import yaml

from gridspine.producers.campus import draft_campus
from services import campus_electrical_service as ce
from services import campus_island_cuts as cic
from services import project_registry
from services.adequacy.island_config import SIDECAR_NAME, validate
from services.solver.island import _cut_coefficients
from tests.test_campus_electrical_service import hub_network, user_and_db  # noqa: F401
from tests.test_campus_island_cuts import _campus, _ext_network, _resolve, ext_hub  # noqa: F401
from tests.test_campus_island_service import _BESS, _GENSET, _a, _config


def _sidecar(**units):
    return {**_config(), "units": units}


def test_the_draft_gives_each_unit_the_mva_the_island_plan_computes():
    """
    The oracle is the island plan's inertia per MW built, H / power factor
    (times a Link's efficiency), over H: its MVA per MW built.
    """
    n = hub_network()
    n.add("Bus", "gas", carrier="gas")
    n.add("Generator", "g", bus="mv", carrier="gas", p_nom_extendable=True)
    n.add("Link", "engine", bus0="gas", bus1="mv", carrier="gas", efficiency=0.4)
    n.links.loc["engine", "p_nom_extendable"] = True
    n.storage_units.loc["bess", "p_nom_extendable"] = True
    built = {"g": 12.0, "engine": 30.0, "bess": 10.0}
    n.generators.loc["g", "p_nom_opt"] = built["g"]
    n.links.loc["engine", "p_nom_opt"] = built["engine"]
    n.storage_units.loc["bess", "p_nom_opt"] = built["bess"]
    vsm = {f: v for f, v in _BESS.items() if f != "tau_f_s"}
    genset = {**_GENSET, "spinning": True, "p_min_pu": _a(0.3)}
    island = validate(
        _sidecar(
            g={**genset, "cos_phi_r": _a(0.95)},
            engine={**genset, "cos_phi_r": _a(0.9)},
            bess={**vsm, "control": "gfm_vsm", "pf_rated": _a(0.8), "H_v_s": _a(4.0)},
        )
    )
    inertia_s = {"g": 1.5, "engine": 1.5, "bess": 4.0}
    plan = {
        name: coef / inertia_s[name] * built[name]
        for name, _, coef in _cut_coefficients(n, {**island, "f_hz": 50.0})["inertia"]
    }
    units = draft_campus(n, island=island).spec["campus"]["units"].values()
    drafted = {u["pypsa_name"]: u["s_mva"] for u in units if u["pypsa_name"] in built}
    assert set(plan) == set(built)
    assert {k: v["value"] for k, v in drafted.items()} == pytest.approx(plan)
    assert {v["source"] for v in drafted.values()} == {"assumed"}


def _write_sidecar(project, pf):
    bess = {**copy.deepcopy(_BESS), "pf_rated": {"value": pf, "source": "datasheet"}}
    path = project_registry.project_dir(project) / SIDECAR_NAME
    path.write_text(json.dumps(_sidecar(bess=bess)))


@pytest.fixture
def drafted_at_08(ext_hub):  # noqa: F811
    _write_sidecar(ext_hub, 0.8)
    ce.draft(ext_hub, overwrite=True)
    _write_sidecar(ext_hub, 0.95)  # changed after the draft (issue 03)
    return ext_hub


def test_a_refresh_rates_the_new_mw_at_the_power_factor_the_campus_file_keeps(
    drafted_at_08,
):
    _resolve(drafted_at_08, bess=20.0)
    cic.refresh_ratings(drafted_at_08)
    bess = _campus(drafted_at_08)["units"]["BESS"]
    assert bess["island"]["pf_rated"]["value"] == 0.8
    assert bess["p_mw"]["value"] == pytest.approx(20.0)
    assert bess["s_mva"] == {"value": pytest.approx(20.0 / 0.8), "source": "assumed"}


def test_an_unchanged_hub_refreshes_nothing_when_only_the_island_settings_moved(
    drafted_at_08,
):
    assert cic.refresh_ratings(drafted_at_08) == []


def test_a_typed_mva_is_kept_with_its_size_and_tag(drafted_at_08):
    """Owner decision CAMPUS-RATING-1: the refresh keeps a typed rating, and
    the difference is named."""
    path = ce.campus_dir(drafted_at_08) / ce.CAMPUS_FILE
    spec = yaml.safe_load(path.read_text())
    spec["campus"]["units"]["BESS"]["s_mva"] = {"value": 13.0, "source": "datasheet"}
    ce.save_campus(drafted_at_08, yaml.safe_dump(spec, sort_keys=False))
    _resolve(drafted_at_08, bess=20.0)
    refreshed = cic.refresh_ratings(drafted_at_08)
    bess = _campus(drafted_at_08)["units"]["BESS"]
    assert bess["s_mva"] == {"value": 13.0, "source": "datasheet"} and bess["p_mw"]["value"] == 10.0
    assert {"unit": "BESS", "field": "p_mw", "kept": 10.0, "solve": 20.0} in refreshed
