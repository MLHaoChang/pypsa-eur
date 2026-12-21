"""DC chain 21, GK A M1a/M1c: the template stamps each candidate it prices
with the pack technology (``eh_technology``), and the column is a label only:
the input fingerprint and the sidecars do not see it."""

from __future__ import annotations

import types

import pandas as pd
import pytest

from services import workflow_tools
from services.solver_service import SolverConfig
from services.study_chain import mix as M

_COMPONENTS = ("generators", "links", "storage_units", "stores")


@pytest.fixture(scope="module")
def dc():
    from models.flex_archetypes import DataCentreLoadSpec
    from project_templates import eh_templates as T

    spec = DataCentreLoadSpec.model_validate(
        {
            **T.dc_load_preset("eh_datacenter"),
            "ccgt_candidate": True,
            "scgt_candidate": True,
            "fuel_cell_candidate": "sofc",
        }
    )
    return T.build_eh_datacenter(load_spec=spec)


def _stamped(n) -> dict:
    out = {}
    for attr in _COMPONENTS:
        df = getattr(n, attr)
        if M.TECHNOLOGY not in df.columns:
            continue
        for name, tech in df[M.TECHNOLOGY].items():
            if isinstance(tech, str) and tech:
                out[(attr, name)] = tech
    return out


def _without(n):
    m = n.copy()
    for attr in _COMPONENTS:
        df = getattr(m, attr)
        if M.TECHNOLOGY in df.columns:
            df.drop(columns=M.TECHNOLOGY, inplace=True)
    return m


def test_every_priced_candidate_carries_exactly_its_pack_technology(dc):
    assert _stamped(dc) == {
        ("generators", "genset_new"): "gas-genset",
        ("generators", "ccgt_new"): "ccgt",
        ("generators", "scgt_new"): "scgt",
        ("generators", "fuel_cell_new"): "sofc",
        ("storage_units", "bess_new"): "battery",
        ("storage_units", "bess_smoothing_new"): "battery",
    }


def test_every_stamped_value_is_in_the_allowed_set(dc):
    assert set(_stamped(dc).values()) <= set(M.TECHNOLOGY_CLASS)


def test_an_unpriced_asset_is_not_stamped(dc):
    # Rooftop PV is existing and never priced: it classifies by carrier.
    assert ("generators", "rooftop_pv") not in _stamped(dc)
    assert M.class_of("Generator", dc.generators.loc["rooftop_pv"]) == M.PV


@pytest.mark.parametrize("exact", [False, True], ids=["plain", "exact"])
def test_the_column_does_not_enter_the_input_fingerprint(dc, exact):
    def fp(n):
        ctx = types.SimpleNamespace(
            network=n,
            solver_state={"solver_config": SolverConfig()},
            storage_dir=None,
            user_ts={},
            network_revision=0,
        )
        return workflow_tools._network_input_fingerprint(ctx, exact=exact)

    before = fp(dc)
    assert fp(_without(dc)) == before
    changed = dc.copy()
    changed.generators.at["ccgt_new", M.TECHNOLOGY] = "scgt"
    assert fp(changed) == before
    # The fingerprint does see an input edit, so the equality above is real.
    edited = dc.copy()
    edited.generators.at["ccgt_new", "p_nom_max"] += 1.0
    assert fp(edited) != before


def test_the_network_differs_only_by_the_column(dc):
    bare = _without(dc)
    for attr in _COMPONENTS:
        pd.testing.assert_frame_equal(
            getattr(dc, attr).drop(columns=M.TECHNOLOGY, errors="ignore"),
            getattr(bare, attr),
        )


def test_the_column_survives_a_netcdf_round_trip(dc, tmp_path):
    import pypsa

    path = tmp_path / "network.nc"
    dc.export_to_netcdf(path)
    back = pypsa.Network(path)
    assert _stamped(back) == _stamped(dc)
    for (attr, name), _tech in _stamped(dc).items():
        cls = {"generators": "Generator", "storage_units": "StorageUnit"}[attr]
        assert M.class_of(cls, getattr(back, attr).loc[name]) == M.class_of(
            cls, getattr(dc, attr).loc[name]
        )
