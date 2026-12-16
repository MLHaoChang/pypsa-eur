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
    "fuel_cell_on": ({}, {"fuel_cell_candidate": "sofc"}, {"fuel_cell_candidate": "sofc"}),
    "fuel_cell_swap": (
        {"fuel_cell_candidate": "sofc"},
        {"fuel_cell_candidate": "pem"},
        {"fuel_cell_candidate": "pem"},
    ),
    "fuel_cell_off": ({"fuel_cell_candidate": "pem"}, {"fuel_cell_candidate": None}, {}),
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
            f"/api/projects/from_template/{tid}", params={"name": name}, json={"dc_load": body}
        )
        assert r.status_code == 200, r.text
        made = r.json().get("name", name)
    else:
        made = _make(client, tmp_path, monkeypatch, tid, name, body)
    return project_registry.project_dir(project_row(made)), _eh_templates()


def _files(d) -> tuple[dict, dict]:
    """The marker's ledger and dc_load spec, and the saved solver settings."""
    meta = json.loads((d / "eh_template.json").read_text())
    return (
        {"ledger": meta["ledger"], "spec": meta["dc_load"]["spec"]},
        json.loads((d / "solver_config.json").read_text()),
    )


def _rows(ledger) -> list:
    return sorted(json.dumps(r, sort_keys=True) for r in ledger)


@pytest.mark.parametrize("tid", [SINGLE, STAGED])
@pytest.mark.parametrize("case", list(CASES))
def test_a_candidate_edit_equals_a_project_created_with_it(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, tid, case
):
    from services.dc_load_update import update_dc_load

    body, patch, want = CASES[case]
    d, tpl = _project(client, tmp_path, monkeypatch, project_row, tid, f"c12_{case}", body)
    ref, _ = _project(client, tmp_path, monkeypatch, project_row, tid, f"c12r_{case}", want)
    n = _build(tid, body)
    out = update_dc_load(d, tpl, patch, n)
    assert out["series_changed"] is True
    _assert_same_network(n, _build(tid, want))
    (got_meta, got_cfg), (want_meta, want_cfg) = _files(d), _files(ref)
    assert got_meta["spec"] == want_meta["spec"]  # off is stored as absent, not false
    assert _rows(got_meta["ledger"]) == _rows(want_meta["ledger"])
    assert got_cfg == want_cfg


def test_an_unchanged_candidates_edited_finance_entries_survive(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.dc_load_update import update_dc_load

    body = {"fuel_cell_candidate": "sofc"}
    d, tpl = _project(client, tmp_path, monkeypatch, project_row, STAGED, "c12_keep", body)
    cfg = json.loads((d / "solver_config.json").read_text())
    fc = next(k for k in cfg["finance"]["degradation_by_asset"] if k.startswith("fuel_cell_new"))
    cfg["finance"]["degradation_by_asset"][fc] = 0.5
    (d / "solver_config.json").write_text(json.dumps(cfg))
    update_dc_load(d, tpl, {"ccgt_candidate": True}, _build(STAGED, body))
    after = json.loads((d / "solver_config.json").read_text())
    assert after["finance"]["degradation_by_asset"][fc] == 0.5
    assert any(k.startswith("ccgt_new_") for k in after["finance"]["degradation_by_asset"])


def test_the_same_toggle_value_changes_nothing(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.dc_load_update import update_dc_load

    body = {"ccgt_candidate": True}
    d, tpl = _project(client, tmp_path, monkeypatch, project_row, SINGLE, "c12_same", body)
    before = _files(d)
    n = _build(SINGLE, body)
    out = update_dc_load(d, tpl, {"ccgt_candidate": True}, n)
    assert out["series_changed"] is False
    _assert_same_network(n, _build(SINGLE, body))
    assert _files(d) == before


@pytest.mark.parametrize(
    "patch,label",
    [
        ({"fuel_cell_candidate": "alkaline"}, "Fuel cell candidate: "),
        ({"ccgt_candidate": "yes"}, "CCGT candidate: "),
        ({"scgt_candidate": 2}, "Simple-cycle gas turbine candidate: "),
    ],
)
def test_a_refusal_opens_with_the_field_label(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, patch, label
):
    from services.dc_load_update import DcLoadUpdateError, update_dc_load

    d, tpl = _project(client, tmp_path, monkeypatch, project_row, SINGLE, "c12_bad", {})
    with pytest.raises(DcLoadUpdateError) as exc:
        update_dc_load(d, tpl, patch, _build(SINGLE, {}))
    assert str(exc.value).startswith(label)
    assert exc.value.field == f"dc_load.{next(iter(patch))}"


def test_a_candidate_edit_needs_the_project_open(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from services.dc_load_update import DcLoadUpdateError, update_dc_load

    d, tpl = _project(client, tmp_path, monkeypatch, project_row, SINGLE, "c12_closed", {})
    with pytest.raises(DcLoadUpdateError) as exc:
        update_dc_load(d, tpl, {"ccgt_candidate": True}, None)
    assert exc.value.kind == "project_not_open"


@pytest.mark.parametrize("tid", [SINGLE, STAGED])
def test_a_failed_candidate_edit_leaves_network_and_files_as_they_were(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, tid
):
    from services.adequacy import dc_backup
    from services.dc_load_update import update_dc_load

    body = {"fuel_cell_candidate": "sofc"}
    d, tpl = _project(client, tmp_path, monkeypatch, project_row, tid, "c12_fail", body)
    before = _files(d)
    n = _build(tid, body)

    def broken(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(dc_backup, "_write_meta", broken)
    with pytest.raises(OSError):
        update_dc_load(d, tpl, {"ccgt_candidate": True, "fuel_cell_candidate": "pem"}, n)
    _assert_same_network(n, _build(tid, body))
    assert _files(d) == before


def test_the_put_route_turns_a_candidate_on_in_one_undo_step(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx
):
    from tests.test_dc_load_update import _make

    name = _make(client, tmp_path, monkeypatch, SINGLE, "c12_put")
    ctx = session_ctx(client)
    depth = len(ctx.undo.stack)
    r = client.put(f"/api/campus-electrical/{name}/dc-load", json={"ccgt_candidate": True})
    assert r.status_code == 200, r.text
    assert "ccgt_new" in ctx.network.generators.index
    assert len(ctx.undo.stack) == depth + 1
    r = client.put(f"/api/campus-electrical/{name}/dc-load", json={"ccgt_candidate": "yes"})
    assert r.status_code == 422
    assert r.json()["detail"]["message"].startswith("CCGT candidate: ")
    assert len(ctx.undo.stack) == depth + 1


@pytest.mark.parametrize("tid", [SINGLE, STAGED])
def test_the_read_route_shows_each_candidate_with_its_cost_source(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx, tid
):
    from tests.test_dc_load_update import _make

    name = _make(client, tmp_path, monkeypatch, tid, "c12_read", {"fuel_cell_candidate": "pem"})
    got = client.get(f"/api/campus-electrical/{name}/dc-load").json()["candidates"]
    assert [got[k]["value"] for k in ("ccgt", "scgt", "fuel_cell")] == [False, False, "pem"]
    for k in ("ccgt", "scgt", "fuel_cell"):
        assert T.TEMPLATE_PACK_VERSION in got[k]["cost_source"]
    assert "PEM" in got["fuel_cell"]["cost_source"] or "pem" in got["fuel_cell"]["cost_source"]
