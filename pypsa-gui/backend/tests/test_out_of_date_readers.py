# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""GridSpine coherence 09 and 16: a reader of an earlier run says so once the model has moved on.

One test per reader, each in three steps: fresh after the run, still fresh after an unrelated change, out of
date after a change the run depends on. The verdict is the owning module's (the flow's for a dispatch,
``campus_electrical_service`` for the campus run); the readers only carry it.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import time
import zipfile

import pandas as pd
import pypsa
import pytest
import yaml

from gridspine.static.every_hour import HOURS_RULE

from services import campus_electrical_service as ce
from services import campus_judgment as cj
from services import grid_code_setting, project_registry
from services.grid_compliance import catalogue as cat
from services.grid_compliance import judgment_source, pack, sources, tracker
from tests.test_campus_electrical_service import (  # noqa: F401
    fake_investment,
    hub,
    user_and_db,
)
from tests.test_campus_judgment import island_run  # noqa: F401
from tests.test_dc_cooling_plant import STORED
from tests.test_dc_load_update import _make


# ── the dispatch readers (16) ────────────────────────────────────────────────


def _bulk(client, cls, name, **updates):
    r = client.patch(
        "/api/network/_bulk",
        json={"component_class": cls, "names": [name], "updates": updates},
    )
    assert r.status_code == 200, r.text


def _finance_edit(client, years=30):
    """An edit the solve does not read, once finance inputs exist (`workflow_tools._solve_read_config`)."""
    r = client.put(
        "/api/simulation/finance",
        json={
            "finance": {
                "currency": "EUR",
                "analysis_years": years,
                "financial_close": "2028-01-01",
            }
        },
        headers={"If-Match": "*"},
    )
    assert r.status_code == 200, r.text


@pytest.fixture
def solved_dc(client, tmp_path, monkeypatch, tmp_projects_dir, session_ctx):
    from services.pypsa_service import PyPSAService
    from services.workflow_tools import _record_solve_inputs

    name = _make(
        client, tmp_path, monkeypatch, "eh_datacenter", "ood", {"cooling": STORED}
    )
    ctx = session_ctx(client)
    ctx.network.set_snapshots(ctx.network.snapshots[:48])
    _finance_edit(client, years=25)
    status, _ = ctx.network.optimize(solver_name="highs", log_to_console=False)
    assert status == "ok"
    # As the app does: the fingerprint reads the project's island settings.
    with PyPSAService.solving_context(ctx):
        _record_solve_inputs(ctx.network, ctx.solver_state["solver_config"])
    return name


@pytest.mark.parametrize(
    "url",
    [
        "/api/projects/{}/flow/energization_timeline",
        "/api/campus-electrical/{}/dc-cooling-plant",
    ],
    ids=["energization_timeline", "cooling_plant"],
)
def test_a_dispatch_reader_carries_the_flows_verdict(client, solved_dc, url):
    def state():
        r = client.get(url.format(solved_dc))
        assert r.status_code == 200, r.text
        return r.json()["run_state"]

    assert state() == "fresh"
    r = client.get("/api/network/loads")
    before = next(x for x in r.json() if x["name"] == "offices")["p_set"]
    _finance_edit(client)
    assert state() == "fresh"
    _bulk(client, "Load", "offices", p_set=60.0)
    assert state() == "out_of_date"
    _bulk(client, "Load", "offices", p_set=before)
    assert state() == "fresh"
    # a solver-settings edit leaves no mark on the network; only the flow's verdict tells
    voll = client.get("/api/simulation/solver_config").json()["voll"]
    r = client.put("/api/simulation/solver_config", json={"voll": voll + 1.0})
    assert r.status_code == 200, r.text
    assert state() == "out_of_date"


def test_the_verdict_is_of_the_context_it_is_given(
    client, solved_dc, session_ctx, monkeypatch
):
    """The routes hand `run_state` the context their figures come from; it never falls back to the active one."""
    from services import dc_energization_timeline as T
    from services.provenance_graph import runs

    seen, real = [], runs.read_runs
    monkeypatch.setattr(runs, "read_runs", lambda *a: seen.append(a) or real(*a))
    ctx = session_ctx(client)
    assert T.run_state(ctx) == "fresh"
    assert T.run_state(None) == "not_compared"
    assert seen == [(ctx,)]

    kept = []
    monkeypatch.setattr(runs, "kept_run_stale", lambda *a: kept.append(a) or False)
    ctx.network.meta.pop("assistant_solve_input_fingerprint")
    ctx.network.meta.pop("assistant_solve_exact_input_fingerprint")
    assert T.run_state(ctx) == "not_compared"
    assert kept == [(ctx,)]


@pytest.mark.parametrize(
    "reader", ["dc_energization_timeline", "dc_cooling_plant"], ids=str
)
def test_a_dispatch_no_solve_recorded_is_not_compared(
    client, solved_dc, session_ctx, reader
):
    """A project that arrives with results: they were compared with nothing, so they are not "fresh" (#1170)."""
    for key in (
        "assistant_solve_input_fingerprint",
        "assistant_solve_exact_input_fingerprint",
    ):
        session_ctx(client).network.meta.pop(key)
    url = {
        "dc_energization_timeline": "/api/projects/{}/flow/energization_timeline",
        "dc_cooling_plant": "/api/campus-electrical/{}/dc-cooling-plant",
    }[reader]
    assert client.get(url.format(solved_dc)).json()["run_state"] == "not_compared"
    _bulk(
        client, "Load", "offices", p_set=60.0
    )  # the results readers say out of date too
    assert client.get(url.format(solved_dc)).json()["run_state"] == "out_of_date"


SCUC = {
    "response_min": 10,
    "builds": [],
    "contingencies": [{"component": "Generator", "name": "g"}],
}


@pytest.fixture
def solved_scuc(client, install_network, session_ctx, tmp_projects_dir):
    """A project solved through the run route, its record (and its kept copy's) as a SCUC run writes it."""
    from services import solve_snapshot

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=6, freq="h"))
    n.add("Carrier", "gas")
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=100.0)
    n.add("Generator", "g", bus="b", carrier="gas", p_nom=200, marginal_cost=10)
    install_network(n)
    assert client.post("/api/projects/ood_scuc").status_code < 300
    _finance_edit(client, years=25)
    assert client.post("/api/simulation/run", json={}).status_code < 300
    for _ in range(600):
        status = client.get("/api/simulation/status").json()
        if status["status"] not in ("running", "solving", "queued"):
            break
        time.sleep(0.1)
    assert status["condition"] == "optimal", status
    ctx = session_ctx(client)
    ctx.network.meta["scuc"] = SCUC
    solve_snapshot.held(ctx).meta["scuc"] = SCUC
    return ctx


def _scuc(client):
    r = client.get("/api/results/scuc")
    assert r.status_code == 200, r.text
    return r.json(), r.headers.get("X-Results-State")


def test_the_loss_of_a_unit_record_is_labelled(client, solved_scuc):
    fresh = _scuc(client)
    assert fresh[0]["on"] is True and fresh[0]["losses"] and fresh[1] is None
    assert "out_of_date" not in fresh[0]
    _finance_edit(client)
    assert _scuc(client) == fresh
    _bulk(client, "Load", "l", p_set=150.0)
    # the kept copy's own record, with the other readers' header
    assert _scuc(client) == ({**fresh[0], "out_of_date": True}, "out_of_date")
    assert client.get("/api/results/generators").status_code == 200
    _bulk(client, "Load", "l", p_set=100.0)
    assert _scuc(client) == fresh


@pytest.mark.parametrize("why", ["no_kept_copy", "dispatch_cleared"])
def test_a_loss_of_a_unit_record_no_reader_can_serve_has_no_figures(
    client, solved_scuc, why
):
    """The other readers answer 204 here. A 200 with the header would tell the screens that the last run's
    figures are served (`resultsOutOfDate.ts`), so the answer says it in its body."""
    from services import solve_snapshot

    if why == "no_kept_copy":
        solve_snapshot.drop(solved_scuc)
        _bulk(client, "Load", "l", p_set=150.0)
    else:
        r = client.post(
            "/api/network/loads", json={"name": "l2", "bus": "b", "p_set": 5.0}
        )
        assert r.status_code < 300, r.text
    assert client.get("/api/results/generators").status_code == 204
    assert _scuc(client) == (
        {"title": "Cover the loss of a unit", "on": True, "out_of_date": True},
        None,
    )


def test_a_loss_of_a_unit_record_no_solve_recorded_is_unknown(client, solved_scuc):
    for key in (
        "assistant_solve_input_fingerprint",
        "assistant_solve_exact_input_fingerprint",
    ):
        solved_scuc.network.meta.pop(key)
    body, state = _scuc(client)
    assert body["losses"] and state == "unknown"


def test_an_uncompared_loss_of_a_unit_record_is_withheld_once_edited(
    client, solved_scuc
):
    """No fingerprint, so the flow says "uncompared" after the edit too; the other readers answer 204."""
    for key in (
        "assistant_solve_input_fingerprint",
        "assistant_solve_exact_input_fingerprint",
    ):
        solved_scuc.network.meta.pop(key)
    _bulk(client, "Load", "l", p_set=150.0)
    r = client.get("/api/results/generators")
    assert (r.status_code, r.headers["X-Results-State"]) == (204, "out_of_date")
    assert _scuc(client) == (
        {"title": "Cover the loss of a unit", "on": True, "out_of_date": True},
        None,
    )


def test_the_loss_of_a_unit_record_of_a_failed_solve_has_no_figures(
    client, solved_scuc
):
    _bulk(client, "Load", "l", p_set=5000.0)
    assert client.post("/api/simulation/run", json={}).status_code < 300
    for _ in range(600):
        status = client.get("/api/simulation/status").json()
        if status["status"] not in ("running", "solving", "queued"):
            break
        time.sleep(0.1)
    assert status["condition"] != "optimal", status
    solved_scuc.network.meta["scuc"] = SCUC  # the failed solve's own record
    assert client.get("/api/results/generators").status_code == 204
    assert _scuc(client) == (
        {"title": "Cover the loss of a unit", "on": True, "out_of_date": True},
        None,
    )


def test_a_loss_of_a_unit_record_with_no_run_and_no_verdict_has_no_figures(
    client, solved_scuc
):
    """No fingerprint and a cleared dispatch: nothing tells whether it was edited, and nothing is served."""
    for key in (
        "assistant_solve_input_fingerprint",
        "assistant_solve_exact_input_fingerprint",
    ):
        solved_scuc.network.meta.pop(key)
    r = client.post("/api/network/loads", json={"name": "l2", "bus": "b", "p_set": 5.0})
    assert r.status_code < 300, r.text
    assert client.get("/api/results/generators").status_code == 204
    body, state = _scuc(client)
    assert (body["on"], state) == (False, None)
    assert "losses" not in body and "no results to read" in body["message"]


def test_a_solver_settings_edit_labels_the_loss_of_a_unit_record(client, solved_scuc):
    """The other readers serve the live run with no header yet (coherence 31), and one header turns on the band
    for the whole project: the body alone says it. The setting put back reads current."""

    def put(voll):
        r = client.put("/api/simulation/solver_config", json={"voll": voll})
        assert r.status_code == 200, r.text

    fresh = _scuc(client)
    assert fresh[0]["losses"] and fresh[1] is None
    before = client.get("/api/simulation/solver_config").json()["voll"]
    put(before + 1.0)
    r = client.get("/api/results/generators")
    assert r.status_code == 200 and "X-Results-State" not in r.headers
    assert _scuc(client) == ({**fresh[0], "out_of_date": True}, None)
    put(before)
    assert _scuc(client) == fresh


def test_a_run_without_a_loss_of_a_unit_record_is_not_labelled(client, solved_scuc):
    solved_scuc.network.meta.pop("scuc")
    _finance_edit(client)
    r = client.put("/api/simulation/solver_config", json={"voll": 1.0})
    assert r.status_code == 200, r.text
    body, state = _scuc(client)
    assert body["on"] is False and state is None and "out_of_date" not in body


# ── the campus run's readers (09, 16) ────────────────────────────────────────


def _edit_campus(project):
    spec = yaml.safe_load(ce.get_state(project)["campus_yaml"])
    spec["campus"]["pcc"]["sk_min_mva"]["value"] = 300.0
    ce.save_campus(project, yaml.safe_dump(spec))
    assert ce.get_state(project)["stale"] is True


def _unrelated(project):
    (project_registry.project_dir(project) / "notes.txt").write_text("a note")


def _build(project, package, code=None):
    """The pack of deliverable ``code`` (default: the first that ``package`` feeds): its manifest, its
    document's text and its tables."""
    code = code or next(
        d["code"]
        for d in tracker.state(project)["deliverables"]
        if package in [f["package"] for f in d["feeds"]]
    )
    blob, manifest = pack.build(project, code, include_pdf=False)
    z = zipfile.ZipFile(io.BytesIO(blob))
    stored = json.loads(z.read("manifest.json"))
    assert stored == {k: v for k, v in manifest.items() if k != "digest"}
    doc = z.read(f"report/TRGC-{code}.docx")
    xml = zipfile.ZipFile(io.BytesIO(doc)).read("word/document.xml").decode()
    text = re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", xml))
    names = [f for f in z.namelist() if f.startswith(f"tables/{package}-")]
    return stored, text, {f: z.read(f).decode() for f in names}


def _pack(project, package):
    """``_build`` with the package's state in the manifest in place of the manifest."""
    manifest, text, tables = _build(project, package)
    state = next(s["state"] for s in manifest["sources"] if s["package"] == package)
    return state, text, tables


def _results_section(text):
    return text.split("Results and judgment", 1)[1].split("TSO comments", 1)[0]


@pytest.fixture
def campus_run(hub):  # noqa: F811
    grid_code_setting.put(hub, "sagc_assumed")
    ce.draft(hub)
    ce.run(hub, {"k": 1, "invest": False, "profile": "sagc_assumed"})
    return hub


@pytest.fixture
def judged_run(request, hub):  # noqa: F811
    grid_code_setting.put(
        hub, "sagc_assumed"
    )  # the pack is built only under this grid code
    project, run, bundle = request.getfixturevalue("island_run")
    cj.judge(project, bundle)
    return project, run


#: A fresh pack's document text (sha256) and tables, computed on master 7f170830 before the mark existed.
MASTER_GC08 = (
    "4234c26e2d1797d5430beb37b5e57c29cde3f228b7162bccbee1d064565a94f7",
    {
        "tables/GC-08-ssti_uif.csv": "Bus,Case,Machine,UIF,Threshold,Verdict\n",
        "tables/GC-08-subsync_series_resonance.csv": "Case,Machine,Resonance (Hz),Complement (Hz),"
        "Mode (Hz),Margin (Hz),Verdict\nmax,,,,,,not judged\nmin,,,,,,not judged\n",
    },
)
MASTER_GC07 = (
    "8d5bf790b178c28c5573d0c3e8acc96f7b63dfbbe7b8e0b9712a31e40414aa93",
    {
        "tables/GC-07-gc07_cases.csv": "a276d0de020badea4ab405b426b4ae64cab09e2fc9d62ad012b92589303abbf8",
        "tables/GC-07-gc07_rows.csv": "6ae6dbeba46b5731efc5926b4eec0d14825546a5673f16bc95b93689cecaf4ab",
    },
)


#: Everything in a fresh pack's manifest, computed on master 7f170830 under the pinned ``now``. The .docx entry's
#: checksum differs between two builds of the same code, and its size follows the zip library, so both are blank
#: (the document's text is pinned above). Files are (path, bytes, sha256).
MASTER_MANIFEST = {
    "freeze_state": "none",
    "generated_at": "2026-01-01T00:00:00Z",
    "grid_code": "Saudi Arabian Grid Code (SAGC) and its Technical Requirements for Grid Connection (TRGC) reports, published by SE / NGSA",
    "model_set": None,
    "pack_version": 1,
    "schema_version": 1,
    "since_submission": None,
    "submissions": [],
}
MASTER_GC08_MANIFEST = {
    **MASTER_MANIFEST,
    **{
        "deliverable": {
            "phase": 3,
            "title": "Sub-synchronous torsional interaction (SSTI) screening",
            "tool": "PSCAD",
            "trgc": "19",
        },
        "files": [
            [
                "data_list.csv",
                91,
                "271ed45531c70d8a386aaa245dd4e7349481af5f0fb82dda6e10a0babcf1f8ae",
            ],
            ["report/TRGC-19.docx", None, None],
            [
                "revision_log.csv",
                69,
                "eb102fc69ccd1654adf8dab732ea0e4f917beb2ab3c1d47490878adf7cbe463f",
            ],
            [
                "tables/GC-08-ssti_uif.csv",
                39,
                "a58c4e87c7b26b390ef65af8a351d884c4d0fa88bd030797a04b007138af656e",
            ],
            [
                "tables/GC-08-subsync_series_resonance.csv",
                114,
                "f8a6eccccd3a2c9b6042fd9372c535d231c1818b567e6facc1abdf2415623fe7",
            ],
        ],
        "skipped": [
            {"path": "report/TRGC-19.pdf", "reason": "PDF conversion is not available"}
        ],
        "sources": [
            {
                "label": "sub-synchronous interaction screens",
                "package": "GC-08",
                "state": "present",
            }
        ],
    },
}
MASTER_GC07_MANIFEST = {
    **MASTER_MANIFEST,
    **{
        "deliverable": {
            "phase": 2,
            "title": "Grid-code compliance study (RMS)",
            "tool": "PSS/E",
            "trgc": "06",
        },
        "files": [
            [
                "data_list.csv",
                113,
                "2db8283c40d8a411f123f8c307ff08e21409e4191c4500003e4620ef88cf9b66",
            ],
            ["report/TRGC-06.docx", None, None],
            [
                "revision_log.csv",
                69,
                "eb102fc69ccd1654adf8dab732ea0e4f917beb2ab3c1d47490878adf7cbe463f",
            ],
            [
                "tables/GC-07-gc07_cases.csv",
                3426,
                "a276d0de020badea4ab405b426b4ae64cab09e2fc9d62ad012b92589303abbf8",
            ],
            [
                "tables/GC-07-gc07_rows.csv",
                71,
                "6ae6dbeba46b5731efc5926b4eec0d14825546a5673f16bc95b93689cecaf4ab",
            ],
        ],
        "skipped": [
            {"path": "report/TRGC-06.pdf", "reason": "PDF conversion is not available"}
        ],
        "sources": [
            {"label": "PSS/E study results", "package": "GC-04", "state": "pending"},
            {
                "label": "judged dynamic results and benchmarks",
                "package": "GC-07",
                "state": "present",
            },
        ],
    },
}


def _blanked(manifest):
    files = [
        [f["path"], None, None]
        if f["path"].endswith(".docx")
        else [f["path"], f["bytes"], f["sha256"]]
        for f in manifest["files"]
    ]
    return {**manifest, "files": files}


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def test_a_fresh_pack_is_masters(campus_run, monkeypatch):
    monkeypatch.setattr(pack, "now", lambda: "2026-01-01T00:00:00Z")
    _unrelated(campus_run)
    manifest, text, tables = _build(campus_run, "GC-08")
    assert (_sha(text), tables) == MASTER_GC08
    assert _blanked(manifest) == MASTER_GC08_MANIFEST


def test_a_fresh_judged_pack_is_masters(judged_run, monkeypatch):
    monkeypatch.setattr(pack, "now", lambda: "2026-01-01T00:00:00Z")
    _unrelated(judged_run[0])
    manifest, text, tables = _build(judged_run[0], "GC-07")
    assert (_sha(text), {k: _sha(v) for k, v in tables.items()}) == MASTER_GC07
    assert _blanked(manifest) == MASTER_GC07_MANIFEST


def _change(project, what):
    """Move what the campus run is compared with; the reason the pack then gives."""
    if what in ("campus", "both"):
        _edit_campus(project)
    if what in ("grid_code", "both"):
        # The same code published again with other content: the pack still builds under it.
        used = ce.campus_dir(project) / "run" / ce.PROFILE_USED_FILE
        used.write_text(
            json.dumps({**json.loads(used.read_text()), "sha256": "0" * 64})
        )
    if what == "no_grid_code_record":
        (ce.campus_dir(project) / "run" / ce.PROFILE_USED_FILE).unlink()
    return {
        "campus": sources.CAMPUS_CHANGED,
        "grid_code": sources.GRID_CODE_CHANGED,
        "both": sources.BOTH_CHANGED,
        "no_grid_code_record": sources.GRID_CODE_UNKNOWN,
    }[what]


def _assert_marked(project, package, fresh, reason):
    state, got = sources.read(project, package)
    assert state == "out_of_date"
    assert [t.rows for t in got] == [t.rows for t in fresh]  # marked, not altered
    assert [t.caption for t in got] == [f"{reason} {t.caption}" for t in fresh]
    state, text, tables = _pack(project, package)
    assert state == "out_of_date" and len(tables) == len(fresh)
    assert all(v.startswith(f"# {reason}\n") for v in tables.values())
    section = _results_section(text)
    assert section.count(reason) == len(fresh) + 1  # each caption and the callout
    label = cat.PACKAGE_LABELS[package]
    assert f"Gap: {label[:1].upper()}{label[1:]}. {reason}" in section


CHANGES = ["campus", "grid_code", "both", "no_grid_code_record"]


@pytest.mark.parametrize("what", CHANGES)
def test_the_pack_marks_out_of_date_gc08_tables(campus_run, what):
    state, fresh = sources.read(campus_run, "GC-08")
    assert state == "present" and fresh
    reason = _change(campus_run, what)
    _assert_marked(campus_run, "GC-08", fresh, reason)
    section = _results_section(_pack(campus_run, "GC-08")[1])
    assert "Some feeding results are out of date." in section
    assert "not in yet" not in section


@pytest.mark.parametrize("what", ["campus", "grid_code"])
def test_the_pack_marks_an_out_of_date_gc07_judgment(judged_run, what):
    project, _run = judged_run
    state, fresh = sources.read(project, "GC-07")
    assert state == "present" and fresh
    reason = _change(project, what)
    assert cj.get_judgment(project)["stale"] is False  # it still matches its pack
    _assert_marked(project, "GC-07", fresh, reason)


def _older(project, monkeypatch, what):
    """Leave the run without a check the app makes now, its inputs as they are."""
    if what == "chosen_hours":
        (ce.campus_dir(project) / "run" / ce.cs.HOURS_JSON).unlink()
    elif what == "bays":
        rated = ce.campus_dir(project) / "run" / ce.cs.SWITCHGEAR_RATING_CSV
        pd.read_csv(rated).drop(columns="bays_note").to_csv(rated, index=False)
    else:
        check = {
            "links_unchecked": "unstated_not_recorded",
            "unit_not_built": "_counted_unbuilt",
            "cable_full_current": "_cable_bought_at_full_current",
            "other_years": "_units_in_other_years",
            "assumed_level_unsaid": "_assumed_level_unsaid",
        }[what]
        monkeypatch.setattr(ce, check, lambda _: True)


@pytest.mark.parametrize("what", sorted(sources.OLDER_THAN))
def test_a_run_older_than_a_check_says_so_and_not_that_an_input_changed(
    campus_run, monkeypatch, what
):
    _, fresh = sources.read(campus_run, "GC-08")
    assert ce.run_changes(campus_run) == ()
    _older(campus_run, monkeypatch, what)
    assert ce.run_changes(campus_run) == (what,)
    assert ce.get_state(campus_run)["stale"] is True
    _assert_marked(campus_run, "GC-08", fresh, sources.OLDER_THAN[what])


def test_an_old_run_whose_campus_file_changed_too_says_both(campus_run, monkeypatch):
    _, fresh = sources.read(campus_run, "GC-08")
    _older(campus_run, monkeypatch, "chosen_hours")
    _edit_campus(campus_run)
    both = f"{sources.CAMPUS_CHANGED} {sources.OLDER_THAN['chosen_hours']}"
    _assert_marked(campus_run, "GC-08", fresh, both)


def test_the_tracker_shows_an_out_of_date_source(campus_run):
    def feed():
        return next(
            f
            for d in tracker.state(campus_run)["deliverables"]
            for f in d["feeds"]
            if f["package"] == "GC-08"
        )

    assert (feed()["state"], feed()["available"]) == ("present", True)
    _edit_campus(campus_run)
    assert (feed()["state"], feed()["available"]) == ("out_of_date", False)
    assert feed()["withheld"] is None  # its tables are in the pack, marked


@pytest.mark.parametrize("cause", [cj.JUDGE_AGAIN, cj.NEW_RUN])
@pytest.mark.parametrize("campus_moved_too", [False, True])
def test_a_judgment_of_another_pack_is_out_of_date_and_not_printed(
    judged_run, campus_moved_too, cause
):
    project, run = judged_run
    if cause == cj.NEW_RUN:
        side = run / cj.JUDGMENT_SOURCE_FILE
        side.write_text(json.dumps({**json.loads(side.read_text()), "bundle": "gone"}))
    else:
        path = cj._judgment_files(run)[0]
        judgment = json.loads(path.read_text())
        judgment["header"]["data_hash"] = "another pack"
        path.write_text(json.dumps(judgment))
    if campus_moved_too:
        _edit_campus(project)
    assert sources.read(project, "GC-07") == ("out_of_date", None)
    feeds = [f for d in tracker.state(project)["deliverables"] for f in d["feeds"]]
    assert next(f["withheld"] for f in feeds if f["package"] == "GC-07") == cause
    state, text, tables = _pack(project, "GC-07")
    assert state == "out_of_date" and not tables
    label = cat.PACKAGE_LABELS["GC-07"]
    section = _results_section(text)
    said = f"{label[:1].upper()}{label[1:]}. {judgment_source.WITHHELD}"
    assert f"Not established: {said}" in section
    assert "Note: Some feeding results" not in section
    # TRGC 08 has this source alone: the withheld judgment, not a pending source, leaves it not established
    manifest, text, _tables = _build(project, "GC-07", "08")
    assert [s["state"] for s in manifest["sources"]] == ["out_of_date"]
    section = _results_section(text)
    assert f"Not established: {said}" in section
    assert "Note: Some feeding results" not in section
    assert f"The {label} is not in yet." not in section
    if cause == cj.JUDGE_AGAIN and not campus_moved_too:  # the advice clears it
        cj.judge(
            project, json.loads((run / cj.JUDGMENT_SOURCE_FILE).read_text())["bundle"]
        )
        assert sources.read(project, "GC-07")[0] == "present"


@pytest.mark.parametrize("package", ["GC-07", "GC-08"])
@pytest.mark.parametrize("missing", ["manifest", "campus", "network"])
def test_a_missing_file_reads_unavailable_never_present(
    judged_run, monkeypatch, package, missing
):
    from models.report import Table
    from services.grid_compliance import ssti_source

    project, run = judged_run
    if (
        package == "GC-08"
    ):  # only the freshness check is under test: the tables read other files
        monkeypatch.setattr(
            ssti_source,
            "gc08_tables",
            lambda p: sources.judged_against_run(
                p, [Table(table_id="t", columns=["a"], rows=[], caption="c")]
            ),
        )
    assert sources.read(project, package)[0] == "present"
    d = ce.campus_dir(project)
    {
        "manifest": run / ce.cs.CAMPUS_MANIFEST,
        "campus": d / ce.CAMPUS_FILE,
        "network": project_registry.project_dir(project) / ce.NETWORK_FILE,
    }[missing].unlink()
    assert sources.read(project, package) == ("unavailable", None)


def test_a_source_whose_freshness_cannot_be_checked_is_unavailable(
    campus_run, monkeypatch
):
    def broken(*_a):
        raise ValueError("manifest")

    monkeypatch.setattr(ce, "_inputs_changed", broken)
    assert sources.read(campus_run, "GC-08") == ("unavailable", None)


@pytest.mark.parametrize("method", ["least_cost", "milp"])
def test_the_investment_case_leaves_out_equipment_of_another_grid_code(
    client, install_network, session_ctx, _auth_db, monkeypatch, method
):

    from tests import test_investment_case_campus_route as IC

    calls = IC._fake_adapter(monkeypatch)
    IC._save(client, install_network, f"ood_ic_{method}")
    with IC._row(_auth_db, session_ctx, client) as (_db, row):
        fake_investment(row, IC._purchase())
        run = ce.campus_dir(row) / "run"
        code = "generic_assumed"
        grid_code_setting.put(row, code)
        (run / ce.PROFILE_USED_FILE).write_text(
            json.dumps({"profile": code, "sha256": ce.profile_fingerprint(row, code)})
        )
        if (
            method == "milp"
        ):  # the least-cost run's files, as a finished job leaves them
            milp, settings = ce.campus_dir(row) / ce.MILP_SUBDIR, {"k": 1}
            shutil.copytree(run, milp)
            (ce.campus_dir(row) / ce.SETTINGS_FILE).write_text(json.dumps(settings))
            table = ce.cs.INVESTMENT_CSV
            inputs = {table: ce._file_digest(run / table)}
            (milp / ce.MILP_BASIS_FILE).write_text(
                json.dumps(
                    {
                        "settings": settings,
                        "inputs": inputs,
                        "solve_rules": ce._milp_solve_rules(),
                    }
                )
            )
            (milp / ce.MILP_SUMMARY_FILE).write_text(
                json.dumps({"summary": {"hours_rule": HOURS_RULE}, "fallback": None})
            )
        assert ce._owner_source(row)[0] == method
        IC._put_fin(client, IC._s2_inputs(currency="EUR", currency_year=2025))
        body = IC._run(client)
        assert body["status"] == "done", body
        assert calls[-1]["extra_assets"] and "campus_study_stale" not in body["flags"]
        _unrelated(row)
        assert client.get(IC.STUDY_URL).json()["report"]["stale"] is False

        grid_code_setting.put(row, "eu_rfg_dcc_ce")
        out = ce.owner_assets_response(row)
        assert (out["study_method"], out["stale"]) == (method, True)
    report = client.get(IC.STUDY_URL).json()["report"]
    assert report["stale"] is True and report["changed"] == ["extra_assets"]
    body = IC._run(client)
    assert body["status"] == "done" and calls[-1]["extra_assets"] == ()
    assert "campus_study_stale" in body["flags"]


def test_no_campus_run_is_not_out_of_date(hub):  # noqa: F811
    grid_code_setting.put(hub, "generic_assumed")
    assert ce.owner_assets_response(hub)["stale"] is False
    assert sources.read(hub, "GC-08") == ("pending", None)


def test_only_a_run_on_an_assumed_level_without_the_rule_reads_older(tmp_path):
    run = tmp_path
    (run / ce.cs.COMPLIANCE_CSV).write_text("check\n")

    def reads(source, record):
        (run / ce.cs.CAMPUS_YAML).write_text(
            f"campus: {{pcc: {{sk_max_mva: {{value: 1.0, source: {source}}}}}}}\n"
        )
        (run / ce.cs.REQUIREMENT_JSON).write_text(json.dumps(record))
        return ce._assumed_level_unsaid(run)

    assert reads("assumed", {})
    assert not reads("assumed", {"assumed_fault_rule": ce.cs.ASSUMED_FAULT_RULE})
    assert not reads("datasheet", {})
