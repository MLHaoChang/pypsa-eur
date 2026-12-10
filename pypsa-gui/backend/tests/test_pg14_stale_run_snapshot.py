# ruff: noqa: F811  (the `site` fixture is imported on purpose; tests take it by name)
"""Provenance-graph 14: a stale run serves the figures it was solved with, labelled out of date.

Issue 13 kept the last run after a value edit and withheld its figures (owner decision PG13-STALE-1), since the
kept dispatch recombined with the edited inputs gives figures no run produced. A solve now keeps a copy of
the network it solved (`services/solve_snapshot.py`), so a reader of a stale run serves that copy's figures
with `X-Results-State: out_of_date` instead of withholding them.
"""

from pathlib import Path

import pytest

from services import solve_snapshot

from tests.test_pg13_edit_keeps_run import (
    READERS,
    _all_components_network,
    _solved_site,
)
from tests.test_project_flow import _flow, _kinds, _wait_idle, site  # noqa: F401

OUT_OF_DATE = "out_of_date"
VAR_OPEX = "  of which variable opex (marginal cost)"
ASSET = "/api/results/asset/Generator/g?category=economics"


def _edit(client, route, name, field, value):
    row = next(
        r for r in client.get(f"/api/network/{route}").json() if r["name"] == name
    )
    r = client.put(f"/api/network/{route}/{name}", json={**row, field: value})
    assert r.status_code == 200, r.text


def _read(client):
    """Each reader's answer as (status, body, X-Results-State)."""
    out = {}
    for reader in READERS:
        r = client.get(f"/api/results/{reader}")
        out[reader] = (
            r.status_code,
            r.json() if r.status_code == 200 else None,
            r.headers.get("x-results-state"),
        )
    r = client.get(ASSET)
    out["asset"] = (r.status_code, r.json(), r.headers.get("x-results-state"))
    return out


def _rerun(client, project):
    assert client.post("/api/simulation/run").status_code == 200
    assert _wait_idle(client)["status"] == "completed"
    assert _kinds(_flow(client, project))["optimisation"] == "fresh"


EDITS = [("generators", "g", "marginal_cost", 25.0), ("loads", "l", "bus", "a")]


@pytest.mark.parametrize(
    "route,name,field,value", EDITS, ids=["value-edit", "topology-edit"]
)
def test_a_stale_run_serves_its_solve_time_figures_labelled(
    client,
    site,
    route,
    name,
    field,
    value,  # noqa: F811
):  # noqa: F811
    project = _solved_site(client, site, f"pg14_{field}")
    before = _read(client)
    assert all(s == 200 and h is None for s, _, h in before.values()), before

    _edit(client, route, name, field, value)
    assert _kinds(_flow(client, project))["optimisation"] == "stale"
    after = _read(client)
    for reader, (status, body, _) in before.items():
        a_status, a_body, a_state = after[reader]
        assert a_status == 200, (reader, a_status)
        assert a_state == OUT_OF_DATE, reader
        assert a_body == body, (
            reader
        )  # the last solve's figures, never today's static inputs

    # A re-run serves the current figures again, unlabelled.
    _rerun(client, project)
    current = _read(client)
    assert all(s == 200 and h is None for s, _, h in current.values()), current
    if field == "marginal_cost":
        assert current["headline_kpis"][1] != before["headline_kpis"][1]


def _reopen(client, site, project, tmp_projects_dir):  # noqa: F811
    """Save, open another project (the session's context and its copy go), then load this one from disk."""
    import pypsa

    assert (
        client.post(f"/api/projects/{project}", params={"force": True}).status_code
        == 200
    )
    other = pypsa.Network()
    other.add("Bus", "x")
    site(other, name=f"{project}_other")
    r = client.get(f"/api/projects/{project}")
    assert r.status_code == 200, r.text


def test_the_snapshot_is_saved_with_the_project_and_survives_a_reopen(
    client,
    site,
    tmp_projects_dir,
    session_ctx,  # noqa: F811
):  # noqa: F811
    project = _solved_site(client, site, "pg14_reopen")
    # What the unedited run serves once reopened: a reopen reads both networks through netcdf alike.
    _reopen(client, site, project, tmp_projects_dir)
    before = _read(client)
    assert all(s == 200 and h is None for s, _, h in before.values()), before
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    _reopen(client, site, project, tmp_projects_dir)
    assert (Path(session_ctx(client).storage_dir) / solve_snapshot.FILE_NAME).exists()

    assert _kinds(_flow(client, project))["optimisation"] == "stale"
    after = _read(client)
    for reader, (_, body, _) in before.items():
        assert after[reader][0] == 200 and after[reader][2] == OUT_OF_DATE, reader
        assert after[reader][1] == body, reader

    # The re-run's own copy replaces it and serves the current figures after a reopen too.
    _rerun(client, project)
    _reopen(client, site, project, tmp_projects_dir)
    assert all(s == 200 and h is None for s, _, h in _read(client).values())


def test_another_project_never_inherits_the_copy(client, site, session_ctx):  # noqa: F811
    """`reset_network` hands a new project the left one's solver state minus its results; the copy goes too."""
    _solved_site(client, site, "pg14_left")
    assert solve_snapshot.held(session_ctx(client)) is not None
    site(_all_components_network(), name="pg14_entered")
    assert solve_snapshot.held(session_ctx(client)) is None


def test_new_drops_the_copy(client, site, session_ctx):  # noqa: F811
    """Pressing "New" (`/api/network/reset`) starts a blank draft: the left project's solve-time copy must not follow it."""
    _solved_site(client, site, "pg14_before_new")
    assert solve_snapshot.held(session_ctx(client)) is not None
    assert client.post("/api/network/reset").status_code == 200
    assert solve_snapshot.held(session_ctx(client)) is None


def test_the_reset_group_names_the_snapshot_key():
    """The fresh-project reset iterates SOLVE_COPY_KEYS, so the group must name the key the store writes."""
    from services.project_context import SOLVE_COPY_KEYS

    assert SOLVE_COPY_KEYS == (solve_snapshot.KEY,)


def test_a_stale_run_without_a_snapshot_still_withholds(client, site, session_ctx):  # noqa: F811
    """A project saved before solves kept a copy has nothing to serve: the issue 13 answer stays."""
    _solved_site(client, site, "pg14_none")
    solve_snapshot.drop(session_ctx(client))
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    r = client.get("/api/results/generators")
    assert r.status_code == 204 and r.headers.get("x-results-state") == OUT_OF_DATE


def test_a_snapshot_of_another_solve_is_never_served(client, site, session_ctx):  # noqa: F811
    _solved_site(client, site, "pg14_other")
    ctx = session_ctx(client)
    held = solve_snapshot.held(ctx)
    held.meta[solve_snapshot.TAG_KEY] = "another solve"
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    r = client.get("/api/results/generators")
    assert r.status_code == 204 and r.headers.get("x-results-state") == OUT_OF_DATE


def test_a_fresh_run_never_reads_the_snapshot(client, site, session_ctx):  # noqa: F811
    _solved_site(client, site, "pg14_fresh")
    solve_snapshot.held(session_ctx(client)).generators.loc["g", "marginal_cost"] = (
        999.0
    )
    r = client.get("/api/results/headline_kpis")
    assert r.status_code == 200 and r.headers.get("x-results-state") is None
    assert r.headers.get("x-results-source") is None


def test_an_asset_serves_its_solve_time_economics(client, site):  # noqa: F811
    """The per-asset view (`/results/asset/...`) reads the same copy: vom at the solved marginal cost."""
    _solved_site(client, site, "pg14_asset")
    before = client.get(ASSET)
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    after = client.get(ASSET)
    status = next(c for c in after.json()["categories"] if c["id"] == "economics")
    assert status["status"] == "ok", status
    assert after.headers.get("x-results-state") == OUT_OF_DATE
    assert after.json() == before.json()


def test_a_stale_run_reads_its_solve_time_solver_config(client, site, bound_ctx):  # noqa: F811
    """The copy carries its solve's settings: a settings edit after the run never pairs with the old dispatch."""
    import dataclasses

    import routers.results as R

    _solved_site(client, site, "pg14_cfg")
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    with bound_ctx(client):
        solved = dataclasses.replace(R._state["solver_config"])
        R._state["solver_config"] = dataclasses.replace(
            solved, transmission_losses=not solved.transmission_losses
        )
        run = R._results_run()
        assert run is not None and run.source == "snapshot"
        assert run.cfg == solved and run.state["solver_config"] == solved
        assert R._state["solver_config"] != solved


def test_a_solve_without_a_state_drops_the_tag():
    """An adequacy runner's private solve keeps no copy, so no earlier copy may stay matched to its dispatch."""
    from types import SimpleNamespace

    n = SimpleNamespace(meta={solve_snapshot.TAG_KEY: "earlier"})
    solve_snapshot.take(n, None, None)
    assert solve_snapshot.TAG_KEY not in n.meta


MORE_READERS = [
    "billing",
    "value_flows",
    "reserves",
    "cost_breakdown",
    "statistics",
    "prices",
    "links",
    "storage",
    "curtailment",
    "emissions",
    "objective_decomposition",
]


def test_every_reader_answers_as_the_solve_did(client, site):  # noqa: F811
    """Billing, value flows, reserves and the other readers: the last solve's answer, labelled when it has one."""
    _solved_site(client, site, "pg14_more")
    before = {r: client.get(f"/api/results/{r}") for r in MORE_READERS}
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    for reader, b in before.items():
        a = client.get(f"/api/results/{reader}")
        assert a.status_code == b.status_code, (reader, b.status_code, a.status_code)
        if b.status_code == 200:
            assert a.json() == b.json(), reader
            assert a.headers.get("x-results-state") == OUT_OF_DATE, reader


# ── GK A (46) plan conditions S3–S7 ──────────────────────────────────────────


def _digest(n) -> str:
    """Static tables and `_t` dispatch of ``n``, hashed."""
    import hashlib

    h = hashlib.sha256()
    for c in n.iterate_components():
        h.update(c.name.encode())
        h.update(c.static.to_csv().encode())
        for attr, df in sorted(c.dynamic.items()):
            h.update(attr.encode())
            h.update(df.to_csv().encode())
    return h.hexdigest()


def test_the_readers_never_change_the_copy(client, site, session_ctx):  # noqa: F811
    """S3: two passes over every reader give the same bytes and leave the copy as the solve kept it."""
    _solved_site(client, site, "pg14_readonly")
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    snap = solve_snapshot.held(session_ctx(client))
    digest = _digest(snap)

    def everything():
        return {
            r: client.get(f"/api/results/{r}").content
            for r in [*READERS, *MORE_READERS]
        } | {"asset": client.get(ASSET).content}

    first = everything()
    assert everything() == first
    assert _digest(snap) == digest


def test_a_failed_solve_drops_the_copy(client, site, session_ctx, monkeypatch):  # noqa: F811
    """S4: a solve that fails after it started leaves no copy of the earlier solve to serve."""
    from services import solver_service

    project = _solved_site(client, site, "pg14_failed")
    _edit(client, "generators", "g", "marginal_cost", 25.0)

    def boom(*_a, **_k):
        raise RuntimeError("solve failed")

    monkeypatch.setattr(solver_service._process_uc, "merge_uc_kwargs", boom)
    client.post("/api/simulation/run")
    _wait_idle(client)
    assert solve_snapshot.held(session_ctx(client)) is None
    assert _kinds(_flow(client, project))["optimisation"] == "stale"
    r = client.get("/api/results/generators")
    assert r.status_code == 204 and r.headers.get("x-results-state") == OUT_OF_DATE


def test_a_cleared_dispatch_never_serves_the_copy(client, site):  # noqa: F811
    """S4: an edit that clears the dispatch (a bus edit) leaves nothing stale to serve, before or after a reopen."""
    _solved_site(client, site, "pg14_cleared")
    row = next(r for r in client.get("/api/network/buses").json() if r["name"] == "a")
    assert (
        client.put("/api/network/buses/a", json={**row, "v_nom": 110.0}).status_code
        == 200
    )
    r = client.get("/api/results/generators")
    assert r.status_code == 204 and r.headers.get("x-results-state") is None


def test_a_mismatched_copy_on_disk_is_not_served(
    client,
    site,
    tmp_projects_dir,
    session_ctx,  # noqa: F811
):  # noqa: F811
    """S5: a saved copy whose tag is not the project's recorded solve (another solve, a fork's parent) withholds."""
    import pypsa

    project = _solved_site(client, site, "pg14_mismatch")
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    assert (
        client.post(f"/api/projects/{project}", params={"force": True}).status_code
        == 200
    )
    path = Path(session_ctx(client).storage_dir) / solve_snapshot.FILE_NAME
    other = pypsa.Network(str(path))
    other.meta[solve_snapshot.TAG_KEY] = "a parent's solve"
    other.export_to_netcdf(str(path))
    _reopen_without_save(client, site, project)
    assert solve_snapshot.held(session_ctx(client)) is not None
    r = client.get("/api/results/generators")
    assert r.status_code == 204 and r.headers.get("x-results-state") == OUT_OF_DATE


def _reopen_without_save(client, site, project):  # noqa: F811
    import pypsa

    other = pypsa.Network()
    other.add("Bus", "x")
    site(other, name=f"{project}_other")
    assert client.get(f"/api/projects/{project}").status_code == 200


@pytest.mark.parametrize("reader", ["headline_kpis", "lines"])
def test_a_fresh_run_answers_as_without_a_copy(client, site, session_ctx, reader):  # noqa: F811
    """S7: on a fresh run the copy is never read: the same bytes as with no copy held, and no label."""
    _solved_site(client, site, f"pg14_bytes_{reader}")
    with_copy = client.get(f"/api/results/{reader}")
    solve_snapshot.drop(session_ctx(client))
    without = client.get(f"/api/results/{reader}")
    assert with_copy.status_code == without.status_code == 200
    assert with_copy.content == without.content
    for r in (with_copy, without):
        assert (
            r.headers.get("x-results-state") is None
            and r.headers.get("x-results-source") is None
        )


def _workbook_rows(blob, sheet, label):
    import io

    from openpyxl import load_workbook

    ws = load_workbook(io.BytesIO(blob))[sheet]
    return next(
        [c.value for c in row] for row in ws.iter_rows() if row[0].value == label
    )


def test_the_workbook_export_of_a_stale_run_offers_its_snapshot(client, site):  # noqa: F811
    """RPT-09-SNAP-1: a stale run's workbook is refused with the out-of-date sentence and `stored_export`,
    and `stored=true` exports the run from its own solve snapshot (its figures, never the kept dispatch
    recombined with the edited inputs, PG13-STALE-1), its About sheet saying it is out of date."""
    from routers.results import WORKBOOK_OUT_OF_DATE_MESSAGE

    _solved_site(client, site, "pg14_workbook")
    fresh = client.get("/api/results/workbook.xlsx")
    assert fresh.status_code == 200, fresh.text
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    r = client.get("/api/results/workbook.xlsx")
    d = r.json()["detail"]
    assert r.status_code == 409 and d["error_kind"] == "results_workbook_stale"
    # A plain sentence, not the code, is what the Exports tab shows (UX 42), with its button.
    assert d["message"] == WORKBOOK_OUT_OF_DATE_MESSAGE
    assert d["stored_export"] is True
    r = client.get("/api/results/workbook.xlsx", params={"stored": "true"})
    assert r.status_code == 200, r.text
    assert _workbook_rows(r.content, "About", "Results")[1] == (
        "Out of date: the inputs changed after this run. "
        "These are its stored results, exported on request."
    )
    for label in ("Total system cost", "Opex", VAR_OPEX):
        assert _workbook_rows(r.content, "Overview", label) == _workbook_rows(
            fresh.content, "Overview", label
        ), label
    # The cell the edited marginal cost (20 -> 25 EUR/MWh) moves: the run's 20, never 25 x the dispatch.
    solved = _workbook_rows(fresh.content, "Overview", VAR_OPEX)[1]
    assert (
        solved > 0
        and _workbook_rows(r.content, "Overview", VAR_OPEX)[1] != solved * 25.0 / 20.0
    )
    # Only the latest run exports: another run is refused, stored or not (S3).
    from services import run_evidence

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(run_evidence, "get_run_evidence", lambda rid: {"run_id": rid})
        r = client.get(
            "/api/results/workbook.xlsx",
            params={"stored": "true", "run_id": "an-older-run"},
        )
        assert r.status_code == 409
        assert r.json()["detail"]["error_kind"] == "results_workbook_past_run"


def _sheets(blob) -> dict:
    """Every sheet's values, but About's generation time."""
    import io

    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(blob))
    return {
        ws.title: [
            list(r) for r in ws.iter_rows(values_only=True) if r[0] != "Generated at"
        ]
        for ws in wb
    }


def test_a_stale_run_export_takes_nothing_written_after_the_edit(
    client, site, session_ctx, monkeypatch
):  # noqa: F811
    """GK B S1/S7: writes after the edit (an AC power flow's tables, an investment-case recompute) never
    enter the kept run's export; neither does a Load-flow sheet read off the edited network, nor a
    Scenarios comparison. Listing its tabs writes nothing into the live solver state (S5)."""
    import routers.results as results_router
    from services.business_case.runner import REPORT_KEY as BC_REPORT_KEY
    from services.finance.report import IC_REPORT_STORE_KEY

    from tests.test_results_workbook import _report

    from services import study_solve

    _solved_site(client, site, "pg14_workbook_after_edit")
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    # The run's own solve, not a Guided study's: no study verdict, and no study read is noted.
    monkeypatch.setattr(
        results_router,
        "_workbook_verdict",
        lambda *a, **k: pytest.fail("a kept run's export shows no study verdict"),
    )
    monkeypatch.setattr(
        study_solve,
        "note_study_read",
        lambda *a, **k: pytest.fail("a kept run's export is not a study read"),
    )
    params = {"stored": "true", "all": "true"}
    before = client.get("/api/results/workbook.xlsx", params=params)
    assert before.status_code == 200, before.text
    ctx = session_ctx(client)
    state = ctx.solver_state
    n = ctx.network
    state["ac_pf_results"] = {
        "lines_t.p0": n.lines_t.p0 * 1000,
        "lines_t.p1": n.lines_t.p1 * 1000,
        "generators_t.p": n.generators_t.p * 1000,
    }
    state[IC_REPORT_STORE_KEY] = _report().model_dump(mode="json")
    state[BC_REPORT_KEY] = {
        "case_id": "after-the-edit"
    }  # a business case stored after the edit
    monkeypatch.setattr(
        results_router,
        "_bc_staleness_now",
        lambda *a, **k: pytest.fail("a kept run's export reads no business case"),
    )
    monkeypatch.setattr(
        results_router,
        "_workbook_scenarios",
        lambda *a, **k: pytest.fail("a kept run's export compares no scenarios"),
    )
    # Studies run after the edit studied the edited inputs: the build never sees them (GK B S1).
    import services.results_workbook as RW

    for key in ("fmea_sweep", "eh_study", "eh_reference_design_report"):
        state[key] = {"studied": "after the edit"}
    seen = []
    build = RW.build_results_workbook
    monkeypatch.setattr(
        RW, "build_results_workbook", lambda inp: seen.append(inp) or build(inp)
    )
    after = client.get("/api/results/workbook.xlsx", params=params)
    assert seen and all(
        inp.solver_state.get(k) is None
        for inp in seen
        for k in ("fmea_sweep", "eh_study", "eh_reference_design_report")
    )
    assert after.status_code == 200, after.text
    assert _sheets(after.content) == _sheets(before.content)
    assert "Load flow" not in _sheets(after.content)
    assert not any(t.startswith("Case") for t in _sheets(after.content))
    kept = dict(state)
    views = client.get("/api/results/workbook/views")
    assert views.status_code == 200 and views.json()["stored_export"] is True
    assert dict(state).keys() == kept.keys()
    assert all(state[k] is v for k, v in kept.items())


@pytest.mark.parametrize("break_copy", ["tag", "fingerprint", "settings", "backup"])
def test_the_flag_is_offered_only_when_the_copy_exports(
    client, site, session_ctx, break_copy
):  # noqa: F811
    """GK B S3/S4: a copy that cannot be served (another solve's tag or inputs, unreadable settings, no backup spec)
    gives the plain refusal with no `stored_export`, on the export and the chooser alike."""
    from routers.results import WORKBOOK_STALE_MESSAGE

    _solved_site(client, site, f"pg14_workbook_flag_{break_copy}")
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    meta = solve_snapshot.held(session_ctx(client)).meta
    if break_copy == "tag":
        meta[solve_snapshot.TAG_KEY] = "another-solve"
    elif break_copy == "fingerprint":
        meta[solve_snapshot.FINGERPRINT_KEY] = "another-input-set"
    elif break_copy == "settings":
        meta[solve_snapshot.CFG_KEY] = "not json"
    else:
        meta.pop(solve_snapshot.BACKUP_KEY)
    for params in ({}, {"stored": "true"}):
        r = client.get("/api/results/workbook.xlsx", params=params)
        assert r.status_code == 409
        assert r.json()["detail"] == {
            "error_kind": "results_workbook_stale",
            "message": WORKBOOK_STALE_MESSAGE,
        }
    views = client.get("/api/results/workbook/views").json()
    assert views["blocked"] == WORKBOOK_STALE_MESSAGE and "stored_export" not in views


def test_the_workbook_export_of_a_stale_run_without_a_snapshot_is_refused(
    client, site, session_ctx
):  # noqa: F811
    """A stale run with no copy of its solve (a project saved before copies were kept) offers nothing:
    the refusal stands with stored=true, and carries no `stored_export`."""
    from routers.results import WORKBOOK_STALE_MESSAGE

    _solved_site(client, site, "pg14_workbook_no_copy")
    solve_snapshot.drop(session_ctx(client))
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    for params in ({}, {"stored": "true"}):
        r = client.get("/api/results/workbook.xlsx", params=params)
        d = r.json()["detail"]
        assert r.status_code == 409 and d["error_kind"] == "results_workbook_stale"
        assert d == {
            "error_kind": "results_workbook_stale",
            "message": WORKBOOK_STALE_MESSAGE,
        }
    views = client.get("/api/results/workbook/views").json()
    assert views["blocked"] == WORKBOOK_STALE_MESSAGE and "stored_export" not in views


def test_the_workbook_chooser_says_why_a_stale_run_is_blocked(client, site):  # noqa: F811
    """UX 42: the Exports chooser gives the export's own sentence for a stale run, not "Not run yet", and
    `stored_export` when the run's snapshot can be exported (RPT-09-SNAP-1)."""
    from routers.results import WORKBOOK_OUT_OF_DATE_MESSAGE

    _solved_site(client, site, "pg14_workbook_views")
    fresh = client.get("/api/results/workbook/views")
    assert fresh.status_code == 200 and fresh.json()["blocked"] is None
    assert "stored_export" not in fresh.json()  # unchanged unless a snapshot exports
    # Reports issue 08: the multi-period view carries the workbook's own name, flagged as renamed.
    by_id = {v["view_id"]: v for v in fresh.json()["views"]}
    assert (
        by_id["overview"]["label"] == "Overview by period"
        and by_id["overview"]["renamed"] is True
    )
    assert by_id["dispatch"]["renamed"] is False
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    stale = client.get("/api/results/workbook/views")
    assert (
        stale.status_code == 200
        and stale.json()["blocked"] == WORKBOOK_OUT_OF_DATE_MESSAGE
        and stale.json()["stored_export"] is True
    )
    # Under the refusal no view says "no results in this solve": false of the kept run (UX 42).
    assert all(v["reason"] is None for v in stale.json()["views"])
    # The tabs are those a build from the run's snapshot fills: its dispatch, never a Load-flow sheet
    # read off the edited network.
    avail = {v["view_id"] for v in stale.json()["views"] if v["available"]}
    assert "dispatch" in avail and "loadflow" not in avail
    assert "loadflow" in {v["view_id"] for v in fresh.json()["views"] if v["available"]}


def test_the_energy_flows_csv_of_a_stale_run_says_out_of_date(client, site):  # noqa: F811
    """UX 42: stale figures never leave the app unmarked."""
    from routers.results import OUT_OF_DATE_EXPORT_LINE

    _solved_site(client, site, "pg14_csv")
    fresh = client.get("/api/results/energy_flows.csv")
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    stale = client.get("/api/results/energy_flows.csv")
    assert fresh.status_code == stale.status_code == 200
    assert "out_of_date" not in fresh.headers["content-disposition"]
    assert "energy_flows_out_of_date.csv" in stale.headers["content-disposition"]
    assert stale.text == f"{OUT_OF_DATE_EXPORT_LINE}\n{fresh.text}"
    # A "# " comment line, so a reader's comment handling skips it and reads the same table (UX 42).
    import io

    import pandas as pd

    assert OUT_OF_DATE_EXPORT_LINE.startswith("# ")
    pd.testing.assert_frame_equal(
        pd.read_csv(io.StringIO(stale.text), comment="#"),
        pd.read_csv(io.StringIO(fresh.text), comment="#"),
    )


def test_a_copy_of_another_recorded_solve_is_not_served(client, site, session_ctx):  # noqa: F811
    """S4: matching tags are not enough; the copy's solve fingerprint must be the one the live network records."""
    _solved_site(client, site, "pg14_fingerprint")
    held = solve_snapshot.held(session_ctx(client))
    assert held.meta.get(solve_snapshot.FINGERPRINT_KEY)
    held.meta[solve_snapshot.FINGERPRINT_KEY] = "another solve's inputs"
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    r = client.get("/api/results/generators")
    assert r.status_code == 204 and r.headers.get("x-results-state") == OUT_OF_DATE


@pytest.mark.parametrize(
    "unreadable", [solve_snapshot.CFG_KEY, solve_snapshot.BACKUP_KEY]
)
def test_a_copy_without_its_saved_settings_is_not_served(
    client, site, session_ctx, unreadable
):  # noqa: F811
    """A copy whose solver config or backup spec cannot be read would pair with today's settings: withheld."""
    _solved_site(client, site, f"pg14_unreadable_{unreadable}")
    solve_snapshot.held(session_ctx(client)).meta.pop(unreadable)
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    r = client.get("/api/results/generators")
    assert r.status_code == 204 and r.headers.get("x-results-state") == OUT_OF_DATE


def test_the_workbook_chooser_blocks_nothing_before_a_run(client, site, monkeypatch):  # noqa: F811
    """Never run: "Not run yet", not the stale sentence; a kept run read stale without a dispatch is blocked."""
    import services.provenance_graph.runs as runs
    from routers.results import WORKBOOK_STALE_MESSAGE

    site(_all_components_network(), name="pg14_workbook_unrun")
    r = client.get("/api/results/workbook/views")
    assert r.status_code == 200 and r.json()["blocked"] is None
    monkeypatch.setattr(runs, "kept_run_stale", lambda ctx=None: True)
    r = client.get("/api/results/workbook/views")
    assert r.status_code == 200 and r.json()["blocked"] == WORKBOOK_STALE_MESSAGE


def test_the_billing_preview_of_a_stale_run_bills_its_copy(
    client, site, session_ctx, monkeypatch
):  # noqa: F811
    """Over HTTP: a stale run's preview bills the copy with its solve's commercial config; a copy without
    one, or no copy, answers as before a solve (204)."""
    import json

    from services.results import billing

    _solved_site(client, site, "pg14_billing")
    assert (
        client.put(
            "/api/simulation/solver_config", json={"commercial": {"poc_link": "bc"}}
        ).status_code
        == 200
    )
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    snap = solve_snapshot.held(session_ctx(client))
    plain = snap.meta[solve_snapshot.CFG_KEY]
    snap.meta[solve_snapshot.CFG_KEY] = json.dumps(
        {**json.loads(plain), "commercial": {"poc_link": "solved"}}
    )
    seen = {}

    def spy(network, cfg, tariff):
        seen["network"], seen["commercial"] = network, cfg.commercial
        return {"ok": True}

    monkeypatch.setattr(billing, "compute_billing_preview", spy)
    url, body = "/api/results/billing/preview", {"tariff": {"id": "t"}}
    r = client.post(url, json=body)
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert seen.pop("network") is snap and seen.pop("commercial") == {
        "poc_link": "solved"
    }
    snap.meta[solve_snapshot.CFG_KEY] = plain  # the solve had no commercial config
    assert client.post(url, json=body).status_code == 204
    solve_snapshot.drop(session_ctx(client))
    assert client.post(url, json=body).status_code == 204
    assert not seen


def test_the_workbook_chooser_blocks_a_run_whose_dispatch_no_longer_fits(
    client, site, session_ctx
):  # noqa: F811
    """A solved run whose dispatch no longer fits the network (no kept-edit marker) is out of date too."""
    from routers.results import WORKBOOK_STALE_MESSAGE

    _solved_site(client, site, "pg14_workbook_shape")
    n = session_ctx(client).network
    n.add("Generator", "added_after_the_solve", bus="a", p_nom=1.0)
    r = client.get("/api/results/workbook/views")
    assert r.status_code == 200 and r.json()["blocked"] == WORKBOOK_STALE_MESSAGE


def test_the_workbook_chooser_blocks_nothing_while_a_study_solve_is_exported(
    client, site, monkeypatch
):  # noqa: F811
    """After a Guided study the workbook exports the study's solve: never blocked by the project's own run."""
    import routers.results as R
    import services.provenance_graph.runs as runs
    from services import study_solve

    site(_all_components_network(), name="pg14_workbook_study")
    monkeypatch.setattr(runs, "kept_run_stale", lambda ctx=None: True)
    monkeypatch.setattr(study_solve, "fallback", lambda *a, **k: object())
    monkeypatch.setattr(study_solve, "note_study_read", lambda *a, **k: None)
    monkeypatch.setattr(R, "_study_workbook_views", lambda n, user, stored=False: set())
    # A kept run's snapshot is not offered either: the study's solve is the one exported (RPT-09-SNAP-1).
    monkeypatch.setattr(R, "_kept_run_export", lambda n: object())
    r = client.get("/api/results/workbook/views")
    assert r.status_code == 200 and r.json()["blocked"] is None
    assert "stored_export" not in r.json()
