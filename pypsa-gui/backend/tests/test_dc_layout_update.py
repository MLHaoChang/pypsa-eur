# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""DC 14 S3: ``dc_load.layout`` after creation. The layout lives in the campus
electrical net only (owner C1): an edit moves the marker, never the network,
the LP fingerprint, the undo stack or the revision (GK A (54) 8)."""

from __future__ import annotations

import pytest

from tests.test_dc_load_update import _loads, _make, _marker, _state

URL = "/api/campus-electrical/{}/dc-load"


def _nc_bytes(project_row, name):
    from services import project_registry
    from services.campus_electrical_service import NETWORK_FILE

    return (project_registry.project_dir(project_row(name)) / NETWORK_FILE).read_bytes()


@pytest.fixture
def made(client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_du")
    return name, session_ctx(client)


def test_a_layout_only_edit_moves_the_marker_and_nothing_else(
    client, made, project_row
):
    from services import dirty_state
    from services.workflow_tools import _network_input_fingerprint

    name, ctx = made
    nc, fp, loads = (
        _nc_bytes(project_row, name),
        _network_input_fingerprint(ctx),
        _loads(ctx),
    )
    rev, depth = dirty_state.revision(ctx), len(ctx.undo.stack)
    r = client.put(URL.format(name), json={"layout": {}})
    assert r.status_code == 200, r.text
    assert r.json()["series_changed"] is False
    block = _marker(client, name)
    assert block["spec"]["layout"] is not None and block["layout"]["du_count"] >= 1
    # Each asserted on its own: the saved file, the LP inputs, the live series,
    # the revision and the undo stack.
    assert _nc_bytes(project_row, name) == nc
    assert _network_input_fingerprint(ctx) == fp
    assert _loads(ctx).equals(loads)
    assert dirty_state.revision(ctx) == rev
    assert len(ctx.undo.stack) == depth


def test_null_removes_both_the_spec_layout_and_the_resolved_counts(client, made):
    name, _ = made
    assert client.put(URL.format(name), json={"layout": {}}).status_code == 200
    r = client.put(URL.format(name), json={"layout": None})
    assert r.status_code == 200, r.text
    block = _marker(client, name)
    assert "layout" not in block["spec"]
    assert "layout" not in block


def test_an_over_rated_class_is_refused_naming_the_unit_and_class(client, made):
    name, ctx = made
    before = _state(client, ctx, name)
    body = {
        "layout": {
            "du_count": 5,
            "classes": {
                "compute": {"count": 1},
                "support": {},
                "chillers": {},
                "mechanical": {},
            },
        }
    }
    r = client.put(URL.format(name), json=body)
    assert r.status_code == 422, r.text
    d = r.json()["detail"]
    assert d["field"] == "dc_load.layout.classes.compute.count"
    assert "compute in each of the 5 deployment units (du01–du05)" in d["message"]
    after = _state(client, ctx, name)
    assert after[0].equals(before[0]) and after[1:] == before[1:]


@pytest.mark.parametrize("bad", [3, "on", [1]])
def test_a_layout_that_is_not_an_object_is_refused(client, made, bad):
    name, _ = made
    r = client.put(URL.format(name), json={"layout": bad})
    assert r.status_code == 422
    assert r.json()["detail"]["field"] == "dc_load.layout"


def test_an_it_load_edit_re_derives_the_counts(client, made):
    name, _ = made
    assert client.put(URL.format(name), json={"layout": {}}).status_code == 200
    was = _marker(client, name)["layout"]["du_count"]
    it = _marker(client, name)["spec"]["phases"][0]["it_mw"]
    r = client.put(URL.format(name), json={"phases": [{"it_mw": it / 2}]})
    assert r.status_code == 200, r.text
    now = _marker(client, name)["layout"]["du_count"]
    assert now < was
