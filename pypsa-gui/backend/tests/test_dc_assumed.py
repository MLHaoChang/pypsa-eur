"""te 20 S2: which DC load fields are still the template's (assumed marks).

Creation stores the fields the body left to the template; a later change of a
field drops it, even to the same value; a project made before the list reads
its marks worked out from the preset, never written back (GK A 41 P1–P6,
C1–C4, D1–D2).
"""

from __future__ import annotations

import json
import pathlib

import pandas as pd
import pytest

from services.dc_assumed import (
    FIELDS,
    assumed_fields,
    drop_changed,
    read_assumed,
    with_assumed,
)
from tests.test_dc_backup import _stage_dc
from tests.test_dc_load_update import _loads, _make, _marker

#: What the DC create form sent before te 20 S2 for an untouched form.
PREFILLED = {
    "eh_datacenter": {
        "pue_at_design": 1.3,
        "architecture": "ac",
        "backup": {"mode": "genset"},
        "phases": [{"cod": "2030-01-01", "it_mw": 36}],
    },
    "eh_datacenter_staged": {
        "pue_at_design": 1.3,
        "architecture": "ac",
        "backup": {"mode": "genset"},
    },
}
#: Each assumed field's key in a create body.
BODY_KEY = {"backup.mode": "backup"}


def _dir(project_row, name) -> pathlib.Path:
    from services import project_registry

    return pathlib.Path(project_registry.project_dir(project_row(name)))


def _stored(project_row, name) -> dict:
    return json.loads((_dir(project_row, name) / "eh_template.json").read_text())


def _restore(project_row, name, edit) -> None:
    path = _dir(project_row, name) / "eh_template.json"
    meta = json.loads(path.read_text())
    edit(meta["dc_load"])
    path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n")


def _put(client, name, body):
    return client.put(f"/api/campus-electrical/{name}/dc-load", json=body)


# ── the helpers ───────────────────────────────────────────────────────────


def test_an_empty_body_leaves_every_field_assumed():
    assert assumed_fields({}) == list(FIELDS)


def test_a_stated_field_is_not_assumed_and_backup_needs_its_mode():
    raw = {"pue_at_design": 1.3, "backup": {"bess": {}}, "phases": []}
    assert assumed_fields(raw) == ["critical_share", "backup.mode", "architecture"]
    assert "backup.mode" not in assumed_fields({"backup": {"mode": "genset"}})


def test_a_change_drops_its_field_and_a_backup_change_only_with_its_mode():
    assumed = list(FIELDS)
    assert drop_changed(assumed, {"pue_at_design": 1.3}) == [
        f for f in FIELDS if f != "pue_at_design"
    ]
    assert drop_changed(assumed, {"backup": {"bess": {}}}) == assumed
    assert "backup.mode" not in drop_changed(assumed, {"backup": {"mode": "genset"}})


@pytest.mark.parametrize(
    "stored",
    [None, "phases", [1, 2], ["pue_at_design", "rack_kw"]],
    ids=["missing", "not-a-list", "not-str", "unknown-field"],
)
def test_a_missing_or_malformed_list_falls_back_with_a_reason(stored):
    preset = {"pue_at_design": 1.3, "critical_share": 0.75, "phases": []}
    spec = {"pue_at_design": 1.5, "critical_share": 0.75, "phases": []}
    block = {"spec": spec} if stored is None else {"spec": spec, "assumed": stored}
    assumed, reason = read_assumed(block, preset)
    assert reason
    assert assumed == ["phases", "critical_share", "backup.mode", "architecture"]


def test_an_empty_list_means_nothing_is_assumed():
    assert read_assumed({"spec": {}, "assumed": []}, {"pue_at_design": 1.3}) == (
        [],
        None,
    )


# ── P1 / C1: an omitted field builds what the prefilled body built ─────────


def _frames(n) -> dict:
    out = {}
    for c in n.components:
        out[c.name] = c.static
        for attr, df in c.dynamic.items():
            if not df.empty:
                out[f"{c.name}.{attr}"] = df
    return out


def _same_network(a, b) -> None:
    fa, fb = _frames(a), _frames(b)
    assert fa.keys() == fb.keys()
    for k in fa:
        pd.testing.assert_frame_equal(fa[k], fb[k], check_exact=True, obj=k)


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_datacenter_staged"])
@pytest.mark.parametrize("omit", [None, *FIELDS])
def test_an_omitted_field_builds_the_network_and_spec_the_form_built(tid, omit):
    from project_templates import eh_templates as T

    before = PREFILLED[tid]
    key = BODY_KEY.get(omit, omit)
    if omit is not None and key not in before:
        pytest.skip(f"{tid}'s form never sent {omit}")
    body = {} if omit is None else {k: v for k, v in before.items() if k != key}
    old = T.dc_load_spec(tid, before)
    new, assumed = T.dc_load_create(tid, body)
    assert omit is None or omit in assumed
    _same_network(T.BUILDERS[tid](load_spec=old), T.BUILDERS[tid](load_spec=new))
    old_meta, new_meta = T.dc_load_meta(tid, old), T.dc_load_meta(tid, new, assumed)
    assert new_meta.pop("assumed") == assumed
    assert new_meta == old_meta


# ── creation (P2, C2, P4) ─────────────────────────────────────────────────


def test_an_untouched_create_stores_every_field_assumed_and_architecture_ac(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    """C2: the create route, which the wizard and the chat tool both call, sets
    an omitted architecture to "ac" (unset before te 20 S2)."""
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_fresh")
    block = _stored(project_row, name)["dc_load"]
    assert block["assumed"] == list(FIELDS)
    assert block["spec"]["architecture"] == "ac"
    marker = _marker(client, name)
    assert marker["assumed"] == list(FIELDS) and "assumed_fallback" not in marker


def test_a_stated_field_is_stored_as_not_assumed(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_stated",
        {"pue_at_design": 1.4},
    )
    assert _stored(project_row, name)["dc_load"]["assumed"] == [
        f for f in FIELDS if f != "pue_at_design"
    ]


def test_a_create_body_carrying_assumed_is_refused(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row
):
    _stage_dc(tmp_path, monkeypatch, "eh_datacenter")
    r = client.post(
        "/api/projects/from_template/eh_datacenter",
        params={"name": "dc_claims"},
        json={"dc_load": {"assumed": []}},
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["field"] == "dc_load.assumed"


def test_a_put_carrying_assumed_is_refused(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_put_claims")
    before = _stored(project_row, name)
    r = _put(client, name, {"assumed": []})
    assert r.status_code == 422, r.text
    assert _stored(project_row, name) == before


# ── updates (P3, C4, P6) ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    "patch, gone",
    [
        ({"pue_at_design": 1.3}, "pue_at_design"),
        ({"critical_share": 0.75}, "critical_share"),
        ({"backup": {"mode": "genset"}}, "backup.mode"),
        ({"architecture": "ac"}, "architecture"),
        ({"phases": [{"it_mw": 36}]}, "phases"),
    ],
)
def test_a_one_key_put_at_the_same_value_drops_only_its_mark(
    client,
    tmp_path,
    monkeypatch,
    tmp_projects_dir,
    project_row,
    session_ctx,
    patch,
    gone,
):
    """C4 among them: "ac" again drops the mark and moves nothing."""
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_one_key")
    ctx = session_ctx(client)
    loads = _loads(ctx)
    r = _put(client, name, patch)
    assert r.status_code == 200, r.text
    assert _stored(project_row, name)["dc_load"]["assumed"] == [
        f for f in FIELDS if f != gone
    ]
    assert _loads(ctx).equals(loads)


def test_a_backup_put_without_the_mode_keeps_its_mark(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.adequacy import dc_backup
    from routers.projects import _eh_templates_module

    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_bess_only")
    d = _dir(project_row, name)
    dc_backup.save_backup(d, _eh_templates_module(), {"augmentation_years": []})
    assert "backup.mode" in _stored(project_row, name)["dc_load"]["assumed"]
    dc_backup.save_backup(d, _eh_templates_module(), {"mode": "genset"})
    assert "backup.mode" not in _stored(project_row, name)["dc_load"]["assumed"]


def test_undo_puts_the_marks_back(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_mark_undo")
    session_ctx(client)
    assert _put(client, name, {"pue_at_design": 1.5}).status_code == 200
    assert "pue_at_design" not in _marker(client, name)["assumed"]
    assert client.post("/api/network/undo").status_code == 200
    session_ctx(client)
    assert _marker(client, name)["assumed"] == list(FIELDS)


@pytest.mark.parametrize("bad", [[{"pue_at_design": 1}], [["phases"]], "all"])
def test_undo_over_a_malformed_stored_list_restores_the_spec_and_leaves_the_list(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, bad
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_bad_undo")
    session_ctx(client)
    _restore(project_row, name, lambda b: b.update(assumed=bad))
    before = _stored(project_row, name)["dc_load"]["spec"]["pue_at_design"]
    assert _put(client, name, {"pue_at_design": 1.5}).status_code == 200
    assert _stored(project_row, name)["dc_load"]["assumed"] == bad
    r = client.post("/api/network/undo")
    assert r.status_code == 200, r.text
    stored = _stored(project_row, name)["dc_load"]
    assert stored["spec"]["pue_at_design"] == before
    assert stored["assumed"] == bad


# ── a project made before the list (C3, P4, P5) ───────────────────────────


def _legacy(meta_block: dict) -> None:
    meta_block.pop("assumed", None)
    meta_block["spec"].pop("architecture", None)


def test_a_legacy_project_reads_its_marks_and_a_put_never_writes_them(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_legacy")
    session_ctx(client)
    _restore(project_row, name, _legacy)
    marker = _marker(client, name)
    assert marker["assumed"] == list(FIELDS)
    assert marker["assumed_fallback"].startswith("legacy")
    # GET → PUT round trip: the computed list is never stored, nor "ac".
    assert (
        _put(
            client, name, {"pue_at_design": marker["spec"]["pue_at_design"]}
        ).status_code
        == 200
    )
    assert _put(client, name, {"pue_at_design": 1.5}).status_code == 200
    stored = _stored(project_row, name)["dc_load"]
    assert "assumed" not in stored and "architecture" not in stored["spec"]
    assert _marker(client, name)["assumed"] == [
        f for f in FIELDS if f != "pue_at_design"
    ]


@pytest.mark.parametrize("bad", ["all", [3], ["pue_at_design", "nope"]])
def test_a_malformed_stored_list_reads_the_fallback_not_a_500(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, bad
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_bad_list")
    _restore(project_row, name, lambda b: b.update(assumed=bad))
    r = client.get(f"/api/projects/{name}/eh_template")
    assert r.status_code == 200, r.text
    block = r.json()["dc_load"]
    # Architecture is set ("ac"), so the fallback does not mark it.
    assert block["assumed"] == [f for f in FIELDS if f != "architecture"]
    assert "legacy" in block["assumed_fallback"]


def test_an_empty_stored_list_marks_nothing(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_none_assumed")
    _restore(project_row, name, lambda b: b.update(assumed=[]))
    block = _marker(client, name)
    assert block["assumed"] == [] and "assumed_fallback" not in block


# ── the single-year phase's start year (D1, D2) ────────────────────────────


def test_an_omitted_phase_is_in_service_from_the_entered_start_year():
    from project_templates import eh_templates as T
    from services.dc_it_energy import phase_in_service

    planning = T.planning_spec("eh_datacenter", {"start_year": 2027, "end_year": 2040})
    spec, assumed = T.dc_load_create("eh_datacenter", {}, planning)
    assert "phases" in assumed
    assert [str(p.cod) for p in spec.phases] == ["2027-01-01"]
    week = T._week(planning)
    assert phase_in_service(spec, week[0].date()).it_mw == 36


def test_a_phase_after_the_modelled_week_is_refused():
    """D2 / D1: the old fixed 2030 COD at a 2027 start was refused at create
    ("no phase is in service"), never built at 0 IT MW."""
    from project_templates import eh_templates as T
    from services.dc_load_profile import DcLoadError

    planning = T.planning_spec("eh_datacenter", {"start_year": 2027, "end_year": 2040})
    with pytest.raises(DcLoadError) as e:
        T.dc_load_create("eh_datacenter", PREFILLED["eh_datacenter"], planning)
    assert e.value.field == "dc_load.phases"


def test_a_single_year_it_load_without_a_cod_takes_the_modelled_weeks_year():
    """D2: the form sends an edited IT load without a COD; the server puts it
    in service from the week's year, so it is never a fixed 2030."""
    from project_templates import eh_templates as T

    planning = T.planning_spec("eh_datacenter", {"start_year": 2027, "end_year": 2040})
    spec, assumed = T.dc_load_create(
        "eh_datacenter", {"phases": [{"it_mw": 30}]}, planning
    )
    assert [(str(p.cod), p.it_mw) for p in spec.phases] == [("2027-01-01", 30)]
    assert "phases" not in assumed
    spec, _ = T.dc_load_create("eh_datacenter", {"phases": [{"it_mw": 30}]})
    assert [str(p.cod) for p in spec.phases] == ["2030-01-01"]


def test_the_chat_create_tool_stores_the_marks_and_architecture_ac(
    client, tmp_projects_dir
):
    """C2, P2: chat's create tool goes through the same handler as the route
    (and the wizard): an omitted architecture is "ac", every field assumed."""
    from services import chat_tools
    from services.pypsa_service import PyPSAService

    out = chat_tools.create_project_from_template(
        "eh_datacenter", "dc_chat_marks", {"dc_load": {}}
    )
    PyPSAService.get_active_context().adoptable = True  # for the session under test
    name = out.get("name") or "dc_chat_marks"
    block = client.get(f"/api/projects/{name}/eh_template").json()["dc_load"]
    assert block["assumed"] == list(FIELDS) and "assumed_fallback" not in block
    assert block["spec"]["architecture"] == "ac"


def test_undo_keeps_a_backup_mode_stated_since_the_undone_edit(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    """The backup setting is not on the undo stack, so its mark stays as now."""
    from routers.projects import _eh_templates_module
    from services.adequacy import dc_backup

    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_undo_backup")
    session_ctx(client)
    assert _put(client, name, {"pue_at_design": 1.5}).status_code == 200
    dc_backup.save_backup(
        _dir(project_row, name), _eh_templates_module(), {"mode": "genset"}
    )
    assert client.post("/api/network/undo").status_code == 200
    session_ctx(client)
    assert _marker(client, name)["assumed"] == [f for f in FIELDS if f != "backup.mode"]


@pytest.mark.parametrize("phases", [[{"cod": "2030-01-01", "it_mw": None}], ["2030"]])
def test_an_unreadable_legacy_spec_marks_nothing_with_a_reason(phases):
    assumed, reason = read_assumed({"spec": {"phases": phases}}, {"phases": []})
    assert assumed == [] and "unreadable" in reason


def test_a_legacy_block_without_spec_or_phases_still_reads_its_marks():
    preset = {"phases": [{"cod": "2030-01-01", "it_mw": 50}], "pue_at_design": 1.3}
    for block in ({}, {"spec": {"pue_at_design": 1.3}}):
        assumed, reason = read_assumed(block, preset)
        assert "unreadable" not in reason
        assert "architecture" in assumed and "phases" not in assumed


class _Tpl:
    """A stand-in template module: records the planning it is asked about."""

    from typing import NamedTuple

    class Planning(NamedTuple):
        years: tuple
        end_year: int

    def __init__(self, fail: bool = False):
        self.fail, self.asked = fail, []

    def dc_load_preset(self, _id, planning):
        self.asked.append(planning)
        if self.fail:
            raise KeyError("no preset")
        return {"phases": [], "pue_at_design": 1.3}


@pytest.mark.parametrize("marker", [{"id": "x"}, {"id": "x", "dc_load": None}])
def test_with_assumed_leaves_a_marker_without_a_dc_block_alone(marker):
    assert with_assumed(marker, _Tpl()) is marker
    assert with_assumed({"dc_load": {"spec": {}}}, None) == {"dc_load": {"spec": {}}}


def test_with_assumed_reads_the_preset_for_the_stored_planning_only_when_it_has_periods():
    tpl = _Tpl()
    with_assumed({"id": "x", "dc_load": {"spec": {}}}, tpl)
    with_assumed({"planning": {"periods": [], "end_year": 2050}, "dc_load": {}}, tpl)
    with_assumed(
        {"planning": {"periods": [2030], "end_year": 2050}, "dc_load": {}}, tpl
    )
    assert tpl.asked == [None, None, tpl.Planning((2030,), 2050)]


def test_with_assumed_names_a_preset_it_could_not_read():
    out = with_assumed({"id": "x", "dc_load": {"spec": {}}}, _Tpl(fail=True))
    assert out["dc_load"]["assumed_fallback"].endswith(
        "; the template's defaults could not be read (KeyError)"
    )
    stored = {"id": "x", "dc_load": {"spec": {}, "assumed": ["phases"]}}
    assert "assumed_fallback" not in with_assumed(stored, _Tpl(fail=True))["dc_load"]


def test_undo_keeps_the_marks_as_they_were_when_only_one_side_has_a_list():
    from services.growth_placeholders import _dc_load_of

    then = {"spec": {}, "assumed": ["pue_at_design", "backup.mode"]}
    assert _dc_load_of({"spec": {}, "assumed": "junk"}, then)["assumed"] == [
        "pue_at_design",
        "backup.mode",
    ]
    assert "assumed" not in _dc_load_of({"spec": {}, "assumed": []}, {"spec": {}})


def test_with_assumed_gives_the_bare_legacy_reason_when_the_preset_reads():
    out = with_assumed({"id": "x", "dc_load": {"spec": {}}}, _Tpl())
    assert (
        out["dc_load"]["assumed_fallback"]
        == "legacy: no stored list (made before te 20)"
    )
