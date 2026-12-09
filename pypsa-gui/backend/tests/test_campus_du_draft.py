"""The campus drafted from a project's DC 14 layout (S2).

The service reads the ``dc_load`` marker's layout (``dc_layout.draft_layout``)
and drafts the deployment units; without a layout, the campus file is
byte-identical to master (pinned as literals taken on master). The two readers
that map one project element to one campus unit refuse a split one.
"""

import hashlib
import json

import numpy as np
import pandas as pd
import pytest
import yaml
from fastapi import HTTPException

import project_templates.eh_templates as T
from db.models import User
from gridspine.producers.campus import SHARED_NOT_SUPPORTED, draft_campus
from gridspine.schema.contracts import ContractError
from services import campus_electrical_service as ce
from services import chat_tools, project_registry
from services import dc_layout as L
from services.template_marker import MARKER_FILE

#: sha256 of the no-layout campus.yaml of each DC template, taken on master
#: (70aa17cc) before DC 14 S2.
MASTER_SHA = {
    "eh_datacenter": "df105acbbee6a59f2e94b5747663bbab22fb37305d5c614c6004886bd7831549",
    "eh_datacenter_staged": "c8dfae9fe3acd2f906c51139a25081827c3c7a10023c3aae9ea381d4b0fab010",
}


def _sha(spec):
    return hashlib.sha256(yaml.safe_dump(spec, sort_keys=False).encode()).hexdigest()


@pytest.mark.parametrize("tid", sorted(MASTER_SHA))
def test_a_no_layout_campus_is_byte_identical_to_master(tid):
    n = T.BUILDERS[tid]()
    assert _sha(draft_campus(n).spec) == MASTER_SHA[tid]
    block = T.dc_load_meta(tid, T.dc_load_spec(tid, {}))
    assert L.draft_layout(block) is None
    null = T.dc_load_meta(tid, T.dc_load_spec(tid, {"layout": None}))
    assert L.draft_layout(null) is None
    assert _sha(draft_campus(n, layout=L.draft_layout(null)).spec) == MASTER_SHA[tid]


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


# ── the project path: service, chat tool and the one-unit readers ────────────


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


def test_the_island_tables_refuse_a_split_unit_rather_than_take_the_last(
    du_project, monkeypatch, tmp_path
):
    import services.adequacy.island_config as ic

    spec = yaml.safe_load(ce.draft(du_project)["campus_yaml"])
    monkeypatch.setattr(ic, "load_island_config", lambda _path: {"units": {}})
    with pytest.raises(ContractError, match=SHARED_NOT_SUPPORTED):
        ce._write_island_tables(du_project, tmp_path, spec, tmp_path / "network.nc")


def test_refreshing_the_ratings_refuses_a_split_unit_rather_than_take_the_last(
    du_project,
):
    from services import campus_island_cuts

    ce.draft(du_project)
    with pytest.raises(HTTPException) as exc:
        campus_island_cuts.refresh_ratings(du_project)
    assert exc.value.status_code == 422 and SHARED_NOT_SUPPORTED in exc.value.detail
