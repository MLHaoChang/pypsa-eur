"""The campus drafted from a project's DC 14 layout (S2).

The service reads the ``dc_load`` marker's layout (``dc_layout.draft_layout``)
and drafts the deployment units; without a layout, the campus file is
byte-identical to master (pinned as literals taken on master). The two readers
that map one project element to one campus unit refuse a split one.
"""

import copy
import hashlib
import json
import math

import numpy as np
import pandas as pd
import pytest
import yaml
from fastapi import HTTPException

import project_templates.eh_templates as T
from db.models import User
from gridspine.ingest.campus import P_EXISTING
from gridspine.producers.campus import draft_campus
from gridspine.schema.contracts import ContractError
from services import campus_electrical_service as ce
from services import chat_tools, project_registry
from services import dc_layout as L
from services.template_marker import MARKER_FILE

#: sha256 of the no-layout campus.yaml of each DC template, taken on master
#: (70aa17cc) before DC 14 S2. The draft has written what stands of each unit
#: (``p_existing_mw``) since then: ``_sha`` leaves it out, and
#: ``test_campus_draft_existing_mw.py`` tests it.
MASTER_SHA = {
    "eh_datacenter": "df105acbbee6a59f2e94b5747663bbab22fb37305d5c614c6004886bd7831549",
    "eh_datacenter_staged": "c8dfae9fe3acd2f906c51139a25081827c3c7a10023c3aae9ea381d4b0fab010",
}


def _sha(spec):
    spec = copy.deepcopy(spec)
    for unit in spec["campus"]["units"].values():
        unit.pop(P_EXISTING, None)
    return hashlib.sha256(yaml.safe_dump(spec, sort_keys=False).encode()).hexdigest()


def _all_assumed(x):
    if isinstance(x, dict):
        return (
            {**x, "source": "assumed"}
            if set(x) == {"value", "source"}
            else {k: _all_assumed(v) for k, v in x.items()}
        )
    return x


def _at_the_old_pf(spec):
    """The three changes since the hashes were taken: every load had 0.98 then (LOAD-PF-1), every value was marked
    "assumed" (E7-07), and no branch had a build year (E3-14; here each stands from the first period on)."""
    spec = _all_assumed(spec)
    for block in ("transformers", "cables"):
        for branch in (spec["campus"].get(block) or {}).values():
            assert branch.pop("build_year", {"value": 0})["value"] == 0
            assert "lifetime" not in branch
    for unit in spec["campus"]["units"].values():
        if unit["kind"] == "load":
            assert unit["pf"] == {"value": 0.95, "source": "assumed"}
            unit["pf"]["value"] = 0.98
    return spec


@pytest.mark.parametrize("tid", sorted(MASTER_SHA))
def test_a_no_layout_campus_is_byte_identical_to_master(tid):
    n = T.BUILDERS[tid]()
    assert _sha(_at_the_old_pf(draft_campus(n).spec)) == MASTER_SHA[tid]
    block = T.dc_load_meta(tid, T.dc_load_spec(tid, {}))
    assert L.draft_layout(block) is None
    null = T.dc_load_meta(tid, T.dc_load_spec(tid, {"layout": None}))
    assert L.draft_layout(null) is None
    again = draft_campus(n, layout=L.draft_layout(null)).spec
    assert _sha(_at_the_old_pf(again)) == MASTER_SHA[tid]


def test_draft_layout_carries_the_resolved_counts_and_the_split_fractions():
    spec = T.dc_load_spec("eh_datacenter", {"layout": {}})
    block = T.dc_load_meta("eh_datacenter", spec)
    lay = L.draft_layout(block)
    r = block["layout"]
    assert sorted(lay["units"]) == sorted([*r["units"], "core"])
    du01 = lay["units"]["du01"]
    assert {c: du01[c]["count"] for c in du01} == {
        c: r["du"][c]["count"] for c in r["du"]
    }
    assert {c: lay["units"]["core"][c]["count"] for c in lay["units"]["core"]} == {
        c: r["core"][c]["count"] for c in r["core"]
    }
    n_du = r["du_count"]
    sh = spec.layout.shares
    # the fractions are the spec's shares, written out (not split re-summed)
    assert du01["compute"]["loads"] == {"it_load": pytest.approx(1 / n_du)}
    assert du01["chillers"]["loads"]["cooling"] == pytest.approx(
        sh.chiller_share * (1 - sh.core_share) / n_du
    )
    assert lay["units"]["core"]["support"]["loads"] == {
        "cooling": pytest.approx((1 - sh.mech_share) * sh.core_share),
        "offices": 1.0,
    }
    assert lay["feeder_km"] == spec.layout.feeder.length_km
    assert du01["compute"]["mva"] == spec.layout.classes["compute"].mva


def test_a_marker_layout_without_its_counts_is_refused_by_name():
    block = T.dc_load_meta(
        "eh_datacenter", T.dc_load_spec("eh_datacenter", {"layout": {}})
    )
    del block["layout"]
    with pytest.raises(L.DcLayoutError, match="no resolved counts"):
        L.draft_layout(block)
    block = T.dc_load_meta(
        "eh_datacenter", T.dc_load_spec("eh_datacenter", {"layout": {}})
    )
    del block["layout"]["du"]["compute"]
    with pytest.raises(L.DcLayoutError, match="cannot be read"):
        L.draft_layout(block)


@pytest.mark.parametrize("bad", [1.7, True, 0, 100, "2"])
def test_a_stored_count_that_is_not_a_whole_number_is_refused_not_truncated(bad):
    block = T.dc_load_meta(
        "eh_datacenter", T.dc_load_spec("eh_datacenter", {"layout": {}})
    )
    block["layout"]["du"]["compute"]["count"] = bad
    with pytest.raises(
        L.DcLayoutError, match="du.compute.count must be a whole number"
    ):
        L.draft_layout(block)
    block = T.dc_load_meta(
        "eh_datacenter", T.dc_load_spec("eh_datacenter", {"layout": {}})
    )
    block["layout"]["du_count"] = bad
    with pytest.raises(L.DcLayoutError, match="du_count must be a whole number"):
        L.draft_layout(block)


def test_s1_s_share_bound_drafts_through_the_seam():
    """Chiller + mech at S1's 1 + 1e-9 bound is accepted at create and drafts;
    the seam's own 1e-9 check on each source's sum still holds there."""
    shares = {"chiller_share": 0.75, "mech_share": 0.25 + 1e-9}
    spec = T.dc_load_spec("eh_datacenter", {"layout": {"shares": shares}})
    block = T.dc_load_meta("eh_datacenter", spec)
    lay = L.draft_layout(block)
    du01 = lay["units"]["du01"]
    assert du01["support"]["loads"]["cooling"] == 0.0
    n = T.BUILDERS["eh_datacenter"](load_spec=spec)
    units = draft_campus(n, layout=lay).spec["campus"]["units"]
    assert not [
        u
        for u in units.values()
        if u["bus"].endswith("_SUP1") and u["bus"].startswith("DU")
    ]


@pytest.mark.parametrize("stands", [True, False])
def test_a_split_storage_unit_says_what_of_it_stands(stands):
    """Its share of the element's: all of a battery that costs nothing, none of one that is bought."""
    spec = T.dc_load_spec("eh_datacenter", {"layout": {}})
    lay = L.draft_layout(T.dc_load_meta("eh_datacenter", spec))
    n = T.BUILDERS["eh_datacenter"](load_spec=spec)
    n.storage_units.loc["ups_battery", "p_nom_extendable"] = False
    n.storage_units.loc["ups_battery", "overnight_cost"] = 0.0 if stands else 1e5
    units = draft_campus(n, layout=lay).spec["campus"]["units"].values()
    split = [u for u in units if u.get("pypsa_name") == "ups_battery"]
    assert len(split) > 1
    for u in split:
        want = u["p_mw"]["value"] if stands else 0.0
        assert u[P_EXISTING]["value"] == pytest.approx(want)


@pytest.mark.parametrize("block", [None, [], {}, {"spec": None}, {"spec": {}}])
def test_a_block_without_a_layout_spec_drafts_lumped(block):
    assert L.draft_layout(block) is None


def test_a_stored_count_at_the_upper_bound_is_accepted():
    block = T.dc_load_meta(
        "eh_datacenter", T.dc_load_spec("eh_datacenter", {"layout": {}})
    )
    block["layout"]["du"]["support"]["count"] = 99
    block["layout"]["du_count"] = 99
    lay = L.draft_layout(block)
    assert lay["units"]["du99"]["support"]["count"] == 99


# ── the project path: service, chat tool and the split-unit readers ──────────


def _solved_template():
    n = T.BUILDERS["eh_datacenter"](
        load_spec=T.dc_load_spec("eh_datacenter", {"layout": {}})
    )
    n.storage_units_t.p = pd.DataFrame(
        {"ups_battery": np.full(len(n.snapshots), 0.1)}, index=n.snapshots
    )
    return n


@pytest.fixture
def du_project(_auth_db, seeded_identity):
    _engine, session_local = _auth_db
    with session_local() as db:
        user = db.get(User, seeded_identity["user_id"])
        row = project_registry.create_root(db, user, "DU Hub")
        d = project_registry.ensure_project_dir(row)
        _solved_template().export_to_netcdf(str(d / "network.nc"))
        spec = T.dc_load_spec("eh_datacenter", {"layout": {}})
        (d / MARKER_FILE).write_text(
            json.dumps({"dc_load": T.dc_load_meta("eh_datacenter", spec)})
        )
        yield row


def _expected_counts(block):
    r = block["layout"]
    per_du = sum(c["count"] for c in r["du"].values())
    core = sum(c["count"] for c in r["core"].values())
    return r["du_count"], per_du, core


def test_the_chat_draft_tool_drafts_the_marker_s_units(du_project):
    out = chat_tools.DISPATCHERS["campus_draft_campus"](project_id="DU Hub")
    c = yaml.safe_load(out["campus_yaml"])["campus"]
    block = json.loads(
        (project_registry.project_dir(du_project) / MARKER_FILE).read_text()
    )["dc_load"]
    n_du, per_du, core = _expected_counts(block)
    lumped = draft_campus(_solved_template()).spec["campus"]
    assert (
        len(c["transformers"]) == len(lumped["transformers"]) - 1 + n_du * per_du + core
    )
    assert len(c["buses"]) == len(lumped["buses"]) - 1 + n_du * (1 + per_du) + 1 + core
    assert len(c["cables"]) == len(lumped.get("cables", {})) + n_du + 1


def _with_island(project, n=None):
    """The project with the template's island sidecar and a varying UPS
    dispatch and state of charge, drafted as deployment units; its spec."""
    from services.adequacy.island_config import SIDECAR_NAME

    d = project_registry.project_dir(project)
    n = n if n is not None else _solved_template()
    hours = np.arange(len(n.snapshots))
    n.storage_units_t.p = pd.DataFrame(
        {"ups_battery": 0.5 * np.sin(hours / 5.0)}, index=n.snapshots
    )
    n.storage_units_t.state_of_charge = pd.DataFrame(
        {"ups_battery": 5.0 + 2.0 * np.cos(hours / 7.0)}, index=n.snapshots
    )
    n.export_to_netcdf(str(d / "network.nc"))
    (d / SIDECAR_NAME).write_text(json.dumps(T.ISLAND_CONFIG["eh_datacenter"]))
    return yaml.safe_load(ce.draft(project, overwrite=True)["campus_yaml"])


def test_the_island_tables_give_each_split_unit_its_share_of_the_element(
    du_project, tmp_path
):
    """DC 14b: the per-unit island table of a campus drafted as deployment
    units sums back, at every hour, to the element's row read from the
    solved network, each split unit carrying its pypsa_share of it."""
    from gridspine.schema.island import validate_island_config
    from services.adequacy.island_config import ISLAND_UNIT_HOURLY_CSV
    from services.solver.island import island_hourly

    spec = _with_island(du_project)
    nc = project_registry.project_dir(du_project) / "network.nc"
    ce._write_island_tables(
        du_project, tmp_path, spec, nc, ce._island_settings(du_project)
    )
    table = pd.read_csv(tmp_path / ISLAND_UNIT_HOURLY_CSV)
    assert not (tmp_path / "island_reserve.json").exists()  # this plan held none
    island = validate_island_config(T.ISLAND_CONFIG["eh_datacenter"])
    island["f_hz"] = 50.0
    net = ce.cs.load_solved_network(nc)
    lumped, _ = island_hourly(net, island)
    ups = {
        uid: u["pypsa_share"]
        for uid, u in spec["campus"]["units"].items()
        if u.get("pypsa_name") == "ups_battery"
    }
    assert len(ups) > 1 and math.isclose(sum(ups.values()), 1.0)
    assert "ups_battery" not in set(table["unit_id"])
    want = (
        lumped[lumped["unit_id"] == "ups_battery"]
        .set_index(["period", "hour"])
        .sort_index()
    )
    rows = table[table["unit_id"].isin(ups)]
    for col in ("soc_start_mwh", "p_ups_it_mw"):
        got = rows.groupby(["period", "hour"])[col].sum().sort_index()
        assert len(got) == len(want) == len(net.snapshots)
        assert got.to_numpy() == pytest.approx(want[col].to_numpy(), rel=1e-6, abs=1e-9)
        for uid, share in ups.items():
            mine = (
                rows[rows["unit_id"] == uid].set_index(["period", "hour"]).sort_index()
            )
            assert mine[col].to_numpy() == pytest.approx(
                want[col].to_numpy() * share, rel=1e-6, abs=1e-9
            )
    assert np.ptp(want["soc_start_mwh"].to_numpy()) > 0


def test_what_the_plan_held_goes_with_the_island_tables_and_leaves_with_them(
    du_project, tmp_path
):
    """E3-10: from the saved network to the run; a later plan without it leaves no old file."""
    from services.solver.island import RESERVE_META

    held = {"seconds": 60.0, "needed_s": 20.0, "for": "the event settles"}
    held |= {"loss_mw": {"None": 0.025}, "loss_assumed": True}
    n = _solved_template()
    n.meta[RESERVE_META] = held
    spec = _with_island(du_project, n)
    nc = project_registry.project_dir(du_project) / "network.nc"
    ce._write_island_tables(
        du_project, tmp_path, spec, nc, ce._island_settings(du_project)
    )
    path = tmp_path / "island_reserve.json"
    assert json.loads(path.read_text()) == held
    assert ce.cs._plan_reserve(tmp_path, [2030]) == held
    n = ce.cs.load_solved_network(nc)
    del n.meta[RESERVE_META]
    n.export_to_netcdf(str(nc))
    ce._write_island_tables(
        du_project, tmp_path, spec, nc, ce._island_settings(du_project)
    )
    assert not path.exists()


def _units_of(project, name):
    return {
        uid: u
        for uid, u in yaml.safe_load(
            (ce.campus_dir(project) / ce.CAMPUS_FILE).read_text()
        )["campus"]["units"].items()
        if u.get("pypsa_name") == name
    }


def test_refreshing_the_ratings_refreshes_each_split_unit_by_its_share(du_project):
    """DC 14b: after a re-solve sizes the UPS up by half, each split unit's
    rating grows by its own share of it, matched by campus id, never set to
    the lumped rating; the other units keep theirs."""
    from services import campus_island_cuts

    _with_island(du_project)
    before = _units_of(du_project, "ups_battery")
    others = {
        k: v
        for k, v in yaml.safe_load(
            (ce.campus_dir(du_project) / ce.CAMPUS_FILE).read_text()
        )["campus"]["units"].items()
        if v.get("pypsa_name") != "ups_battery"
    }
    n = _solved_template()
    p0 = float(n.storage_units.at["ups_battery", "p_nom"])
    n.storage_units.at["ups_battery", "p_nom"] = 1.5 * p0  # the re-solve
    n.export_to_netcdf(str(project_registry.project_dir(du_project) / "network.nc"))
    changed = campus_island_cuts.refresh_ratings(du_project)
    after = _units_of(du_project, "ups_battery")
    assert set(after) == set(before) and len(after) > 1
    for uid, u in after.items():
        share = u["pypsa_share"]
        assert u["p_mw"]["value"] == pytest.approx(1.5 * p0 * share)
        assert u["p_mw"]["value"] == pytest.approx(1.5 * before[uid]["p_mw"]["value"])
        assert u["e_mwh"]["value"] == pytest.approx(1.5 * before[uid]["e_mwh"]["value"])
    assert {c["unit"] for c in changed} == set(after)
    assert not [c for c in changed if c.get("added") is not None]
    assert {
        k: v
        for k, v in yaml.safe_load(
            (ce.campus_dir(du_project) / ce.CAMPUS_FILE).read_text()
        )["campus"]["units"].items()
        if v.get("pypsa_name") != "ups_battery"
    } == others


def test_refreshing_the_ratings_refuses_a_split_the_layout_no_longer_draws(
    du_project,
):
    from services import campus_island_cuts

    _with_island(du_project)
    path = ce.campus_dir(du_project) / ce.CAMPUS_FILE
    spec = yaml.safe_load(path.read_text())
    ups = sorted(_units_of(du_project, "ups_battery"))
    gone = ups[-1]
    del spec["campus"]["units"][gone]
    for uid in ups[:-1]:  # whole shares, one unit fewer than the layout draws
        spec["campus"]["units"][uid]["pypsa_share"] = 1.0 / (len(ups) - 1)
    path.write_text(yaml.safe_dump(spec, sort_keys=False))
    with pytest.raises(HTTPException) as exc:
        campus_island_cuts.refresh_ratings(du_project)
    assert exc.value.status_code == 422
    assert "draft the campus again" in exc.value.detail and gone in exc.value.detail
    assert yaml.safe_load(path.read_text()) == spec


def test_refreshing_the_ratings_refuses_a_split_at_other_shares(du_project):
    """Same unit ids, other shares (still summing to 1): refused, nothing written."""
    from services import campus_island_cuts

    _with_island(du_project)
    path = ce.campus_dir(du_project) / ce.CAMPUS_FILE
    spec = yaml.safe_load(path.read_text())
    a, b = sorted(_units_of(du_project, "ups_battery"))[:2]
    units = spec["campus"]["units"]
    units[a]["pypsa_share"] += 0.05
    units[b]["pypsa_share"] -= 0.05
    path.write_text(yaml.safe_dump(spec, sort_keys=False))
    text = path.read_text()
    with pytest.raises(HTTPException) as exc:
        campus_island_cuts.refresh_ratings(du_project)
    assert exc.value.status_code == 422 and "draft the campus again" in exc.value.detail
    assert path.read_text() == text


def _split(shares):
    return {
        f"U{k}": {
            "kind": "bess",
            "pypsa_name": "bess",
            **({} if s is None else {"pypsa_share": s}),
        }
        for k, s in enumerate(shares)
    }


def test_the_split_map_gives_each_unit_its_share():
    got = ce.cs.units_by_pypsa_name(
        {
            **_split([0.3, 0.7]),
            "G": {"kind": "genset", "pypsa_name": "g"},
            "X": {"kind": "load"},
        }
    )
    assert got == {"bess": [("U0", 0.3), ("U1", 0.7)], "g": [("G", 1.0)]}


@pytest.mark.parametrize(
    "shares,words",
    [
        ([0.5, None], "not each carries"),
        ([None, None], "not each carries"),
        ([0.3, 0.6], "sum to"),
        ([0.5, 0.5, 0.2], "sum to"),
        ([0.4], "sum to"),
    ],
)
def test_a_split_without_whole_shares_is_refused_not_read_at_one(shares, words):
    """GK A (49) B14-1: a missing share is never read as 1.0, which would
    count the element once per unit."""
    with pytest.raises(ContractError, match=words) as exc:
        ce.cs.units_by_pypsa_name(_split(shares))
    assert "'bess'" in str(exc.value) and "U0" in str(exc.value)


def test_the_island_readers_no_longer_take_one_unit_per_element():
    """GK A (49) B14-6: the island tables and the ratings refresh read the
    split map; the one-unit map's refusal cannot come back unnoticed."""
    import inspect

    from services import campus_island_cuts, campus_island_tuning

    for fn in (
        ce._write_island_tables,
        campus_island_cuts.refresh_ratings,
        campus_island_tuning._plan_apply,
    ):
        src = inspect.getsource(fn)
        assert "unit_id_by_pypsa_name" not in src and "units_by_pypsa_name" in src, (
            fn.__name__
        )


def test_refreshing_the_ratings_refuses_a_split_under_other_unit_ids(du_project):
    """Same count, same shares, one unit renamed: refused, nothing written."""
    from services import campus_island_cuts

    _with_island(du_project)
    path = ce.campus_dir(du_project) / ce.CAMPUS_FILE
    spec = yaml.safe_load(path.read_text())
    old = sorted(_units_of(du_project, "ups_battery"))[0]
    spec["campus"]["units"]["RENAMED_S1"] = spec["campus"]["units"].pop(old)
    path.write_text(yaml.safe_dump(spec, sort_keys=False))
    text = path.read_text()
    with pytest.raises(HTTPException) as exc:
        campus_island_cuts.refresh_ratings(du_project)
    assert exc.value.status_code == 422 and "RENAMED_S1" in exc.value.detail
    assert path.read_text() == text


def test_refreshing_the_ratings_refuses_a_split_whose_shares_do_not_sum(du_project):
    from services import campus_island_cuts

    _with_island(du_project)
    path = ce.campus_dir(du_project) / ce.CAMPUS_FILE
    spec = yaml.safe_load(path.read_text())
    del spec["campus"]["units"][sorted(_units_of(du_project, "ups_battery"))[-1]]
    path.write_text(yaml.safe_dump(spec, sort_keys=False))
    text = path.read_text()
    with pytest.raises(HTTPException) as exc:
        campus_island_cuts.refresh_ratings(du_project)
    assert exc.value.status_code == 422
    assert "refreshing the ratings" in exc.value.detail and "sum to" in exc.value.detail
    assert path.read_text() == text


def test_refreshing_the_ratings_refuses_a_layout_it_cannot_draft(du_project):
    from services import campus_island_cuts

    _with_island(du_project)
    d = project_registry.project_dir(du_project)
    marker = json.loads((d / MARKER_FILE).read_text())
    marker["dc_load"]["layout"]["du_count"] = 1.5
    (d / MARKER_FILE).write_text(json.dumps(marker))
    path = ce.campus_dir(du_project) / ce.CAMPUS_FILE
    text = path.read_text()
    with pytest.raises(HTTPException) as exc:
        campus_island_cuts.refresh_ratings(du_project)
    assert exc.value.status_code == 422
    assert (
        "refreshing the ratings" in exc.value.detail
        and "whole number" in exc.value.detail
    )
    assert path.read_text() == text


@pytest.mark.parametrize(
    "bad", [float("nan"), float("inf"), 0.0, -0.5, 1.5, True, "0.5"]
)
def test_a_share_that_is_not_a_number_in_0_1_is_refused(bad):
    """GK A (49) note: a NaN share fails every comparison, so the sum check
    alone would let it through; each share is checked on its own first."""
    units = _split([0.5, 0.5])
    units["U1"]["pypsa_share"] = bad
    with pytest.raises(ContractError, match="U1.pypsa_share must be a number"):
        ce.cs.units_by_pypsa_name(units)


def test_an_island_edit_reaches_every_part_of_a_split_ups(du_project):
    """Each deployment unit's UPS carries the one island entry of the element it was split from."""
    _with_island(du_project)
    path = ce.campus_dir(du_project) / ce.CAMPUS_FILE

    def walk_in():
        units = yaml.safe_load(path.read_text())["campus"]["units"].values()
        return [u["island"]["walk_in_s"]["value"] for u in units if u["kind"] == "ups"]

    old = walk_in()
    assert len(old) > 1 and len(set(old)) == 1
    config = ce.get_island(du_project)["config"]
    (ups,) = [k for k, u in config["units"].items() if u["kind"] == "ups"]
    ce.patch_island(du_project, {"units": {ups: {"walk_in_s": old[0] + 5.0}}})
    assert walk_in() == [old[0] + 5.0] * len(old)
    assert ce.get_state(du_project)["island_notes"] == []
    ce.patch_island(du_project, {"units": {ups: {"walk_in_s": old[0]}}})
    assert walk_in() == old


def test_the_run_keeps_whether_the_plan_holds_the_reserves(du_project, tmp_path):
    """From the saved network, which another process reads."""
    from services.solver import held_reserves as H

    n = _solved_template()
    n.meta[H.META_KEY] = {"state": H.NOT_HELD, "why": "x"}
    spec = _with_island(du_project, n)
    nc = project_registry.project_dir(du_project) / "network.nc"
    settings = ce._island_settings(du_project)
    ce._write_island_tables(du_project, tmp_path, spec, nc, settings)
    assert H.said_of_run(tmp_path) == f"{H.NOT_HELD_TEXT} Why: X."
    n = ce.cs.load_solved_network(nc)
    del n.meta[H.META_KEY]
    n.export_to_netcdf(str(nc))
    ce._write_island_tables(du_project, tmp_path, spec, nc, settings)
    assert H.said_of_run(tmp_path) == H.UNKNOWN_TEXT
