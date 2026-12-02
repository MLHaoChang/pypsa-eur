"""te 04 slice 2: PUE, critical share, backup mode and architecture are editable after creation.

PUT /api/campus-electrical/{name}/dc-load: the merged spec goes through the
create body's own checks, the facility profile is rewritten on the live
network by the one writer creation uses, and the marker follows, all or
nothing.
"""

from __future__ import annotations


import numpy as np
import pytest

from tests.test_dc_backup import _stage_dc


def _make(client, tmp_path, monkeypatch, tid, name, body=None):
    _stage_dc(tmp_path, monkeypatch, tid)
    r = client.post(
        f"/api/projects/from_template/{tid}",
        params={"name": name},
        json={"dc_load": body or {}},
    )
    assert r.status_code == 200, r.text
    return r.json().get("name", name)


def _loads(ctx):
    p = ctx.network.loads_t.p_set
    return p[["it_load", "cooling"]].copy()


def _marker(client, name):
    return client.get(f"/api/projects/{name}/eh_template").json()["dc_load"]


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_datacenter_staged"])
def test_updating_with_the_same_values_changes_nothing(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, tid
):
    name = _make(client, tmp_path, monkeypatch, tid, "dc_same")
    ctx = session_ctx(client)
    before = _loads(ctx)
    spec = _marker(client, name)["spec"]
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load",
        json={
            "pue_at_design": spec["pue_at_design"],
            "critical_share": spec["critical_share"],
        },
    )
    assert r.status_code == 200, r.text
    assert _loads(ctx).equals(before)


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_datacenter_staged"])
def test_a_pue_change_moves_the_facility_load_and_the_marker(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, tid
):
    name = _make(client, tmp_path, monkeypatch, tid, "dc_pue")
    ctx = session_ctx(client)
    before = _loads(ctx)
    old_rev = __import__("services.dirty_state", fromlist=["x"]).revision(ctx)
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"pue_at_design": 1.5}
    )
    assert r.status_code == 200, r.text
    after = _loads(ctx)
    total = lambda df: df.sum(axis=1)  # noqa: E731
    ratio = total(after).max() / total(before).max()
    assert ratio > 1.05
    assert _marker(client, name)["spec"]["pue_at_design"] == 1.5
    assert __import__("services.dirty_state", fromlist=["x"]).revision(ctx) > old_rev


def test_an_invalid_value_is_refused_and_changes_nothing(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_bad")
    ctx = session_ctx(client)
    before, marker = _loads(ctx), _marker(client, name)
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"critical_share": 1.4}
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["error_kind"] == "dc_load_invalid"
    assert r.json()["detail"]["field"]
    assert _loads(ctx).equals(before) and _marker(client, name) == marker


def test_an_unknown_key_is_refused(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_key")
    r = client.put(f"/api/campus-electrical/{name}/dc-load", json={"it_mw": 3})
    assert (
        r.status_code == 422 and r.json()["detail"]["error_kind"] == "dc_load_invalid"
    )


def test_an_edited_series_is_not_overwritten_without_the_flag(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_edit")
    ctx = session_ctx(client)
    ctx.network.loads_t.p_set["it_load"] = ctx.network.loads_t.p_set["it_load"] * 0.5
    edited = _loads(ctx)
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"pue_at_design": 1.5}
    )
    assert (
        r.status_code == 409 and r.json()["detail"]["error_kind"] == "dc_series_edited"
    )
    assert _loads(ctx).equals(edited)
    assert _marker(client, name)["spec"]["pue_at_design"] != 1.5
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load",
        json={"pue_at_design": 1.5, "overwrite_series": True},
    )
    assert r.status_code == 200, r.text
    assert not _loads(ctx).equals(edited)


def test_a_running_study_refuses_before_any_write(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.pypsa_service import PyPSAService

    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_busy")
    ctx = session_ctx(client)
    before, marker = _loads(ctx), _marker(client, name)
    from fastapi import HTTPException

    def busy(*a, **k):
        raise HTTPException(409, {"error_kind": "study_running"})

    monkeypatch.setattr(
        PyPSAService,
        "refuse_if_study_running",
        classmethod(lambda cls, *a, **k: busy()),
    )
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"pue_at_design": 1.5}
    )
    assert r.status_code == 409
    assert _loads(ctx).equals(before) and _marker(client, name) == marker


def test_undo_restores_the_profile_and_the_marker(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_undo")
    ctx = session_ctx(client)
    before, marker = _loads(ctx), _marker(client, name)
    assert (
        client.put(
            f"/api/campus-electrical/{name}/dc-load", json={"pue_at_design": 1.5}
        ).status_code
        == 200
    )
    r = client.post("/api/network/undo")
    assert r.status_code == 200, r.text
    ctx = session_ctx(client)  # an undo re-keys the project's context
    assert np.allclose(_loads(ctx).to_numpy(), before.to_numpy())
    assert _marker(client, name) == marker


def test_backup_mode_and_architecture_are_stored_without_touching_the_network(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_mode")
    ctx = session_ctx(client)
    before = _loads(ctx)
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load",
        json={"backup": {"mode": "hybrid"}, "architecture": "dc_800v"},
    )
    assert r.status_code == 200, r.text
    spec = _marker(client, name)["spec"]
    assert spec["backup"]["mode"] == "hybrid" and spec["architecture"] == "dc_800v"
    assert _loads(ctx).equals(before)


def test_an_empty_update_is_refused(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_empty")
    r = client.put(f"/api/campus-electrical/{name}/dc-load", json={})
    assert (
        r.status_code == 422 and r.json()["detail"]["error_kind"] == "dc_load_invalid"
    )


def test_a_series_change_needs_the_open_network(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from routers.campus_electrical import _eh_templates
    from services import project_registry
    from services.dc_load_update import DcLoadUpdateError, update_dc_load

    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_closed")
    marker = _marker(client, name)
    project_dir = project_registry.project_dir(project_row(name))
    with pytest.raises(DcLoadUpdateError) as exc:
        update_dc_load(project_dir, _eh_templates(), {"pue_at_design": 1.5}, None)
    assert exc.value.kind == "project_not_open"
    assert _marker(client, name) == marker


def test_a_put_never_rewrites_an_unsaved_foreground_network(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_draft")
    ctx = session_ctx(client)
    before, marker = _loads(ctx), _marker(client, name)
    monkeypatch.setattr(ctx, "loaded_project", None)
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"pue_at_design": 1.5}
    )
    assert (
        r.status_code == 409 and r.json()["detail"]["error_kind"] == "project_not_open"
    )
    assert _loads(ctx).equals(before) and _marker(client, name) == marker


def test_a_study_on_the_projects_own_context_refuses(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from fastapi import HTTPException

    from services.pypsa_service import PyPSAService

    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_own")
    ctx = session_ctx(client)
    before, marker = _loads(ctx), _marker(client, name)

    def refuse(cls, action="", *, ctx=None):
        if ctx is not None:  # only the project's own context is running a study
            raise HTTPException(409, {"error_kind": "study_running"})

    monkeypatch.setattr(PyPSAService, "refuse_if_study_running", classmethod(refuse))
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"backup": {"mode": "hybrid"}}
    )
    assert r.status_code == 409
    assert _loads(ctx).equals(before) and _marker(client, name) == marker


# ── the service on its own: refusals and the all-or-nothing paths ──────────


class _Tpl:
    """The real templates module, with the profile writer replaceable."""

    def __init__(self, real, apply=None):
        self._real, self._apply = real, apply

    def __getattr__(self, name):
        return getattr(self._real, name)

    def apply_dc_profile_to_network(self, n, tid, spec, planning=None):
        if self._apply is None:
            return None  # the series stay as they are: they match the spec
        return self._apply(n, tid, spec, planning)


def _stub_network(columns=("it_load", "cooling")):
    import pandas as pd
    from types import SimpleNamespace

    return SimpleNamespace(
        loads_t=SimpleNamespace(p_set=pd.DataFrame({c: [1.0, 2.0] for c in columns}))
    )


def _service(client, tmp_path, monkeypatch, project_row, name):
    from routers.campus_electrical import _eh_templates
    from services import project_registry

    _make(client, tmp_path, monkeypatch, "eh_datacenter", name)
    return project_registry.project_dir(project_row(name)), _eh_templates()


def test_the_service_refuses_what_it_cannot_apply(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.dc_load_update import DcLoadUpdateError, update_dc_load

    d, tpl = _service(client, tmp_path, monkeypatch, project_row, "dc_svc")
    with pytest.raises(DcLoadUpdateError) as exc:
        update_dc_load(d, tpl, {"backup": "x"})
    assert exc.value.field == "dc_load.backup"
    with pytest.raises(DcLoadUpdateError):
        update_dc_load(d, tpl, {"backup": {"mode": "diesel"}})
    for columns in (("cooling",), ("it_load",)):
        with pytest.raises(DcLoadUpdateError) as exc:
            update_dc_load(d, tpl, {"pue_at_design": 1.5}, _stub_network(columns))
        assert exc.value.kind == "project_not_open"
    # a project that is not a data centre has no spec to change
    other = tmp_path / "plain"
    other.mkdir()
    with pytest.raises(DcLoadUpdateError):
        update_dc_load(other, tpl, {"pue_at_design": 1.5})


def test_a_failed_series_write_puts_the_series_back(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.dc_load_update import update_dc_load

    d, real = _service(client, tmp_path, monkeypatch, project_row, "dc_rb1")
    n = _stub_network()
    before = n.loads_t.p_set.copy()

    def half_write(net, tid, spec, planning):
        net.loads_t.p_set[["it_load", "cooling"]] = 99.0
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        update_dc_load(d, _Tpl(real, half_write), {"pue_at_design": 1.5}, n)
    assert n.loads_t.p_set.equals(before)


def test_a_failed_marker_write_puts_the_series_back(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.adequacy import dc_backup
    from services.dc_load_update import update_dc_load

    d, real = _service(client, tmp_path, monkeypatch, project_row, "dc_rb2")
    n = _stub_network()
    before = n.loads_t.p_set.copy()
    calls = []

    def write(net, tid, spec, planning):
        calls.append(1)
        if len(calls) > 1:  # the first call is the "was it edited" check
            net.loads_t.p_set[["it_load", "cooling"]] = 99.0

    def broken(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(dc_backup, "_write_meta", broken)
    with pytest.raises(OSError):
        update_dc_load(d, _Tpl(real, write), {"pue_at_design": 1.5}, n)
    assert len(calls) == 2 and n.loads_t.p_set.equals(before)
    # a marker-only failure leaves no series to restore and still raises
    with pytest.raises(OSError):
        update_dc_load(d, _Tpl(real, write), {"architecture": "dc_800v"}, n)
    assert n.loads_t.p_set.equals(before)


# ── te 20 slice 1: the IT load (each phase's it_mw) after creation ─────────


def _period(df, year):
    return df.xs(year, level=0)


def _phases_put(client, name, it_mws, **extra):
    return client.put(
        f"/api/campus-electrical/{name}/dc-load",
        json={"phases": [{"it_mw": v} for v in it_mws], **extra},
    )


def _state(client, ctx, name):
    """Everything a refused update must leave as it was (GK A E3)."""
    from services import dirty_state

    return (
        _loads(ctx),
        _marker(client, name),
        dirty_state.revision(ctx),
        len(ctx.undo.stack),
    )


def _same(a, b):
    return a[0].equals(b[0]) and a[1:] == b[1:]


def test_an_it_load_change_scales_the_single_year_load_by_the_ratio(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_it")
    ctx = session_ctx(client)
    before = _loads(ctx)
    old_it = _marker(client, name)["spec"]["phases"][0]["it_mw"]
    depth = len(ctx.undo.stack)
    r = _phases_put(client, name, [old_it * 0.5])
    assert r.status_code == 200, r.text
    assert r.json()["series_changed"] is True
    # The facility load is linear in the IT load: every hour of both series
    # halves, not only the peak (a non-flat series, so a write without the
    # scaling fails).
    assert before["it_load"].std() > 0
    assert np.allclose(_loads(ctx).to_numpy(), before.to_numpy() * 0.5)
    assert _marker(client, name)["spec"]["phases"][0]["it_mw"] == old_it * 0.5
    assert len(ctx.undo.stack) == depth + 1


@pytest.mark.parametrize("i", [0, 1, 2])
def test_a_phase_change_moves_exactly_the_periods_it_is_in_service(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, i
):
    """Phases are totals in service from their COD; a period takes the phase
    in service by its year end. The staged template's create check asks one
    phase per period, so phase i is in service in period i only (GK A E1)."""
    from services.dc_it_energy import phase_in_service
    from services.adequacy.dc_backup import project_spec
    from routers.campus_electrical import _eh_templates
    from services import project_registry
    from datetime import date

    name = _make(client, tmp_path, monkeypatch, "eh_datacenter_staged", f"dc_ph{i}")
    ctx = session_ctx(client)
    before = _loads(ctx)
    years = list(ctx.network.investment_periods)
    old = [p["it_mw"] for p in _marker(client, name)["spec"]["phases"]]
    new = list(old)
    new[i] = old[i] * 1.25
    r = _phases_put(client, name, new)
    assert r.status_code == 200, r.text
    after = _loads(ctx)
    _tid, spec, _pl = project_spec(
        project_registry.project_dir(project_row(name)), _eh_templates()
    )
    moved = [
        y for y in years if phase_in_service(spec, date(y, 12, 31)) is spec.phases[i]
    ]
    assert moved == [years[i]]
    for y in years:
        if y in moved:
            assert np.allclose(
                _period(after, y).to_numpy(), _period(before, y).to_numpy() * 1.25
            )
        else:
            assert _period(after, y).equals(_period(before, y))
    stored = _marker(client, name)["spec"]["phases"]
    assert [p["it_mw"] for p in stored] == new
    assert [p["cod"][:4] for p in stored] == [str(y) for y in years]


@pytest.mark.parametrize(
    "phases, field",
    [
        ([{"it_mw": float("nan")}], "dc_load.phases[0].it_mw"),
        ([{"it_mw": float("inf")}], "dc_load.phases[0].it_mw"),
        ([{"it_mw": 0}], "dc_load.phases[0].it_mw"),
        ([{"it_mw": -3}], "dc_load.phases[0].it_mw"),
        ([{"it_mw": "12"}], "dc_load.phases[0].it_mw"),
        ([{"it_mw": True}], "dc_load.phases[0].it_mw"),
        ([{"it_mw": 10**400}], "dc_load.phases[0].it_mw"),
        ([{"cod": "2031-01-01", "it_mw": 12}], "dc_load.phases[0].cod"),
        ([{"it_mw": 12, "rack_kw": 40}], "dc_load.phases[0]"),
        ([{"it_mw": 12}, {"it_mw": 12}], "dc_load.phases"),
        ([], "dc_load.phases"),
        ({"it_mw": 12}, "dc_load.phases"),
    ],
)
def test_an_invalid_it_load_is_refused_naming_the_field(
    client,
    tmp_path,
    monkeypatch,
    tmp_projects_dir,
    project_row,
    session_ctx,
    phases,
    field,
):
    from services.dc_load_update import DcLoadUpdateError, _phases

    stored = [{"cod": "2027-01-01", "it_mw": 36.0, "rack_kw": None}]
    with pytest.raises(DcLoadUpdateError) as exc:
        _phases(stored, phases)
    assert exc.value.field == field
    assert exc.value.kind == "dc_load_invalid"
    assert str(exc.value).startswith(field)


def test_a_non_finite_it_load_is_refused_over_http_and_changes_nothing(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_inf")
    ctx = session_ctx(client)
    before = _state(client, ctx, name)
    # JSON has no inf: a huge literal parses to inf server-side.
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load",
        content='{"phases": [{"it_mw": 1e999}]}',
        headers={"content-type": "application/json"},
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["field"] == "dc_load.phases[0].it_mw"
    assert _same(_state(client, ctx, name), before)


def test_an_it_load_over_the_connection_is_refused_and_changes_nothing(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_cap")
    ctx = session_ctx(client)
    before = _state(client, ctx, name)
    r = _phases_put(client, name, [500.0])
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["error_kind"] == "dc_load_invalid"
    assert r.json()["detail"]["field"].startswith("dc_load.phases")
    assert _same(_state(client, ctx, name), before)


def test_the_cap_check_alone_refuses_an_it_load_over_the_connection(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    """The refusal above is the create body's cap check (not the field
    checks): with the check stubbed to pass, the same request is stored."""
    import routers.campus_electrical as ce

    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_cap2")
    tpl = ce._eh_templates()
    monkeypatch.setattr(tpl, "_peak_over", lambda *a, **k: (None, None))
    monkeypatch.setattr(ce, "_eh_templates", lambda: tpl)
    r = _phases_put(client, name, [500.0])
    assert r.status_code == 200, r.text


def test_an_edited_series_is_not_overwritten_by_an_it_load_change(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_it_ed")
    ctx = session_ctx(client)
    ctx.network.loads_t.p_set["it_load"] = ctx.network.loads_t.p_set["it_load"] * 0.5
    before = _state(client, ctx, name)
    r = _phases_put(client, name, [20.0])
    assert (
        r.status_code == 409 and r.json()["detail"]["error_kind"] == "dc_series_edited"
    )
    assert _same(_state(client, ctx, name), before)
    r = _phases_put(client, name, [20.0], overwrite_series=True)
    assert r.status_code == 200, r.text
    assert _marker(client, name)["spec"]["phases"][0]["it_mw"] == 20.0
    assert not _loads(ctx).equals(before[0])


def test_an_it_load_change_never_rewrites_another_foreground_network(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_it_fg")
    ctx = session_ctx(client)
    before = _state(client, ctx, name)
    monkeypatch.setattr(ctx, "loaded_project", name + "_other")
    r = _phases_put(client, name, [20.0])
    assert (
        r.status_code == 409 and r.json()["detail"]["error_kind"] == "project_not_open"
    )
    assert _same(_state(client, ctx, name), before)


def test_an_it_load_change_refuses_while_the_projects_own_study_runs(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from fastapi import HTTPException

    from services.pypsa_service import PyPSAService

    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_it_own")
    ctx = session_ctx(client)
    before = _state(client, ctx, name)

    def refuse(cls, action="", *, ctx=None):
        if ctx is not None:
            raise HTTPException(409, {"error_kind": "study_running"})

    monkeypatch.setattr(PyPSAService, "refuse_if_study_running", classmethod(refuse))
    r = _phases_put(client, name, [20.0])
    assert r.status_code == 409
    assert _same(_state(client, ctx, name), before)


def test_an_it_load_change_needs_the_open_network(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from routers.campus_electrical import _eh_templates
    from services import project_registry
    from services.dc_load_update import DcLoadUpdateError, update_dc_load

    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_it_closed")
    marker = _marker(client, name)
    project_dir = project_registry.project_dir(project_row(name))
    with pytest.raises(DcLoadUpdateError) as exc:
        update_dc_load(
            project_dir, _eh_templates(), {"phases": [{"it_mw": 20.0}]}, None
        )
    assert exc.value.kind == "project_not_open"
    assert _marker(client, name) == marker


def test_the_same_it_load_changes_nothing_and_leaves_no_undo_step(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_it_same")
    ctx = session_ctx(client)
    it = _marker(client, name)["spec"]["phases"][0]["it_mw"]
    before = _state(client, ctx, name)
    r = _phases_put(client, name, [it])
    assert r.status_code == 200 and r.json()["series_changed"] is False
    after = _state(client, ctx, name)
    # te 20 S2: the IT load is stated now, at the same value; nothing else moves.
    was, now = before[1].pop("assumed"), after[1].pop("assumed")
    assert "phases" in was and now == [f for f in was if f != "phases"]
    assert _same(after, before)


def test_undo_restores_an_it_load_change(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_it_undo")
    ctx = session_ctx(client)
    before, marker = _loads(ctx), _marker(client, name)
    assert _phases_put(client, name, [20.0]).status_code == 200
    assert client.post("/api/network/undo").status_code == 200
    ctx = session_ctx(client)
    assert np.allclose(_loads(ctx).to_numpy(), before.to_numpy())
    assert _marker(client, name) == marker


def _as_made_before_te20_s2(project_row, name):
    """The project's marker as an untouched create stored it before te 20 S2:
    architecture unset, no assumed list."""
    import json
    import pathlib

    from services import project_registry

    from project_templates import eh_templates as T

    path = (
        pathlib.Path(project_registry.project_dir(project_row(name)))
        / "eh_template.json"
    )
    meta = json.loads(path.read_text())
    meta["dc_load"] = {
        **meta["dc_load"],
        **T.dc_load_meta(meta["id"], T.dc_load_spec(meta["id"], {})),
    }
    meta["dc_load"].pop("assumed", None)
    path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n")


@pytest.mark.parametrize(
    "patch",
    [{"pue_at_design": None}, {"backup": {"mode": "genset"}}, {"phases": None}],
)
def test_an_update_keeps_what_was_assumed_assumed(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, patch
):
    """Re-checking the stored spec does not turn its defaults into entered
    values: an unset architecture (a project made before te 20 S2 set "ac")
    stays unset and the ambient provenance stays as created, whatever field
    the update names."""
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_keep")
    session_ctx(client)
    _as_made_before_te20_s2(project_row, name)
    before = _marker(client, name)
    assert "architecture" not in before["spec"]
    assert before["spec"]["ambient_source"] == "default"
    if "pue_at_design" in patch:
        patch = {"pue_at_design": before["spec"]["pue_at_design"]}
    if "phases" in patch:
        patch = {"phases": [{"it_mw": p["it_mw"]} for p in before["spec"]["phases"]]}
    r = client.put(f"/api/campus-electrical/{name}/dc-load", json=patch)
    assert r.status_code == 200, r.text
    assert _marker(client, name) == before


def _fake_dispatch(n):
    """A dispatch on the DC network (no solve in this file): what a solve leaves."""
    import pandas as pd

    n.generators_t.p = pd.DataFrame(1.0, index=n.snapshots, columns=n.generators.index)


def test_an_it_load_change_moves_the_input_fingerprint(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    """Results read "Out of date": the fingerprint walks the rewritten series."""
    from services.provenance_graph.runs import input_fingerprint

    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_it_fp")
    ctx = session_ctx(client)
    before = input_fingerprint(ctx)
    it = _marker(client, name)["spec"]["phases"][0]["it_mw"]
    assert _phases_put(client, name, [it * 0.9]).status_code == 200
    assert input_fingerprint(ctx) != before


def test_an_it_load_change_makes_the_business_case_read_stale(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from tests.test_business_case_routes import BC_URL, _bc, _bc_poll, _put
    from tests.test_investment_case_routes import (
        STUDY_URL,
        _fake_build,
        _poll,
        _put_fin,
        _s2_inputs,
    )

    import routers.results as R

    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_it_bc")
    ctx = session_ctx(client)
    _fake_dispatch(ctx.network)
    # No solve in this file: a dispatch counts as ready while it is there. The
    # update's clear_dispatch is what the business case must see.
    monkeypatch.setattr(R, "_dispatch_ready", lambda n: not n.generators_t.p.empty)
    _fake_build(monkeypatch)
    assert _put_fin(client, _s2_inputs()).status_code == 200
    r = client.post(STUDY_URL, json={})
    assert r.status_code == 200, r.text
    assert _poll(client)["status"] == "done"
    assert _put(client, _bc()).status_code == 200
    assert client.post(BC_URL).status_code == 200
    assert _bc_poll(client)["status"] == "done"
    assert client.get(BC_URL).json()["staleness"]["stale"] is False
    it = _marker(client, name)["spec"]["phases"][0]["it_mw"]
    assert _phases_put(client, name, [it * 0.9]).status_code == 200
    st = client.get(BC_URL).json()["staleness"]
    assert st["stale"] is True, st


@pytest.mark.parametrize("patch", ["phases", "pue_at_design"])
def test_an_update_keeps_an_architecture_the_user_set(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, patch
):
    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_arch",
        {"architecture": "dc_800v"},
    )
    session_ctx(client)
    spec = _marker(client, name)["spec"]
    assert spec["architecture"] == "dc_800v"
    body = (
        {"phases": [{"it_mw": spec["phases"][0]["it_mw"] * 0.9}]}
        if patch == "phases"
        else {"pue_at_design": spec["pue_at_design"] + 0.1}
    )
    r = client.put(f"/api/campus-electrical/{name}/dc-load", json=body)
    assert r.status_code == 200, r.text
    assert _marker(client, name)["spec"]["architecture"] == "dc_800v"


# ── GK A (41) review of #2162: F1, F2, T1–T3 ──────────────────────────────


@pytest.mark.parametrize("fail", ["busy", "write"])
def test_any_failure_after_the_undo_push_leaves_the_undo_depth(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, fail
):
    """F1: a busy marker (409 dc_load_busy) or a failed write pops the step."""
    import contextlib

    from services import template_marker
    from services.adequacy import dc_backup

    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", f"dc_fail_{fail}")
    ctx = session_ctx(client)
    before = _state(client, ctx, name)
    if fail == "busy":

        @contextlib.contextmanager
        def busy(_d):
            raise TimeoutError("busy")
            yield

        monkeypatch.setattr(template_marker, "write_lock", busy)
        r = _phases_put(client, name, [20.0])
        assert (
            r.status_code == 409 and r.json()["detail"]["error_kind"] == "dc_load_busy"
        )
    else:

        def broken(*_a, **_k):
            raise OSError("disk")

        monkeypatch.setattr(dc_backup, "_write_meta", broken)
        with pytest.raises(OSError):
            _phases_put(client, name, [20.0])
    assert _same(_state(client, ctx, name), before)


def test_a_phase_not_in_service_in_the_week_moves_only_the_spec(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    """F2: a single-year phase from 2045 is not in the modelled week; its IT
    load is stored, and the series, undo depth, revision and dispatch stay."""
    body = {
        "phases": [
            {"cod": "2030-01-01", "it_mw": 36},
            {"cod": "2045-01-01", "it_mw": 40},
        ]
    }
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_later", body)
    ctx = session_ctx(client)
    loads, depth = _loads(ctx), len(ctx.undo.stack)
    from services import dirty_state

    revision = dirty_state.revision(ctx)
    r = _phases_put(client, name, [36, 50])
    assert r.status_code == 200, r.text
    assert r.json()["series_changed"] is False
    assert [p["it_mw"] for p in _marker(client, name)["spec"]["phases"]] == [36, 50]
    assert _loads(ctx).equals(loads)
    assert len(ctx.undo.stack) == depth and dirty_state.revision(ctx) == revision


def test_a_phases_put_keeps_the_rack_density(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    """T1."""
    body = {"phases": [{"cod": "2030-01-01", "it_mw": 36, "rack_kw": 80}]}
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_rack", body)
    session_ctx(client)
    assert _phases_put(client, name, [30]).status_code == 200
    assert _marker(client, name)["spec"]["phases"][0]["rack_kw"] == 80


def test_an_empty_phase_keeps_the_stored_it_load(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    """T2: ``[{}]`` names no it_mw, so the stored one stays and nothing moves."""
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_empty_phase")
    ctx = session_ctx(client)
    loads, it = _loads(ctx), _marker(client, name)["spec"]["phases"][0]["it_mw"]
    r = client.put(f"/api/campus-electrical/{name}/dc-load", json={"phases": [{}]})
    assert r.status_code == 200 and r.json()["series_changed"] is False
    assert _marker(client, name)["spec"]["phases"][0]["it_mw"] == it
    assert _loads(ctx).equals(loads)


def test_a_phases_put_never_rewrites_an_unsaved_foreground_network(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    """T3: the write guard's phases variant, with no project loaded."""
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_it_draft")
    ctx = session_ctx(client)
    before = _state(client, ctx, name)
    monkeypatch.setattr(ctx, "loaded_project", None)
    r = _phases_put(client, name, [20.0])
    assert (
        r.status_code == 409 and r.json()["detail"]["error_kind"] == "project_not_open"
    )
    assert _same(_state(client, ctx, name), before)


# ── 04b: the ambient is fixed at create; a re-derive follows a moved site ──────


def test_rederiving_the_ambient_follows_a_site_moved_to_a_hotter_zone(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_amb",
        {"site_latitude": 52.0},
    )
    ctx = session_ctx(client)
    before = _loads(ctx)
    old = _marker(client, name)
    assert old["ambient"]["source"] == "site_location"
    # Moving the anchor alone changes nothing stored (fixed at create).
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"site_latitude": 24.7}
    )
    assert r.status_code == 200, r.text
    new = _marker(client, name)
    assert new["spec"]["site_latitude"] == 24.7
    assert new["spec"]["ambient_annual_mean_c"] == 27.0
    assert new["ambient"]["peak_pue"] > old["ambient"]["peak_pue"]
    assert new["ambient"]["peak_facility_mw"] > old["ambient"]["peak_facility_mw"]
    assert new["ambient"]["source"] == "site_location"
    assert _loads(ctx).sum(axis=1).max() > before.sum(axis=1).max()
    assert r.json()["series_changed"] is True


def test_rederiving_keeps_an_entered_ambient_field(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_amb_e",
        {"site_latitude": 52.0, "ambient_annual_mean_c": 12.0},
    )
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"site_latitude": 24.7}
    )
    assert r.status_code == 200, r.text
    spec = _marker(client, name)["spec"]
    assert spec["ambient_annual_mean_c"] == 12.0
    assert spec["ambient_seasonal_amplitude_k"] == 10.0
    assert spec["ambient_entered"] == ["ambient_annual_mean_c"]


def test_a_bad_site_latitude_is_refused_and_changes_nothing(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_amb_x")
    ctx = session_ctx(client)
    before = _loads(ctx)
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"site_latitude": "hot"}
    )
    assert r.status_code == 422
    assert r.json()["detail"]["field"] == "dc_load.site_latitude"
    assert r.json()["detail"]["message"].startswith("Site latitude:")
    assert _loads(ctx).equals(before)


def test_undo_restores_the_ambient_rederive(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_amb_u",
        {"site_latitude": 52.0},
    )
    ctx = session_ctx(client)
    before = _loads(ctx)
    client.put(f"/api/campus-electrical/{name}/dc-load", json={"site_latitude": 24.7})
    assert not _loads(ctx).equals(before)
    assert client.post("/api/network/undo").status_code == 200
    ctx = session_ctx(client)
    assert np.allclose(_loads(ctx).to_numpy(), before.to_numpy())


_AMB = (
    "ambient_annual_mean_c",
    "ambient_seasonal_amplitude_k",
    "ambient_diurnal_amplitude_k",
)
_ENTERED_SETS = [
    {},
    {"ambient_annual_mean_c": 12.0},
    {
        "ambient_annual_mean_c": 12.0,
        "ambient_seasonal_amplitude_k": 8.0,
        "ambient_diurnal_amplitude_k": 4.0,
    },
]


@pytest.mark.parametrize("stated", _ENTERED_SETS)
def test_a_rederive_gives_the_spec_a_fresh_create_would(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, stated
):
    from project_templates import eh_templates as T

    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        f"dc_par{len(stated)}",
        {"site_latitude": 52.0, **stated},
    )
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"site_latitude": -30.0}
    )
    assert r.status_code == 200, r.text
    got = _marker(client, name)["spec"]
    fresh = T.dc_load_spec("eh_datacenter", {"site_latitude": -30.0, **stated})
    for k in (
        *_AMB,
        "ambient_peak_day",
        "site_latitude",
        "ambient_source",
        "ambient_entered",
    ):
        assert got[k] == getattr(fresh, k), k


def test_with_every_ambient_field_entered_a_same_hemisphere_move_changes_nothing(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    stated = dict(zip(_AMB, (12.0, 8.0, 4.0)))
    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_all",
        {"site_latitude": 52.0, **stated},
    )
    ctx = session_ctx(client)
    before = _loads(ctx)
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"site_latitude": 24.7}
    )
    assert r.status_code == 200, r.text
    assert r.json()["series_changed"] is False
    spec = _marker(client, name)["spec"]
    assert spec["ambient_source"] == "entered"
    assert {k: spec[k] for k in _AMB} == stated
    assert _loads(ctx).equals(before)


def test_a_hemisphere_flip_moves_the_peak_day_and_rewrites_the_series(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_flip",
        {"site_latitude": 50.0},
    )
    ctx = session_ctx(client)
    before = _loads(ctx)
    assert _marker(client, name)["spec"]["ambient_peak_day"] == 200
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"site_latitude": -30.0}
    )
    assert r.status_code == 200, r.text
    assert _marker(client, name)["spec"]["ambient_peak_day"] == 17
    assert r.json()["series_changed"] is True
    assert not _loads(ctx).equals(before)
