# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""template-e2e 02d: the Energy Hub readiness preview (`GET
/api/results/eh_readiness`, and chat's `get_eh_readiness`, which calls it) takes
a weak-grid import cap from the network's connection limit, as the study does
(02c, `eh_study_runner.network_import_overrides`), never the pack's constant.
Where the network fixes no limit, or an explicit cap is not the network's, it
refuses with the study's sentence."""

from __future__ import annotations

import json

import pytest
from fastapi import HTTPException

from services import flow_service as F
from tests.test_eh_study_import_cap import PACK_MW, _network, _no_link

URL = "/api/results/eh_readiness"
VIAS = pytest.mark.parametrize("via", ["route", "chat"])


@pytest.fixture
def preview(request, install_network):
    """``preview(via, n, archetype=..., pack_overrides=...)``: the readiness
    body, or the 422 detail."""

    def run(via, n, archetype="weak_flexible", pack_overrides=None):
        install_network(n)
        if via == "route":
            params = {"archetype": archetype}
            if pack_overrides is not None:
                params["pack_overrides"] = json.dumps(pack_overrides)
            r = request.getfixturevalue("client").get(URL, params=params)
            if r.status_code == 422:
                return r.json()["detail"]
            assert r.status_code == 200, r.text
            return r.json()
        from services import chat_tools as T

        try:
            return T.get_eh_readiness(archetype, pack_overrides=pack_overrides)
        except HTTPException as exc:
            assert exc.status_code == 422
            return exc.detail

    return run


def test_the_pack_constant_is_not_the_network_value():
    assert PACK_MW is not None and PACK_MW != 45.0


@VIAS
def test_a_45_mw_network_previews_45_mw(preview, via):
    body = preview(via, _network(45.0))
    assert body["pack_values"]["import_p_nom_mw"] == 45.0
    assert body["import_p_nom_mw"] == 45.0


@VIAS
def test_an_equal_explicit_cap_previews_it(preview, via):
    body = preview(via, _network(45.0), pack_overrides={"import_p_nom_mw": 45.0})
    assert body["pack_values"]["import_p_nom_mw"] == 45.0


@VIAS
@pytest.mark.parametrize("asked", [50.0, 44.0])
def test_a_different_explicit_cap_is_refused(preview, via, asked):
    detail = preview(via, _network(45.0), pack_overrides={"import_p_nom_mw": asked})
    assert isinstance(detail, str), detail
    assert f"{asked:.12g} MW" in detail and "45 MW" in detail


@VIAS
@pytest.mark.parametrize(
    "build, sentence",
    [
        (lambda: _network(0.0), F.CAP_ZERO),
        (lambda: _no_link(_network()), F.CAP_NO_LINK),
    ],
    ids=["zero", "no_link"],
)
def test_no_network_limit_is_said_plainly(preview, via, build, sentence):
    assert preview(via, build()) == sentence


@VIAS
def test_other_archetypes_do_not_fill(preview, via):
    # strong_grid's pack has no import cap: no limit needed, none filled.
    body = preview(via, _network(45.0), archetype="strong_grid")
    assert isinstance(body, dict), body
    assert body["pack_values"]["import_p_nom_mw"] == 45.0  # the Links' own sum
    assert body["pack_values"]["levers"]["import_cap"] is False
    assert isinstance(preview(via, _no_link(_network()), archetype="strong_grid"), dict)


def _direct(n, pack):
    """`eh_readiness` called as master's route called it, with ``pack``,
    encoded as the route encodes its body."""
    from fastapi.encoders import jsonable_encoder

    from models.energy_hub import DEFAULT_EH_BUDGET_SOLVES
    from routers.simulation import _state
    from services.adequacy.eh_readiness import eh_readiness
    from services.adequacy.eh_study import _private_copy

    cfg = _state.get("solver_config")
    return jsonable_encoder(
        eh_readiness(
            _private_copy(n),
            pack,
            budget_solves=DEFAULT_EH_BUDGET_SOLVES,
            stages=None,
            voll=getattr(cfg, "voll", None),
            dtc_attribution=None,
        )
    )


def test_the_whole_preview_runs_on_the_networks_limit(preview, install_network):
    # GK A 57 P2: the pack, not only the label. The preview on a 45 MW network
    # is exactly readiness for a pack capped at 45 MW, and not the pack's own.
    from services.adequacy.eh_study_runner import _PACK_FACTORY, apply_pack_overrides

    n = _network(45.0)
    body = preview("route", n)
    capped = apply_pack_overrides(
        _PACK_FACTORY["weak_flexible"](), {"import_p_nom_mw": 45.0}
    )
    assert body == _direct(n, capped)
    assert body != _direct(n, _PACK_FACTORY["weak_flexible"]())


@pytest.mark.parametrize(
    "build",
    [lambda: _network(45.0), lambda: _no_link(_network())],
    ids=["45mw", "no_link"],
)
def test_strong_grid_preview_is_unchanged(preview, build):
    # GK A 57 P3: no import cap in the pack, so the whole body is master's.
    from services.adequacy.eh_study_runner import _PACK_FACTORY

    n = build()
    body = preview("route", n, archetype="strong_grid")
    assert body == _direct(n, _PACK_FACTORY["strong_grid"]())
