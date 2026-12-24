# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The unit size a user enters on a plant's form: kept in the settings, counted by the studies (E4-56)."""

import json
import pathlib

import pypsa
import pytest

from project_templates.eh_templates import ISLAND_CONFIG
from services.adequacy.island_config import SIDECAR_NAME
from services.adequacy.link_supply import sampled_fleet

URL = "/api/simulation/unit_size/Generator/"


def _net():
    n = pypsa.Network()
    n.set_snapshots(range(24))
    n.add("Bus", ["site", "gas"], carrier=["AC", "gas"])
    n.add("Load", "load", bus="site", p_set=30.0)
    rate = {"outage_rate_value": 0.1, "outage_rate_basis": "FOR", "mttr_hours": 50.0}
    n.add("Generator", "plant", bus="site", carrier="gas", p_nom=40.0, **rate)
    n.add("Generator", "well", bus="gas", carrier="gas", p_nom=500.0)
    n.add("Link", "turbine", bus0="gas", bus1="site", p_nom=50.0, efficiency=0.4, **rate)  # fmt: skip
    return n


@pytest.fixture
def site(client, install_network):
    install_network(_net())
    return client


def _put(client, value, was=None, url=URL + "plant"):
    return client.put(url, json={"unit_mw": value, "was": was})


@pytest.fixture
def ctx(site, session_ctx):
    return session_ctx(site)


def _config(ctx):
    return ctx.solver_state["solver_config"]


def test_without_a_size_the_plant_is_one_unit_and_the_answer_says_it_is_assumed(site):
    got = site.get(URL + "plant").json()
    assert (got["unit_mw"], got["units"], got["assumed"], got["counted"]) == (
        None,
        1,
        True,
        True,
    )
    assert got["elsewhere"] == [] and got["problem"] is None


def test_an_entered_size_splits_the_plant_in_the_studies(site, ctx):
    got = _put(site, 10.0).json()
    assert (got["unit_mw"], got["units"], got["assumed"]) == (10.0, 4, False)
    units = {u.name: u for u in sampled_fleet(ctx.network, cfg=_config(ctx)).units}
    assert units["plant"].shares == (0.25,) * 4
    assert units["link:turbine"].shares == ()


def test_a_link_is_split_by_the_mw_it_takes_in(site):
    got = _put(site, 25.0, url="/api/simulation/unit_size/Link/turbine").json()
    assert (got["capacity_mw"], got["units"]) == (50.0, 2)


def test_no_size_takes_it_out_again_and_leaves_the_others(site, ctx):
    _put(site, 10.0)
    _put(site, 25.0, url="/api/simulation/unit_size/Link/turbine")
    assert _put(site, None, was=10.0).json()["unit_mw"] is None
    assert _config(ctx).firm_power_unit_mw == {"turbine": 25.0}


@pytest.mark.parametrize("bad", [0, -1, "a"])
def test_a_size_that_is_no_number_above_zero_is_refused(site, ctx, bad):
    assert _put(site, bad).status_code == 422
    assert _config(ctx).firm_power_unit_mw == {}


def test_a_size_changed_elsewhere_is_not_written_over(site, ctx):
    _put(site, 10.0)
    answer = _put(site, 20.0, was=None)
    assert answer.status_code == 409
    assert answer.json()["detail"]["code"] == "unit_size_changed"
    assert _config(ctx).firm_power_unit_mw == {"plant": 10.0}


def test_another_entered_size_is_shown_with_its_place_and_what_is_wrong(site, ctx):
    ctx.network.generators.loc["plant", "p_nom_mod"] = 20.0
    got = _put(site, 10.0).json()
    assert got["elsewhere"] == [
        {
            "place": "the asset's build step",
            "mw": 20.0,
            "assumed": False,
        }
    ]
    assert "10 MW in the Unit size field and 20 MW in the asset's build step" in got["problem"]  # fmt: skip
    assert got["units"] is None


def test_the_size_of_the_island_settings_is_shown(site, ctx, tmp_path):
    ctx.storage_dir = str(tmp_path)
    island = ISLAND_CONFIG["eh_datacenter"]
    genset = island["units"]["genset_new"]
    assert genset["unit_mw"] == {"value": 10.0, "source": "assumed"}
    island = {**island, "units": {**island["units"], "plant": genset}}
    (tmp_path / SIDECAR_NAME).write_text(json.dumps(island))
    answer = site.get(URL + "plant")
    assert answer.status_code == 200, answer.text
    got = answer.json()
    assert (got["units"], got["assumed"]) == (4, True)
    assert got["elsewhere"] == [
        {"place": "the island settings", "mw": 10.0, "assumed": True}
    ]


def test_an_asset_the_studies_do_not_draw_outages_for_says_so(site):
    assert site.get(URL + "well").json()["counted"] is False


def test_unknown_assets_and_classes_are_refused(site):
    assert site.get(URL + "nothing").status_code == 404
    assert _put(site, 10.0, url=URL + "nothing").status_code == 404
    assert site.get("/api/simulation/unit_size/Load/load").status_code == 400


def test_a_renamed_plant_keeps_its_size(site, ctx):
    _put(site, 10.0)
    row = {"name": "plant 2", "bus": "site"}
    assert site.put("/api/network/generators/plant", json=row).status_code == 200
    assert _config(ctx).firm_power_unit_mw == {"plant 2": 10.0}


def test_a_name_another_class_still_has_keeps_the_size(site, ctx):
    n = ctx.network
    n.add("StorageUnit", "plant", bus="site", p_nom=1.0)
    _put(site, 10.0)
    row = {"name": "plant 2", "bus": "site"}
    assert site.put("/api/network/generators/plant", json=row).status_code == 200
    assert _config(ctx).firm_power_unit_mw == {"plant": 10.0}


def test_a_deleted_plant_takes_its_size_along(site, ctx):
    _put(site, 10.0)
    assert site.delete("/api/network/generators/plant").status_code == 204
    assert not _config(ctx).firm_power_unit_mw


def test_a_bus_deleted_with_its_plant_takes_the_size_along(site, ctx):
    _put(site, 10.0)
    assert site.delete("/api/network/buses/site/cascade").status_code == 204
    assert not _config(ctx).firm_power_unit_mw


def test_a_link_of_the_same_name_is_said_to_share_the_size(site, ctx):
    assert _put(site, 10.0).json()["also"] == []
    ctx.network.add("Link", "plant", bus0="site", bus1="site", p_nom=5.0)
    assert _put(site, 20.0, was=10.0).json()["also"] == ["Link"]


def test_only_what_the_studies_draw_outages_for_is_counted(site, ctx):
    from services.adequacy.slack import SLACK_CARRIERS

    n = ctx.network
    n.add("Generator", "__voll_load", bus="site", p_nom=1.0)
    n.add("Generator", "shed", bus="site", carrier=sorted(SLACK_CARRIERS)[0], p_nom=1.0)
    n.add("Link", "heater", bus0="site", bus1="gas", p_nom=1.0)

    def counted(component, name):
        url = f"/api/simulation/unit_size/{component}/{name}"
        return site.get(url).json()["counted"]

    assert counted("Generator", "plant") and counted("Link", "turbine")
    for name in ("well", "__voll_load", "shed"):
        assert not counted("Generator", name)
    assert not counted("Link", "heater")


def _sizes_after_undo(site, session_ctx):
    assert site.post("/api/network/undo").status_code == 200
    return _config(session_ctx(site)).firm_power_unit_mw  # an undo makes a new context


def test_undoing_a_delete_brings_the_size_back(site, session_ctx):
    _put(site, 10.0)
    _put(site, 25.0, url="/api/simulation/unit_size/Link/turbine")
    assert site.delete("/api/network/generators/plant").status_code == 204
    # What is entered after the step stays: entering a size is no undo step.
    _put(site, 5.0, was=25.0, url="/api/simulation/unit_size/Link/turbine")
    assert _sizes_after_undo(site, session_ctx) == {"turbine": 5.0, "plant": 10.0}
    assert site.get(URL + "plant").json()["units"] == 4


def test_undoing_a_rename_puts_the_size_under_the_old_name(site, session_ctx):
    _put(site, 10.0)
    row = {"name": "plant 2", "bus": "site"}
    assert site.put("/api/network/generators/plant", json=row).status_code == 200
    assert _sizes_after_undo(site, session_ctx) == {"plant": 10.0}


def test_undoing_an_added_plant_takes_its_size_along(site, session_ctx):
    row = {"name": "new", "bus": "site", "carrier": "gas", "p_nom": 20.0}
    assert site.post("/api/network/generators", json=row).status_code == 201
    _put(site, 10.0, url=URL + "new")
    assert not _sizes_after_undo(site, session_ctx)


# ── a size or a settings file that is wrong (Security, #3377) ────────────────

RESULTS = (
    "/api/results/copt",
    "/api/results/fmea_modes",
    "/api/results/mc/elcc_candidates",
)


@pytest.fixture
def saved(site, session_ctx):
    """The site as a saved project: its hub page can be read, and its folder holds the island settings."""
    assert site.post("/api/projects/Site").status_code == 200
    return session_ctx(site)


def _hub(site) -> int:
    return site.get("/api/projects/Site/flow").status_code


@pytest.mark.parametrize("size", [1e-310, 1e-9, 0.0399, 1e308, 40_001.0])
def test_a_size_the_plant_cannot_have_is_refused_before_it_is_stored(site, saved, size):
    answer = _put(site, size)
    assert answer.status_code == 422
    assert answer.json()["detail"]["code"] == "unit_size_unusable"
    assert "Check the unit size" in answer.json()["detail"]["message"]
    assert not _config(saved).firm_power_unit_mw


def test_a_plant_the_solve_still_sizes_can_have_a_unit_above_its_size_today(site, ctx):
    row = ["p_nom", "p_nom_extendable", "p_nom_opt"]
    ctx.network.generators.loc["plant", row] = [0.0, True, 0.01]
    assert _put(site, 20.0).status_code == 200


def test_a_plant_of_no_capacity_yet_can_have_a_unit_size(site, ctx):
    ctx.network.generators.loc["plant", "p_nom"] = 0.0
    assert _put(site, 20.0).status_code == 200


@pytest.mark.parametrize("sizes", [{"plant": 1e-310}, {"plant": 10**400}, {"plant": "ten"}, "ten", [10.0]])  # fmt: skip
def test_a_stored_size_that_cannot_be_used_is_told_and_can_be_repaired(
    site, saved, sizes
):
    """However it came into the settings, every page answers and the form says what is wrong."""
    _config(saved).firm_power_unit_mw = sizes
    assert _hub(site) == 200
    for url in RESULTS:
        assert site.get(url).status_code < 500, url
    got = site.get(URL + "plant")
    assert got.status_code == 200, got.text
    assert "unit size" in got.json()["problem"].lower() and got.json()["units"] is None
    was = sizes.get("plant") if isinstance(sizes, dict) else None
    if was in (None, 1e-310):  # the form can send back what it shows
        assert _put(site, 10.0, was=was).json()["units"] == 4


@pytest.mark.parametrize("content", [b"\xff\xfe\x00", b"{", b"[" * 200_000, b'{"units": 3}', b"3"])  # fmt: skip
def test_island_settings_that_cannot_be_read_are_told(site, saved, content):
    (pathlib.Path(saved.storage_dir) / SIDECAR_NAME).write_bytes(content)
    assert _hub(site) == 200
    for url in RESULTS:
        assert site.get(url).status_code < 500, url
    got = site.get(URL + "plant")
    assert got.status_code == 422, got.text
    assert got.json()["detail"]["code"] == "island_config_invalid"


def test_island_settings_without_permission_are_told(site, saved, monkeypatch):
    from services.adequacy import island_config

    def refuse(_path):
        raise PermissionError(13, "Permission denied", "/a/private/path")

    monkeypatch.setattr(island_config, "load_island_config", refuse)
    assert _hub(site) == 200
    got = site.get(URL + "plant")
    assert got.status_code == 422 and "private" not in got.text
