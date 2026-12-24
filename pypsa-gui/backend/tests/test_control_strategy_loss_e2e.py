# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
# ruff: noqa: F811
"""E8-41 on runs that the campus study made itself: the verdict on the loss of the only transformer,
before and after an apply."""

import pypsa
import pytest

from services import campus_electrical_service as ce
from services import campus_island_verdict as civ
from services import control_strategy as cst
from services import control_strategy_loss as csl
from services import project_registry
from tests.test_campus_island_cuts_e2e import SETTINGS, user_and_db  # noqa: F401
from tests.test_control_strategy_service import hub  # noqa: F401

pytestmark = pytest.mark.slow


def test_the_loss_of_the_only_transformer_before_and_after_an_apply(hub):
    """A weak grid, so that the proposal changes the solar unit's Q control."""
    path = project_registry.project_dir(hub) / "network.nc"
    n = pypsa.Network(str(path))
    n.buses.loc["grid", "eh_sk_mva"] = 60.0
    n.export_to_netcdf(str(path))
    ce.draft(hub, overwrite=True)
    settings = {**SETTINGS, "profile": "eu_rfg_dcc_ce"}

    ce.run(hub, settings)
    run = ce.campus_dir(hub) / "run"
    prop = cst.proposal(hub)
    loss = prop["loss"]
    assert prop["state"] == "ready" and loss["cause"] == "settings"
    assert loss["outages"] == ["GRID-MV-1"]
    # the hub's own check is a seamless one, and it fails (tests/test_campus_island_cuts_e2e.py)
    assert (
        loss["current"]["cause"] == "fails"
        and "(seamless)" in loss["current"]["reason"]
    )
    assert civ.judge(run, only=csl.SUDDEN).fails == civ.judge(run).fails
    assert not civ.judge(run, only=("planned",)).fails & civ.judge(run).fails

    changes = cst.apply(hub)["changes"]
    out_of_date = cst.proposal(hub)
    assert (out_of_date["state"], out_of_date["loss"]) == ("stale", None)

    ce.run(hub, settings)
    after = cst.proposal(hub)
    assert after["loss"]["cause"] == "fails"
    assert after["loss"]["reason"] == after["loss"]["current"]["reason"]
    assert after["applied"]["before"]["verdict"] == "fails"
    kept = {
        (r["name"], r["field"], str(r["old"]), str(r["new"]))
        for r in after["applied"]["rows"]
    }
    assert kept == {
        (c["unit"], c["field"], str(c["from"]), str(c["to"])) for c in changes
    }
