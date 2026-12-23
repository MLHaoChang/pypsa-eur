"""te 04 slice 2: PUE, critical share, backup mode and architecture are editable after creation.

PUT /api/campus-electrical/{name}/dc-load: the merged spec goes through the
create body's own checks, the facility profile is rewritten on the live
network by the one writer creation uses, and the marker follows, all or
nothing.
"""

from __future__ import annotations


import numpy as np
import pandas as pd
import pypsa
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
        # DC COH 12b (GK B (99) 7): a refusal in words after the rollback, never a bare 500.
        r = _phases_put(client, name, [20.0])
        assert r.status_code == 500
        assert r.json()["detail"]["error_kind"] == "dc_load_write_failed"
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


_EDITS = {
    "pue": {"pue_at_design": 1.6},
    "it load": {"phases": [{"it_mw": 50.0}]},
    "critical share": {"critical_share": 0.85},
    "workload": {"utilisation": "mixed"},
    "cooling plant": {"cooling": {"type": "dry", "storage_mwh_th": 50.0}},
    "plant off": {"cooling": None},
    "ambient": {"cooling": {"type": "dry"}, "ambient_annual_mean_c": 25.0},
}


def _inputs(n):
    """Every load and link series the data-centre edits write."""
    return {
        (kind, attr, col): frame[col].copy()
        for kind in ("loads", "links")
        for attr in ("p_set", "efficiency", "p_max_pu")
        for frame in [getattr(n, f"{kind}_t").get(attr)]
        if frame is not None
        for col in frame.columns
    }


def _same_series(a, b):
    return a.keys() == b.keys() and all(np.allclose(a[k], b[k]) for k in a)


def _save(client, name, clear_undo="false"):
    params = {"expect": name, "clear_undo": clear_undo}
    r = client.post(f"/api/projects/{name}", params=params)
    assert r.status_code == 200, r.text


def _reopen(client, name, session_ctx):
    """Open the project from its files alone, as after a restart."""
    from services.pypsa_service import PyPSAService

    before = session_ctx(client)
    PyPSAService._contexts.clear()
    assert client.get(f"/api/projects/{name}").status_code == 200
    assert session_ctx(client) is not before


@pytest.mark.parametrize("saved_before", [False, True], ids=["fresh", "saved before"])
@pytest.mark.parametrize("edit", _EDITS)
def test_an_edit_survives_the_save_and_the_reload(
    client, tmp_path, monkeypatch, tmp_projects_dir, session_ctx, edit, saved_before
):
    """The store of time series was written back over the edit."""
    plant = {"type": "dry", "storage_mwh_th": 50.0}
    body = {"cooling": plant} if edit == "plant off" else None
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_saved", body)
    if saved_before:
        _save(client, name, "true")
    made = _inputs(session_ctx(client).network)
    r = client.put(f"/api/campus-electrical/{name}/dc-load", json=_EDITS[edit])
    assert r.status_code == 200 and r.json()["series_changed"], r.text
    edited = _inputs(session_ctx(client).network)
    assert not _same_series(made, edited)
    for _ in range(2):  # the second save re-applies what the first one stored
        _save(client, name)
        assert _same_series(_inputs(session_ctx(client).network), edited)
    _reopen(client, name, session_ctx)
    assert _same_series(_inputs(session_ctx(client).network), edited)


def test_a_confirmed_site_survives_the_save(
    client, tmp_path, monkeypatch, tmp_projects_dir, session_ctx
):
    """The other caller: the site's latitude re-draws the ambient."""
    from tests.test_site_location_apply import _confirm

    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_site",
        {"cooling": {"type": "dry"}},
    )
    _save(client, name, "true")
    made = _inputs(session_ctx(client).network)
    r = _confirm(client, name, lat=5.0)
    assert r.status_code == 200, r.text
    assert r.json()["site_location"]["ambient"] == "updated"
    edited = _inputs(session_ctx(client).network)
    assert not _same_series(made, edited)
    _save(client, name)
    _reopen(client, name, session_ctx)
    assert _same_series(_inputs(session_ctx(client).network), edited)


def test_an_undo_of_the_edit_survives_the_save(
    client, tmp_path, monkeypatch, tmp_projects_dir, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_undone")
    made = _inputs(session_ctx(client).network)
    url = f"/api/campus-electrical/{name}/dc-load"
    assert client.put(url, json={"pue_at_design": 1.6}).status_code == 200
    _save(client, name)
    assert client.post("/api/network/undo").status_code == 200
    _save(client, name)
    assert _same_series(_inputs(session_ctx(client).network), made)


def test_an_edit_replaces_the_stored_copy_of_its_own_series_only(
    client, tmp_path, monkeypatch, tmp_projects_dir, session_ctx
):
    from services.profile_gen.defaults import is_network_native

    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_other")
    _save(client, name, "true")
    ctx = session_ctx(client)
    kept = dict(ctx.user_ts)
    for load in ("it_load", "cooling"):  # no provenance record, as in an older project
        ctx.user_ts_meta.pop(("loads", "p_set", load))
    url = f"/api/campus-electrical/{name}/dc-load"
    # The IT load moves both series; a PUE leaves a bus that follows it (E6-04).
    r = client.put(url, json={"phases": [{"it_mw": 30.0}]})
    assert r.status_code == 200, r.text
    changed = {k for k in kept if not ctx.user_ts[k].equals(kept[k])}
    assert set(ctx.user_ts) == set(kept)
    assert changed == {("loads", "p_set", "it_load"), ("loads", "p_set", "cooling")}
    for key in changed:
        assert ctx.user_ts[key].equals(ctx.network.loads_t.p_set[key[2]])
        assert is_network_native(ctx.user_ts_meta[key])


def test_a_refused_edit_and_an_undo_step_leave_the_store_as_it_was(
    client, tmp_path, monkeypatch, tmp_projects_dir, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_store")
    ctx = session_ctx(client)
    assert dict(ctx.user_ts) == {}
    url = f"/api/campus-electrical/{name}/dc-load"
    assert client.put(url, json={"pue_at_design": 0.5}).status_code == 422
    bus = {"name": "added", "v_nom": 110.0}
    assert client.post("/api/network/buses", json=bus).status_code in (200, 201)
    assert client.get("/api/network/undo/info").json()["depth"] == 1
    assert dict(session_ctx(client).user_ts) == {}
    assert dict(session_ctx(client).user_ts_meta) == {}


_SERIES = "/api/network/timeseries"


def test_one_edited_series_keeps_the_other_loads(
    client, tmp_path, monkeypatch, tmp_projects_dir, session_ctx
):
    """The undo step no longer fills the store, so the route does it itself."""
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_put")
    made = _inputs(session_ctx(client).network)
    own = made[("loads", "p_set", "offices")] * 1.1
    body = {
        "index": [str(t) for t in own.index],
        "columns": ["offices"],
        "data": [[float(v)] for v in own],
    }
    assert client.put(f"{_SERIES}/loads/p_set", json=body).status_code == 200
    _save(client, name)
    want = {**made, ("loads", "p_set", "offices"): own}
    assert _same_series(_inputs(session_ctx(client).network), want)


def test_a_series_the_network_came_with_is_listed_and_can_be_deleted(
    client, tmp_path, monkeypatch, tmp_projects_dir, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_delete")
    ctx = session_ctx(client)
    made = _inputs(ctx.network)
    loads = {col for _, attr, col in made if attr == "p_set"}
    key = ("loads", "p_set", "offices")
    ctx.user_ts[key] = made[key]  # one stored series does not hide the others
    assert set(client.get(f"{_SERIES}/loads/p_set").json()["columns"]) == loads
    params = {"component": "loads", "attribute": "p_set", "name": "cooling"}
    assert client.delete(_SERIES, params=params).status_code == 200
    _save(client, name)
    left = _inputs(session_ctx(client).network)
    assert set(made) - set(left) == {("loads", "p_set", "cooling")}


def test_an_upload_for_one_period_keeps_the_other_periods(
    client, tmp_path, monkeypatch, tmp_projects_dir, session_ctx
):
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter_staged", "dc_period")
    made = _inputs(session_ctx(client).network)
    key = ("loads", "p_set", "offices")
    first = made[key].index.get_level_values(0)[0]
    own = made[key].loc[first] * 1.1
    csv = "snapshot,offices\n" + "".join(f"{t},{v}\n" for t, v in own.items())
    r = client.post(
        f"{_SERIES}/upload",
        params={"component": "loads", "attribute": "p_set", "period": int(first)},
        files={"file": ("offices.csv", csv, "text/csv")},
    )
    assert r.status_code == 200, r.text
    _save(client, name)
    now = _inputs(session_ctx(client).network)[key]
    other = made[key].index.get_level_values(0) != first
    assert other.any() and np.allclose(now[other], made[key][other])
    assert np.allclose(now[~other], own)


@pytest.mark.parametrize("other", [None, pypsa.Network()], ids=["none", "another"])
def test_an_edit_of_another_network_leaves_the_open_projects_store(
    client, tmp_path, monkeypatch, tmp_projects_dir, session_ctx, other
):
    from services.pypsa_service import PyPSAService
    from services.user_timeseries import _refresh_rewritten, _stored_series_of

    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_store_other")
    _save(client, name, "true")
    ctx = session_ctx(client)
    kept = dict(ctx.user_ts)
    if other is not None and "it_load" not in other.loads.index:
        other.set_snapshots(ctx.network.snapshots)
        other.add("Bus", "b")
        other.add(
            "Load", "it_load", bus="b", p_set=1.0 + ctx.network.loads_t.p_set["it_load"]
        )
    token = PyPSAService.bind_request_context(ctx)
    try:
        assert _stored_series_of(ctx.network)  # the project's own is compared
        before = _stored_series_of(other)
        if other is not None:
            other.loads_t.p_set["it_load"] += 1.0
        _refresh_rewritten(other, before)
    finally:
        PyPSAService._request_ctx.reset(token)
    assert before == {}
    assert dict(ctx.user_ts).keys() == kept.keys()
    assert all(ctx.user_ts[k] is kept[k] for k in kept)


def _shorten(client, staged, hours):
    """Set the time range: its first ``hours``, or all of it."""
    last = {48: "2030-07-02T23:00:00", 168: "2030-07-07T23:00:00"}[hours]
    body = {"start": "2030-07-01T00:00:00", "end": last, "freq": "h"}
    if staged:
        body["periods"] = list(staged)
    url = "/api/network/snapshots" + ("/multi_period" if staged else "")
    r = client.post(url, json=body)
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_datacenter_staged"])
def test_an_edit_on_a_shortened_range_is_refused_and_leaves_no_gap(
    client, tmp_path, monkeypatch, tmp_projects_dir, session_ctx, tid
):
    name = _make(client, tmp_path, monkeypatch, tid, "dc_short")
    _save(client, name, "true")
    network = session_ctx(client).network
    staged = [int(y) for y in network.investment_periods]
    made = _inputs(network)
    _shorten(client, staged, 48)
    url = f"/api/campus-electrical/{name}/dc-load"
    depth = client.get("/api/network/undo/info").json()["depth"]
    r = client.put(url, json={"pue_at_design": 1.6})
    detail = r.json()["detail"]
    assert r.status_code == 409 and detail["error_kind"] == "dc_range_shortened"
    assert "2030-07-01 00:00 to 2030-07-07 23:00" in detail["message"]
    assert client.get("/api/network/undo/info").json()["depth"] == depth
    # An edit that rewrites no series still goes through.
    assert client.put(url, json={"backup": {"mode": "hybrid"}}).status_code == 200
    _save(client, name)
    _shorten(client, staged, 168)
    assert _same_series(_inputs(session_ctx(client).network), made)
    # On the full range the edit goes through, and survives a shorter range.
    r = client.put(url, json={"pue_at_design": 1.6})
    assert r.status_code == 200, r.text
    edited = _inputs(session_ctx(client).network)
    assert not _same_series(edited, made)
    _shorten(client, staged, 48)
    _save(client, name)
    _shorten(client, staged, 168)
    assert _same_series(_inputs(session_ctx(client).network), edited)


def test_a_coarser_step_refuses_the_edit_and_names_the_stored_step(
    client, tmp_path, monkeypatch, tmp_projects_dir
):
    """The range is the full one already, so the advice names the step too."""
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_coarse")
    _save(client, name, "true")
    body = {"start": "2030-07-01T00:00:00", "end": "2030-07-07T23:00:00"}
    url = f"/api/campus-electrical/{name}/dc-load"
    snapshots = "/api/network/snapshots"
    assert client.post(snapshots, json={**body, "freq": "3h"}).status_code == 200
    r = client.put(url, json={"pue_at_design": 1.6})
    detail = r.json()["detail"]
    assert r.status_code == 409 and detail["error_kind"] == "dc_range_shortened"
    assert "shorter" not in detail["message"]
    assert "one value every 1 h" in detail["message"]
    assert "no sampled weeks" in detail["message"]
    # What it advises brings the edit through.
    assert client.post(snapshots, json={**body, "freq": "h"}).status_code == 200
    assert client.put(url, json={"pue_at_design": 1.6}).status_code == 200


def test_a_confirmed_site_on_a_shortened_range_says_why_the_ambient_stays(
    client, tmp_path, monkeypatch, tmp_projects_dir
):
    from tests.test_site_location_apply import _confirm

    name = _make(
        client,
        tmp_path,
        monkeypatch,
        "eh_datacenter",
        "dc_short_site",
        {"cooling": {"type": "dry"}},
    )
    _save(client, name, "true")
    _shorten(client, [], 48)
    outcome = _confirm(client, name, lat=5.0).json()["site_location"]
    assert outcome["ambient"] == "skipped"
    assert "time steps leave out part of the stored load" in str(outcome)


def test_another_years_range_keeps_the_stored_year_and_takes_the_edit(
    client, tmp_path, monkeypatch, tmp_projects_dir, session_ctx
):
    """No hour in common: a save applies nothing of the stored series."""
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_year")
    _save(client, name, "true")
    ctx = session_ctx(client)
    key = ("loads", "p_set", "it_load")
    stored = ctx.user_ts[key].copy()
    body = {"start": "2031-07-01T00:00:00", "end": "2031-07-07T23:00:00", "freq": "h"}
    assert client.post("/api/network/snapshots", json=body).status_code == 200
    url = f"/api/campus-electrical/{name}/dc-load"
    patch = {"pue_at_design": 1.6, "overwrite_series": True}
    r = client.put(url, json=patch)
    assert r.status_code == 200, r.text
    edited = _inputs(session_ctx(client).network)
    assert edited[key].notna().all()
    _save(client, name)
    assert _same_series(_inputs(session_ctx(client).network), edited)
    assert session_ctx(client).user_ts[key].equals(stored)


def test_a_plant_switched_on_replaces_what_the_store_kept_of_an_earlier_one(
    client, tmp_path, monkeypatch, tmp_projects_dir, session_ctx
):
    """Before the fix, switching a plant off left its series in the store."""
    dry = {"cooling": {"type": "dry", "storage_mwh_th": 50.0}}
    name = _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_again", dry)
    _save(client, name, "true")
    left = {
        k: v.copy()
        for k, v in session_ctx(client).user_ts.items()
        if k[2].startswith("chw")
    }
    assert ("links", "efficiency", "chw_charge") in left
    url = f"/api/campus-electrical/{name}/dc-load"
    assert client.put(url, json={"cooling": None}).status_code == 200
    assert not set(left) & set(session_ctx(client).user_ts)
    session_ctx(client).user_ts.update(left)
    wet = {"cooling": {"type": "evaporative", "storage_mwh_th": 50.0}}
    assert client.put(url, json=wet).status_code == 200
    edited = _inputs(session_ctx(client).network)
    key = ("links", "efficiency", "chw_charge")
    assert not np.allclose(edited[key], left[key])
    _save(client, name)
    assert _same_series(_inputs(session_ctx(client).network), edited)


def test_the_list_leaves_out_prices_the_solver_wrote(
    client, tmp_path, monkeypatch, tmp_projects_dir, session_ctx
):
    _make(client, tmp_path, monkeypatch, "eh_datacenter", "dc_prices")
    ctx = session_ctx(client)
    n = ctx.network
    own, other = n.generators.index[:2]
    for gen in (own, other):
        n.generators_t.marginal_cost[gen] = np.full(len(n.snapshots), 7.0)
    key = ("generators", "marginal_cost", own)
    ctx.user_ts[key] = n.generators_t.marginal_cost[own].copy()
    listed = client.get(f"{_SERIES}/generators/marginal_cost").json()
    assert listed["columns"] == [own]


def test_a_flat_upload_past_a_staged_projects_range_refuses_the_edit(
    client, tmp_path, monkeypatch, tmp_projects_dir, session_ctx
):
    """A series stored once for all periods is applied by its hours."""
    from services.pypsa_service import PyPSAService
    from services.user_timeseries import stored_beyond_the_snapshots

    _make(client, tmp_path, monkeypatch, "eh_datacenter_staged", "dc_flat")
    ctx = session_ctx(client)
    hours = pd.date_range("2030-07-01", periods=240, freq="h")
    ctx.user_ts[("loads", "p_set", "it_load")] = pd.Series(30.0, index=hours)
    token = PyPSAService.bind_request_context(ctx)
    try:
        assert stored_beyond_the_snapshots(ctx.network, {"it_load"}).equals(hours)
        assert stored_beyond_the_snapshots(ctx.network, {"offices"}) is None
        # The store describes the open network only.
        assert stored_beyond_the_snapshots(None, {"it_load"}) is None
        other = pypsa.Network(snapshots=hours[:24])
        assert stored_beyond_the_snapshots(other, {"it_load"}) is None
        ctx.user_ts[("loads", "p_set", "it_load")] = pd.Series(30.0, index=hours[:168])
        assert stored_beyond_the_snapshots(ctx.network, {"it_load"}) is None
    finally:
        PyPSAService._request_ctx.reset(token)
