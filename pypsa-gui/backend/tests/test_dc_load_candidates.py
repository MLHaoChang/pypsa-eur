"""DC COH 12b (issue 12): the CCGT, simple-cycle gas turbine and fuel-cell
candidate toggles change after creation through ``update_dc_load``. An edit
moves the candidate generators, their assumed ledger rows and their finance
settings together, so the project equals one created with the new toggles; a
failed edit leaves all three as they were."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from project_templates import eh_templates as T

SINGLE, STAGED = "eh_datacenter", "eh_datacenter_staged"

#: (create body, patch, the create body the patched project must equal)
CASES = {
    "ccgt_on": ({}, {"ccgt_candidate": True}, {"ccgt_candidate": True}),
    "ccgt_off": ({"ccgt_candidate": True}, {"ccgt_candidate": False}, {}),
    "scgt_on": ({}, {"scgt_candidate": True}, {"scgt_candidate": True}),
    "scgt_off": ({"scgt_candidate": True}, {"scgt_candidate": None}, {}),
    "fuel_cell_on": (
        {},
        {"fuel_cell_candidate": "sofc"},
        {"fuel_cell_candidate": "sofc"},
    ),
    "fuel_cell_swap": (
        {"fuel_cell_candidate": "sofc"},
        {"fuel_cell_candidate": "pem"},
        {"fuel_cell_candidate": "pem"},
    ),
    "fuel_cell_off": (
        {"fuel_cell_candidate": "pem"},
        {"fuel_cell_candidate": None},
        {},
    ),
    "all_on": (
        {},
        {"ccgt_candidate": True, "scgt_candidate": True, "fuel_cell_candidate": "sofc"},
        {"ccgt_candidate": True, "scgt_candidate": True, "fuel_cell_candidate": "sofc"},
    ),
    "keep_one": (
        {"ccgt_candidate": True, "fuel_cell_candidate": "sofc"},
        {"ccgt_candidate": None},
        {"fuel_cell_candidate": "sofc"},
    ),
}


def _build(tid, body):
    return T.BUILDERS[tid](load_spec=T.dc_load_spec(tid, body))


def _frames(n) -> dict:
    """Every component's static table and non-empty series frame, rows and
    columns sorted (a generator's row position carries no meaning)."""
    out = {}
    for c in n.components:
        out[c.name] = c.static.sort_index().sort_index(axis=1)
        for attr, df in c.dynamic.items():
            if not df.empty:
                out[f"{c.name}.{attr}"] = df.sort_index(axis=1)
    return out


def _assert_same_network(a, b):
    fa, fb = _frames(a), _frames(b)
    assert sorted(fa) == sorted(fb)
    for k in fa:
        pd.testing.assert_frame_equal(fa[k], fb[k], check_exact=True, obj=k)
    assert a.meta == b.meta


def _project(client, tmp_path, monkeypatch, project_row, tid, name, body):
    from routers.campus_electrical import _eh_templates
    from services import project_registry
    from tests.test_dc_load_update import _make

    if (tmp_path / tid).exists():  # staged once per test; a second project reuses it
        r = client.post(
            f"/api/projects/from_template/{tid}",
            params={"name": name},
            json={"dc_load": body},
        )
        assert r.status_code == 200, r.text
        made = r.json().get("name", name)
    else:
        made = _make(client, tmp_path, monkeypatch, tid, name, body)
    return project_registry.project_dir(project_row(made)), _eh_templates()


def _state(d) -> dict:
    """A session's solver state as a project load gives it from ``d``."""
    from routers.projects import _solver_config_from_dict

    return {
        "solver_config": _solver_config_from_dict(
            json.loads((d / "solver_config.json").read_text())
        )
    }


def _cfg(state) -> dict:
    from services.dc_candidates import config_dict

    return config_dict(state["solver_config"])


def _marker(d) -> dict:
    meta = json.loads((d / "eh_template.json").read_text())
    return {"ledger": meta["ledger"], "spec": meta["dc_load"]["spec"]}


def _rows(ledger) -> list:
    return sorted(json.dumps(r, sort_keys=True) for r in ledger)


@pytest.mark.parametrize("tid", [SINGLE, STAGED])
@pytest.mark.parametrize("case", list(CASES))
def test_a_candidate_edit_equals_a_project_created_with_it(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, tid, case
):
    from services.dc_load_update import update_dc_load

    body, patch, want = CASES[case]
    d, tpl = _project(
        client, tmp_path, monkeypatch, project_row, tid, f"c12_{case}", body
    )
    ref, _ = _project(
        client, tmp_path, monkeypatch, project_row, tid, f"c12r_{case}", want
    )
    n, state = _build(tid, body), _state(d)
    out = update_dc_load(d, tpl, patch, n, solver_state=state)
    assert out["series_changed"] is True
    _assert_same_network(n, _build(tid, want))
    got, wanted = _marker(d), _marker(ref)
    assert got["spec"] == wanted["spec"]  # off is stored as absent, not false

    assert _rows(got["ledger"]) == _rows(wanted["ledger"])
    assert _cfg(state) == _cfg(_state(ref))
    if not want:  # every candidate off: byte-equal to a default create (GK B 5)
        assert got["ledger"] == wanted["ledger"]


def test_an_unchanged_candidates_edited_finance_entries_survive(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.dc_load_update import update_dc_load

    body = {"fuel_cell_candidate": "sofc"}
    d, tpl = _project(
        client, tmp_path, monkeypatch, project_row, STAGED, "c12_keep", body
    )
    state = _state(d)
    fin = state["solver_config"].finance
    fc = next(k for k in fin["degradation_by_asset"] if k.startswith("fuel_cell_new"))
    fin["degradation_by_asset"][fc] = 0.5
    update_dc_load(
        d, tpl, {"ccgt_candidate": True}, _build(STAGED, body), solver_state=state
    )
    after = state["solver_config"].finance["degradation_by_asset"]
    assert after[fc] == 0.5
    assert any(k.startswith("ccgt_new_") for k in after)


def test_the_same_toggle_value_changes_nothing(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.dc_load_update import update_dc_load

    body = {"ccgt_candidate": True}
    d, tpl = _project(
        client, tmp_path, monkeypatch, project_row, SINGLE, "c12_same", body
    )
    before, state = _marker(d), _state(d)
    cfg = state["solver_config"]
    n = _build(SINGLE, body)
    out = update_dc_load(d, tpl, {"ccgt_candidate": True}, n, solver_state=state)
    assert out["series_changed"] is False
    _assert_same_network(n, _build(SINGLE, body))
    assert _marker(d) == before
    assert state["solver_config"] is cfg


@pytest.mark.parametrize(
    "patch,label",
    [
        ({"fuel_cell_candidate": "alkaline"}, "Fuel cell: "),
        ({"ccgt_candidate": "yes"}, "Combined-cycle gas turbine (CCGT): "),
        ({"scgt_candidate": 2}, "Open-cycle gas turbine (OCGT): "),
    ],
)
def test_a_refusal_opens_with_the_field_label(
    client,
    tmp_path,
    monkeypatch,
    tmp_projects_dir,
    project_row,
    session_ctx,
    patch,
    label,
):
    from services.dc_load_update import DcLoadUpdateError, update_dc_load

    d, tpl = _project(client, tmp_path, monkeypatch, project_row, SINGLE, "c12_bad", {})
    with pytest.raises(DcLoadUpdateError) as exc:
        update_dc_load(d, tpl, patch, _build(SINGLE, {}), solver_state=_state(d))
    assert str(exc.value).startswith(label)
    assert exc.value.field == f"dc_load.{next(iter(patch))}"


def test_a_candidate_edit_needs_the_project_open(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.dc_load_update import DcLoadUpdateError, update_dc_load

    d, tpl = _project(
        client, tmp_path, monkeypatch, project_row, SINGLE, "c12_closed", {}
    )
    for n, state in ((None, None), (_build(SINGLE, {}), None)):
        with pytest.raises(DcLoadUpdateError) as exc:
            update_dc_load(d, tpl, {"ccgt_candidate": True}, n, solver_state=state)
        assert exc.value.kind == "project_not_open"
        assert str(exc.value).startswith("Combined-cycle gas turbine (CCGT): ")


@pytest.mark.parametrize("tid", [SINGLE, STAGED])
def test_a_failed_candidate_edit_leaves_network_and_files_as_they_were(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, tid
):
    from services.adequacy import dc_backup
    from services.dc_load_update import update_dc_load

    body = {"fuel_cell_candidate": "sofc"}
    d, tpl = _project(client, tmp_path, monkeypatch, project_row, tid, "c12_fail", body)
    before, state = _marker(d), _state(d)
    cfg = state["solver_config"]
    n = _build(tid, body)

    def broken(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(dc_backup, "_write_meta", broken)
    with pytest.raises(OSError):
        update_dc_load(
            d,
            tpl,
            {"ccgt_candidate": True, "fuel_cell_candidate": "pem"},
            n,
            solver_state=state,
        )
    _assert_same_network(n, _build(tid, body))
    assert _marker(d) == before
    assert state["solver_config"] is cfg


def test_the_put_route_turns_a_candidate_on_in_one_undo_step(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from tests.test_dc_load_update import _make

    name = _make(client, tmp_path, monkeypatch, SINGLE, "c12_put")
    ctx = session_ctx(client)
    depth = len(ctx.undo.stack)
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"ccgt_candidate": True}
    )
    assert r.status_code == 200, r.text
    assert "ccgt_new" in ctx.network.generators.index
    assert len(ctx.undo.stack) == depth + 1
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"ccgt_candidate": "yes"}
    )
    assert r.status_code == 422
    assert r.json()["detail"]["message"].startswith(
        "Combined-cycle gas turbine (CCGT): "
    )
    assert len(ctx.undo.stack) == depth + 1


@pytest.mark.parametrize("tid", [SINGLE, STAGED])
def test_the_read_route_shows_each_candidate_with_its_cost_source(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, tid
):
    from tests.test_dc_load_update import _make

    name = _make(
        client, tmp_path, monkeypatch, tid, "c12_read", {"fuel_cell_candidate": "pem"}
    )
    got = client.get(f"/api/campus-electrical/{name}/dc-load").json()["candidates"]
    assert [got[k]["value"] for k in ("ccgt", "scgt", "fuel_cell")] == [
        False,
        False,
        "pem",
    ]
    for k in ("ccgt", "scgt", "fuel_cell"):
        text = got[k]["cost_source"]["text"]
        assert text.startswith(f"Defaults pack {T.TEMPLATE_PACK_VERSION} · ")
        assert ";" not in text and "_" not in text  # words, never engine keys (UX 52 2)
    assert "PEM" in got["fuel_cell"]["cost_source"]["text"]
    assert got["fuel_cell"]["cost_source"]["illustrative"] is True
    # Off as the template left it reads assumed; a stated one does not (UX 52 on #2798).
    assert [got[k]["assumed"] for k in ("ccgt", "scgt", "fuel_cell")] == [
        True,
        True,
        False,
    ]
    pack = client.get(f"/api/campus-electrical/{name}/dc-load").json()["candidate_pack"]
    assert pack == {
        "project": T.TEMPLATE_PACK_VERSION,
        "current": T.TEMPLATE_PACK_VERSION,
        "usable": True,
        "reason": None,
    }
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"ccgt_candidate": None}
    )
    assert r.status_code == 200, r.text
    got = client.get(f"/api/campus-electrical/{name}/dc-load").json()["candidates"]
    assert got["ccgt"]["assumed"] is False  # turned off by the user: stated
    assert "(CCGT)" in got["ccgt"]["cost_source"]["text"]


# ── GK B (99) plan conditions ────────────────────────────────────────────────


def _generators(n) -> pd.DataFrame:
    return n.generators.sort_index().sort_index(axis=1)


@pytest.mark.parametrize("tid", [SINGLE, STAGED])
def test_an_undone_candidate_edit_puts_network_ledger_and_finance_back(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, tid
):
    """GK B (99) 1: undo leaves no mixed state for the cases to read."""
    from services import project_registry
    from tests.test_dc_load_update import _make

    name = _make(client, tmp_path, monkeypatch, tid, "c12_undo")
    d = project_registry.project_dir(project_row(name))
    ctx = session_ctx(client)
    before_gens, before_marker = _generators(ctx.network), _marker(d)
    before_cfg = _cfg(ctx.solver_state)
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load",
        json={"ccgt_candidate": True, "fuel_cell_candidate": "pem"},
    )
    assert r.status_code == 200, r.text
    assert _marker(d) != before_marker
    assert client.post("/api/network/undo").status_code == 200
    ctx = session_ctx(client)
    pd.testing.assert_frame_equal(
        _generators(ctx.network), before_gens, check_dtype=False
    )
    assert _marker(d) == before_marker
    assert _cfg(ctx.solver_state) == before_cfg


def test_a_finance_edit_made_during_the_build_is_kept(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    """GK B (99) 2: the solver config is read inside its lock, after the build,
    so a finance edit that lands meanwhile is not lost."""
    import dataclasses

    from services.dc_load_update import update_dc_load

    body = {"fuel_cell_candidate": "sofc"}
    d, tpl = _project(
        client, tmp_path, monkeypatch, project_row, STAGED, "c12_race", body
    )
    state = _state(d)
    n = _build(STAGED, body)  # built before the hook: only the update's own build races
    build = tpl.BUILDERS[STAGED]
    calls = []

    def racing(*a, **k):
        import sys

        if sys._getframe(1).f_code.co_name != "_apply_candidates":
            return build(*a, **k)  # another build of the update: no race
        calls.append(1)
        cfg = state["solver_config"]
        state["solver_config"] = dataclasses.replace(
            cfg, finance={**cfg.finance, "analysis_years": 17}
        )
        return build(*a, **k)

    monkeypatch.setitem(tpl.BUILDERS, STAGED, racing)
    update_dc_load(d, tpl, {"ccgt_candidate": True}, n, solver_state=state)
    assert calls, "the edit must land inside the update's build"
    fin = state["solver_config"].finance
    assert fin["analysis_years"] == 17
    assert any(k.startswith("ccgt_new_") for k in fin["degradation_by_asset"])


def test_a_project_priced_from_another_pack_is_refused_a_new_candidate(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    """GK B (99) 3: no template stores a pack pin, so the project's pack is
    the one its priced gensets name; a candidate is never priced from another."""
    from services.dc_load_update import DcLoadUpdateError, update_dc_load

    body = {"scgt_candidate": True}
    d, tpl = _project(
        client, tmp_path, monkeypatch, project_row, SINGLE, "c12_pack", body
    )
    n, state = _build(SINGLE, body), _state(d)
    for rec in n.meta["asset_params"]["Generator"]["genset_new"].values():
        rec["source"] = str(rec["source"]).replace(
            tpl.TEMPLATE_PACK_VERSION, "2026-10-05"
        )
    before = _generators(n)
    with pytest.raises(DcLoadUpdateError) as exc:
        update_dc_load(d, tpl, {"ccgt_candidate": True}, n, solver_state=state)
    assert exc.value.kind == "dc_candidate_pack"
    assert str(exc.value).startswith("Combined-cycle gas turbine (CCGT): ")
    assert "2026-10-05" in str(exc.value)
    from services.dc_candidates import pack_view

    view = pack_view(n, tpl)
    assert view["usable"] is False and view["project"] == "2026-10-05"
    assert view["reason"].startswith(
        "This project's costs come from defaults pack 2026-10-05. "
    )
    pd.testing.assert_frame_equal(_generators(n), before)
    # Turning one off prices nothing: it is allowed.
    update_dc_load(d, tpl, {"scgt_candidate": None}, n, solver_state=state)
    assert not any(g.startswith("scgt_new") for g in n.generators.index)


def test_an_undo_gives_a_users_finance_value_back_not_the_templates(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    """GK B (100) 1: the undo step holds the config as it was, so a degradation
    the user set on a toggled unit comes back with the unit."""
    from services import project_registry
    from tests.test_dc_load_update import _make

    name = _make(client, tmp_path, monkeypatch, STAGED, "c12_undo_user")
    d = project_registry.project_dir(project_row(name))
    url = f"/api/campus-electrical/{name}/dc-load"
    assert client.put(url, json={"ccgt_candidate": True}).status_code == 200
    ctx = session_ctx(client)
    import dataclasses

    cfg = ctx.solver_state["solver_config"]
    asset = next(
        a for a in cfg.finance["degradation_by_asset"] if a.startswith("ccgt_new_")
    )
    deg = {**cfg.finance["degradation_by_asset"], asset: 0.123}
    ctx.solver_state["solver_config"] = dataclasses.replace(
        cfg, finance={**cfg.finance, "degradation_by_asset": deg}
    )
    on_cfg, on_marker = _cfg(ctx.solver_state), _marker(d)
    assert client.put(url, json={"ccgt_candidate": None}).status_code == 200
    assert (
        asset
        not in _cfg(session_ctx(client).solver_state)["finance"]["degradation_by_asset"]
    )
    assert client.post("/api/network/undo").status_code == 200
    ctx = session_ctx(client)
    assert any(g.startswith("ccgt_new") for g in ctx.network.generators.index)
    got = _cfg(ctx.solver_state)
    assert got["finance"]["degradation_by_asset"][asset] == 0.123
    drop = lambda c: {k: v for k, v in c.items() if k != "finance_assumed"}  # noqa: E731
    assert drop(got) == drop(on_cfg)
    assert got["finance_assumed"] == T.finance_assumed(got["finance"])
    assert _marker(d)["spec"] == on_marker["spec"]
    assert _rows(_marker(d)["ledger"]) == _rows(on_marker["ledger"])


def test_an_undo_that_cannot_write_the_marker_changes_nothing_and_keeps_its_step(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    """GK B (100) 1: no network without the unit beside rows and finance with it."""
    from services import project_registry
    from services.adequacy import dc_backup
    from services.undo_service import depth
    from tests.test_dc_load_update import _make

    name = _make(client, tmp_path, monkeypatch, STAGED, "c12_undo_fail")
    d = project_registry.project_dir(project_row(name))
    url = f"/api/campus-electrical/{name}/dc-load"
    assert client.put(url, json={"ccgt_candidate": True}).status_code == 200
    ctx = session_ctx(client)
    gens, cfg, marker = _generators(ctx.network), _cfg(ctx.solver_state), _marker(d)
    steps = depth()
    real = dc_backup._write_meta

    def broken(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(dc_backup, "_write_meta", broken)
    r = client.post("/api/network/undo")
    assert r.status_code == 500 and "Nothing was undone" in r.text
    assert "disk full" not in r.text
    ctx = session_ctx(client)
    pd.testing.assert_frame_equal(_generators(ctx.network), gens, check_dtype=False)
    assert _cfg(ctx.solver_state) == cfg and _marker(d) == marker
    assert depth() == steps
    monkeypatch.setattr(dc_backup, "_write_meta", real)
    assert client.post("/api/network/undo").status_code == 200
    assert not any(
        g.startswith("ccgt_new") for g in session_ctx(client).network.generators.index
    )


@pytest.mark.parametrize("bad", ["{torn", ""])
def test_an_undo_whose_marker_file_cannot_be_read_is_refused_and_keeps_its_step(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, bad
):
    """GK B (100): the real read turns bad bytes into "no metadata"; that never
    reads as "no candidate differs" while the step held a data-centre spec."""
    from services import project_registry
    from services.template_marker import MARKER_FILE
    from services.undo_service import depth
    from tests.test_dc_load_update import _make

    name = _make(client, tmp_path, monkeypatch, STAGED, "c12_undo_read")
    d = project_registry.project_dir(project_row(name))
    url = f"/api/campus-electrical/{name}/dc-load"
    assert client.put(url, json={"ccgt_candidate": True}).status_code == 200
    gens = _generators(session_ctx(client).network)
    steps = depth()
    (d / MARKER_FILE).write_text(bad)
    r = client.post("/api/network/undo")
    assert r.status_code == 500 and "Nothing was undone" in r.text
    pd.testing.assert_frame_equal(
        _generators(session_ctx(client).network), gens, check_dtype=False
    )
    assert depth() == steps
    assert (d / MARKER_FILE).read_text() == bad


@pytest.mark.parametrize("tid", [SINGLE, STAGED])
def test_a_candidate_turned_on_then_off_leaves_the_solver_config_byte_equal(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, tid
):
    """GK B (100) 4: the saved file's bytes, not only its content, are those of
    a default project (the save is unsorted, so key order counts)."""
    import dataclasses

    from tests.test_dc_load_update import _make

    name = _make(client, tmp_path, monkeypatch, tid, "c12_bytes")
    url = f"/api/campus-electrical/{name}/dc-load"

    def dumped():
        cfg = session_ctx(client).solver_state["solver_config"]
        return json.dumps(dataclasses.asdict(cfg), indent=2)

    before = dumped()
    for patch in (
        {"ccgt_candidate": True, "fuel_cell_candidate": "pem"},
        {"ccgt_candidate": None, "fuel_cell_candidate": None},
    ):
        assert client.put(url, json=patch).status_code == 200
    import difflib

    after = dumped()
    assert after == before, "\n".join(
        list(
            difflib.unified_diff(
                before.splitlines(), after.splitlines(), lineterm="", n=2
            )
        )[:30]
    )


@pytest.mark.parametrize("case", ["deleted", "overridden", "no_provenance", "mixed"])
def test_a_pack_the_project_does_not_name_once_is_refused_in_words(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, case
):
    """GK B (100) 3: no silent fallback to the current pack. A project whose
    priced genset is gone, fully overridden, has no provenance, or names two
    packs is refused with ``dc_candidate_pack``; its view reads unusable."""
    from services.dc_candidates import pack_view
    from services.dc_load_update import DcLoadUpdateError, update_dc_load

    d, tpl = _project(
        client, tmp_path, monkeypatch, project_row, SINGLE, f"c12_{case}", {}
    )
    n, state = _build(SINGLE, {}), _state(d)
    gens = n.meta["asset_params"]["Generator"]
    if case == "deleted":
        for name in [g for g in gens if g.startswith("genset_new")]:
            del gens[name]
    elif case == "overridden":
        for name in [g for g in gens if g.startswith("genset_new")]:
            for rec in gens[name].values():
                rec["source"] = "user"
    elif case == "no_provenance":
        n.meta.pop("asset_params")
    else:
        recs = list(gens["genset_new"].values())
        recs[0]["source"] = str(recs[0]["source"]).replace(
            tpl.TEMPLATE_PACK_VERSION, "2026-10-05"
        )
        recs[-1]["source"] = str(recs[-1]["source"]).replace(
            tpl.TEMPLATE_PACK_VERSION, "2026-11-01"
        )
    before = _generators(n)
    with pytest.raises(DcLoadUpdateError) as exc:
        update_dc_load(d, tpl, {"ccgt_candidate": True}, n, solver_state=state)
    assert exc.value.kind == "dc_candidate_pack"
    assert str(exc.value).startswith("Combined-cycle gas turbine (CCGT): ")
    view = pack_view(n, tpl)
    assert view["usable"] is False and view["project"] is None
    assert view["reason"] and view["reason"] in str(exc.value)
    pd.testing.assert_frame_equal(_generators(n), before)


def test_a_project_that_is_not_open_reads_as_not_usable():
    from services.dc_candidates import pack_view

    view = pack_view(None, T)
    assert view["usable"] is False
    assert view["reason"] == "Open the project to change its candidates."


def test_the_put_route_refuses_a_failed_write_in_words_after_a_full_rollback(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    """GK B (99) 7: no bare 500."""
    from services import project_registry
    from services.adequacy import dc_backup
    from tests.test_dc_load_update import _make

    name = _make(client, tmp_path, monkeypatch, SINGLE, "c12_oserr")
    d = project_registry.project_dir(project_row(name))
    ctx = session_ctx(client)
    gens, cfg, marker = (
        _generators(ctx.network),
        ctx.solver_state["solver_config"],
        _marker(d),
    )
    depth = len(ctx.undo.stack)

    def broken(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(dc_backup, "_write_meta", broken)
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"fuel_cell_candidate": "sofc"}
    )
    assert r.status_code == 500
    assert r.json()["detail"]["error_kind"] == "dc_load_write_failed"
    assert r.json()["detail"]["message"].startswith("The change could not be saved")
    pd.testing.assert_frame_equal(_generators(ctx.network), gens)
    assert ctx.solver_state["solver_config"] is cfg
    assert _marker(d) == marker
    assert len(ctx.undo.stack) == depth


def test_a_candidate_edit_makes_both_cases_read_stale(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    """GK B (99) 4: the investment case and the business case read stale from
    the inputs, server-side, after a candidate change."""
    import routers.results as R
    from tests.test_business_case_routes import BC_URL, _bc, _bc_poll, _put
    from tests.test_dc_load_update import _fake_dispatch, _make
    from tests.test_investment_case_routes import (
        STUDY_URL,
        _fake_build,
        _poll,
        _put_fin,
        _s2_inputs,
    )

    name = _make(client, tmp_path, monkeypatch, STAGED, "c12_stale")
    ctx = session_ctx(client)
    _fake_dispatch(ctx.network)
    monkeypatch.setattr(R, "_dispatch_ready", lambda n: not n.generators_t.p.empty)
    _fake_build(monkeypatch)
    assert _put_fin(client, _s2_inputs()).status_code == 200
    assert client.post(STUDY_URL, json={}).status_code == 200
    assert _poll(client)["status"] == "done"
    assert _put(client, _bc()).status_code == 200
    assert client.post(BC_URL).status_code == 200
    assert _bc_poll(client)["status"] == "done"
    assert client.get(BC_URL).json()["staleness"]["stale"] is False
    assert client.get(STUDY_URL).json()["report"]["stale"] is False
    r = client.put(
        f"/api/campus-electrical/{name}/dc-load", json={"ccgt_candidate": True}
    )
    assert r.status_code == 200, r.text
    assert client.get(BC_URL).json()["staleness"]["stale"] is True
    assert client.get(STUDY_URL).json()["report"]["stale"] is True


def test_the_card_and_the_refusals_use_the_same_row_words():
    """The card's row labels and fuel-cell options (dcLoadForm.ts) are the
    words a refusal opens with (services.dc_candidates): a parity check, so
    the two never drift (review-ux.md)."""
    import pathlib

    from services import dc_candidates as C

    ts = (
        pathlib.Path(__file__).resolve().parents[2]
        / "frontend/src/pages/hubDesign/dcLoadForm.ts"
    ).read_text()
    for unit, label in C.UNITS.values():
        assert f"{unit}: '{label}'" in ts, unit
    for kind, words in C.FUEL_CELL_WORDS.items():
        assert f"['{kind}', '{words}']" in ts, kind
