"""DC chain 19 PR 2: the BESS table's stage-4 inputs from the project, the read route and the chat read tool."""

from __future__ import annotations

import json
import time

import pytest

from services.adequacy import bess_four_stage as bfs
from services.adequacy import bess_stage4_inputs as S4
from services.compare import intent_jobs
from tests.test_bess_four_stage import _inputs, _net
from tests.test_reserve_products import _dc_project
from tests import test_viewer_role_gate as gate

# The viewer-role world fixture the chat dispatch test reads (as tests/test_dc_study_chain_read_tools.py).
baseline, helpers_state, world = gate.baseline, gate.helpers_state, gate.world

RELIABILITY = {"q": 0.001, "mttr_hours": 8.0, "source": "datasheet"}
SIZED = {"final": {"sizes": {"charger:s": 6.0, "store:s": 4.0}}}


def _basis(monkeypatch, criterion):
    """The study basis holding `criterion` as its availability row (None: no row)."""
    criteria = {} if criterion is None else {"availability": criterion}
    monkeypatch.setattr(
        "services.study_chain.study_basis", lambda d: {"basis": {"criteria": criteria}}
    )


def _table(n_net, s4, **kw):
    from services.adequacy import sizing_loop_runner as slr

    return slr.bess_requirement(n_net, SIZED, _inputs(**{**s4, **kw}))


def _stage4(t):
    return next(s for s in t["groups"]["load_side"]["stages"] if s["stage"] == 4)


# ── stage-4 inputs from the project ──────────────────────────────────────────


def test_a_genset_backup_gives_no_strings_and_stage_4_says_so(tmp_path, monkeypatch):
    _basis(monkeypatch, {"value": 0.876, "unit": "h/yr"})
    n = _dc_project(tmp_path, {"mode": "genset"})
    s4 = S4.stage4_inputs(n, tmp_path, {})
    assert s4["backup_sizing"] is None and s4["bess_input_notes"] == []
    t = _table(_net(role="load_side"), s4, string_reliability=RELIABILITY)
    st = _stage4(t)
    assert st["status"] == "not_sized" and st["reason"].startswith(
        "no battery backup strings"
    )
    assert t["notes"] == []


def test_a_bess_backup_and_a_target_size_stage_4_with_the_subsystem_key(
    tmp_path, monkeypatch
):
    from services.adequacy import dc_backup
    from services.study_chain.availability import METRIC_KEY, availability_from_lole

    _basis(monkeypatch, {"value": 0.876, "unit": "h/yr"})
    n = _dc_project(tmp_path, {"mode": "bess"})
    s4 = S4.stage4_inputs(n, tmp_path, {})
    b = s4["backup_sizing"]
    assert (
        b["strings"] == len(dc_backup.string_names(b))
        and b["strings"] >= b["strings_n"] >= 1
    )
    assert s4["availability_target"] == availability_from_lole(0.876)
    t = _table(_net(role="load_side"), s4, string_reliability=RELIABILITY)
    st = _stage4(t)
    assert st["status"] == "sized" and st["value"] >= b["strings_n"]
    a = t["groups"]["load_side"]["availability"]
    assert a["key"] == bfs.STRING_KEY != METRIC_KEY
    assert (
        a["target"] == s4["availability_target"]
        and a["reliability_source"] == "datasheet"
    )
    assert a["indicative"] is False
    # GK A S3: the basis row the target came from, cited beside the site metric.
    assert a["target_basis"] == {
        "criterion": "availability",
        "label": "Availability target",
        "value": 0.876,
        "unit": "h/yr",
    }
    assert t["site_metric"]["key"] == METRIC_KEY


def test_without_a_reliability_stage_4_names_the_missing_input(tmp_path, monkeypatch):
    _basis(monkeypatch, {"value": 0.876, "unit": "h/yr"})
    n = _dc_project(tmp_path, {"mode": "bess"})
    st = _stage4(_table(_net(role="load_side"), S4.stage4_inputs(n, tmp_path, {})))
    assert (st["status"], st["reason"]) == (
        "not_sized",
        "no per-string reliability input",
    )


def test_the_template_default_basis_holds_no_target_so_stage_4_waits(tmp_path):
    n = _dc_project(tmp_path, {"mode": "bess"})
    s4 = S4.stage4_inputs(n, tmp_path, {})
    assert s4["availability_target"] is None and s4["availability_basis"] is None
    assert s4["bess_input_notes"] == [
        "stage 4: the study basis holds no availability target"
    ]
    st = _stage4(_table(_net(role="load_side"), s4, string_reliability=RELIABILITY))
    assert st["reason"] == "no availability target (issue 17)"


def test_a_project_without_a_dc_load_spec_is_named_in_the_notes(tmp_path, monkeypatch):
    _basis(monkeypatch, {"value": 0.876, "unit": "h/yr"})
    s4 = S4.stage4_inputs(None, tmp_path, {"xr": 3.0})
    assert (
        s4["xr"] == 3.0
        and s4["backup_sizing"] is None
        and s4["availability_target"] is not None
    )
    [note] = s4["bess_input_notes"]
    assert (
        note.startswith("stage 4: no backup strings read (")
        and "template metadata" in note
    )
    t = _table(_net(role="load_side"), s4)
    assert t["notes"] == [note]
    assert _stage4(t)["reason"].startswith("no battery backup strings")


def test_a_spec_that_fails_validation_is_named_never_read_as_genset(
    tmp_path, monkeypatch
):
    from services.adequacy import dc_backup

    _basis(monkeypatch, {"value": 0.876, "unit": "h/yr"})
    n = _dc_project(tmp_path, {"mode": "bess"})
    meta = json.loads((tmp_path / dc_backup.META_FILE).read_text())
    meta["dc_load"]["spec"]["backup"] = {"mode": "not-a-mode"}
    (tmp_path / dc_backup.META_FILE).write_text(json.dumps(meta))
    s4 = S4.stage4_inputs(n, tmp_path, {})
    assert s4["backup_sizing"] is None
    [note] = s4["bess_input_notes"]
    assert (
        note.startswith("stage 4: the project's backup setting cannot be read (")
        and "invalid field" in note
    )


def test_unreadable_island_settings_are_named(tmp_path, monkeypatch):
    _basis(monkeypatch, {"value": 0.876, "unit": "h/yr"})
    n = _dc_project(tmp_path, {"mode": "bess"})
    (tmp_path / "island_config.json").write_text("[]")
    assert S4.stage4_inputs(n, tmp_path, {})["bess_input_notes"] == [
        "stage 4: no backup strings read (the island settings cannot be read)"
    ]
    (tmp_path / "island_config.json").unlink()
    s4 = S4.stage4_inputs(n, tmp_path, {})
    assert s4["backup_sizing"] is None
    assert s4["bess_input_notes"] == [
        "stage 4: no backup strings read (the island settings cannot be read)"
    ]


def test_a_backup_size_bess_refuses_is_named(tmp_path, monkeypatch):
    from services.adequacy import dc_backup

    _basis(monkeypatch, {"value": 0.876, "unit": "h/yr"})
    n = _dc_project(tmp_path, {"mode": "bess"})

    def refuse(*a, **kw):
        raise dc_backup.DcBackupError("backup: fade past nameplate", "backup")

    monkeypatch.setattr(dc_backup, "size_bess", refuse)
    s4 = S4.stage4_inputs(n, tmp_path, {})
    assert s4["backup_sizing"] is None
    assert s4["bess_input_notes"] == [
        "stage 4: the backup strings cannot be sized (backup: fade past nameplate)"
    ]


@pytest.mark.parametrize(
    ("criterion", "note"),
    [
        (
            {"value": 0.876, "unit": "%"},
            "stage 4: the study basis gives its availability target in %, not h/yr",
        ),
        (
            {"value": 0.876},
            "stage 4: the study basis gives no unit for its availability target",
        ),
        (
            {"value": "x", "unit": "h/yr"},
            "stage 4: the study basis's availability target cannot be read (",
        ),
        (
            {"value": -1.0, "unit": "h/yr"},
            "stage 4: the study basis's availability target cannot be read (",
        ),
        (
            {"value": None, "unit": "h/yr"},
            "stage 4: the study basis holds no availability target",
        ),
        (None, "stage 4: the study basis holds no availability target"),
    ],
)
def test_a_target_the_basis_gives_in_another_form_is_named(
    tmp_path, monkeypatch, criterion, note
):
    _basis(monkeypatch, criterion)
    s4 = S4.stage4_inputs(None, tmp_path, {})
    assert s4["availability_target"] is None and s4["availability_basis"] is None
    notes = [m for m in s4["bess_input_notes"] if "study basis" in m]
    assert len(notes) == 1 and notes[0].startswith(note)


def test_an_unreadable_basis_is_named(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "services.study_chain.study_basis",
        lambda d: {"basis": None, "problem": "bad json"},
    )
    s4 = S4.stage4_inputs(None, tmp_path, {})
    assert (
        "stage 4: the study basis cannot be read (bad json)" in s4["bess_input_notes"]
    )
    monkeypatch.setattr("services.study_chain.study_basis", lambda d: {"basis": None})
    assert (
        "stage 4: the study basis cannot be read (none stored)"
        in S4.stage4_inputs(None, tmp_path, {})["bess_input_notes"]
    )


@pytest.mark.parametrize("field", S4.SERVER_SET)
def test_a_request_setting_a_server_set_input_is_refused(tmp_path, field):
    with pytest.raises(S4.Stage4InputRefusal, match=f"^{field} is not an input"):
        S4.stage4_inputs(None, tmp_path, {field: None})


def test_the_inputs_given_are_not_changed(tmp_path, monkeypatch):
    _basis(monkeypatch, {"value": 0.876, "unit": "h/yr"})
    given = {"xr": 2.0, "string_reliability": RELIABILITY}
    out = S4.stage4_inputs(None, tmp_path, given)
    assert given == {"xr": 2.0, "string_reliability": RELIABILITY}
    assert out["string_reliability"] == RELIABILITY


# ── the endpoint passes them in; nothing enters the fingerprint (GK A F7) ───


def test_the_comparison_passes_the_stage4_inputs_and_keeps_them_out_of_the_fingerprint(
    client, api_project, monkeypatch
):
    from tests import test_intent_comparison_endpoint as E
    from tests.test_intent_table import _result

    E.stub_project_inputs(monkeypatch)
    monkeypatch.setattr(
        "services.adequacy.sizing_loop_runner._check_inputs", lambda n, inp: None
    )
    seen = []

    def fake_run(network, config, inp, **kw):
        seen.append((inp.backup_sizing, inp.availability_target, inp.bess_input_notes))
        return {**_result(), "bess_requirement": {"refused": "stub"}}

    monkeypatch.setattr("services.adequacy.sizing_loop_runner.run_sizing", fake_run)
    name = api_project()
    records = []
    without = lambda n, d, inputs: dict(inputs)  # noqa: E731 (no stage-4 inputs at all)
    for fill in (
        without,
        lambda n, d, inputs: {
            **inputs,
            "backup_sizing": None,
            "availability_target": 0.99,
            "bess_input_notes": ["n0.99"],
        },
        lambda n, d, inputs: {
            **inputs,
            "backup_sizing": None,
            "availability_target": 0.999,
            "bess_input_notes": ["n0.999"],
        },
    ):
        monkeypatch.setattr("services.adequacy.bess_stage4_inputs.stage4_inputs", fill)
        intent_jobs.clear()
        assert (
            E._post(client, name, [{"intent": "A"}, {"intent": "B"}]).status_code == 202
        )
        records.append(_done(client))
    assert [s[1] for s in seen] == [None, None, 0.99, 0.99, 0.999, 0.999]
    assert seen[0][2] == [] and seen[2][2] == ["n0.99"]
    assert (
        records[0]["fingerprint"]
        == records[1]["fingerprint"]
        == records[2]["fingerprint"]
    )
    assert json.dumps(records[0]["inputs"], sort_keys=True) == json.dumps(
        records[2]["inputs"], sort_keys=True
    )
    assert records[0]["inputs"] == records[1]["inputs"]


def _done(client):
    import time

    end = time.time() + 10
    while time.time() < end:
        rec = next(iter(intent_jobs._JOBS.values()))
        if rec["status"] != "running":
            return {k: v for k, v in rec.items() if k != "stop_event"}
        time.sleep(0.05)
    raise AssertionError("job did not finish")


@pytest.mark.parametrize("field", S4.SERVER_SET)
def test_a_request_setting_a_server_set_field_is_422_naming_it(
    client, api_project, monkeypatch, field
):
    """GK A S4: through the endpoint, one case per field; no job starts."""
    from tests import test_intent_comparison_endpoint as E

    E.stub_project_inputs(monkeypatch)
    name = api_project()
    r = client.post(
        E.URL.format(name),
        json={
            "intents": [{"intent": "A"}, {"intent": "B"}],
            "critical_mw": 80.0,
            "inputs": {**E.INPUTS, field: None},
        },
    )
    assert r.status_code == 422 and f"{field} is not an input" in r.text
    assert not intent_jobs._JOBS


def test_the_loop_result_is_identical_with_and_without_the_stage4_inputs():
    """GK A S5 (F7): every loop output but the table, and the network fingerprints, are byte-identical."""
    from tests.test_bess_four_stage import BACKUP, _strip
    from tests.test_sizing_loop_runner import _config, _fingerprints, _tiny

    from services.adequacy import sizing_loop_runner as slr

    n, cfg = _tiny(), _config()
    before = _fingerprints(n, cfg)
    off = slr.run_sizing(n, cfg, _inputs())
    on = slr.run_sizing(
        n,
        cfg,
        _inputs(
            backup_sizing=BACKUP,
            availability_target=0.999,
            string_reliability=RELIABILITY,
            availability_basis={
                "criterion": "availability",
                "label": "x",
                "value": 8.76,
                "unit": "h/yr",
            },
            bess_input_notes=["stage 4: a note"],
        ),
    )
    assert _fingerprints(n, cfg) == before
    assert _strip(on) == _strip(off)
    assert on["bess_requirement"]["notes"][-1] == "stage 4: a note"


# ── the read route ───────────────────────────────────────────────────────────

URL = "/api/projects/{}/bess-requirement"


class _Spec:
    def __init__(self, intent):
        self.intent = intent


def _job(uuid, rows, **kw):
    import time

    intent_jobs.start(
        uuid,
        [_Spec(r["intent"]) for r in rows],
        lambda stop, note: {"rows": rows},
        **kw,
    )
    end = time.time() + 5
    while intent_jobs.get(uuid)["status"] == "running" and time.time() < end:
        time.sleep(0.01)


def _uuid(client, name):
    from sqlalchemy import select

    from db import session as _db
    from db.models import Project

    with _db.SessionLocal() as db:
        return str(
            db.execute(select(Project.id).where(Project.name == name)).scalar_one()
        )


@pytest.fixture
def table():
    from services.adequacy import sizing_loop_runner as slr

    return slr.bess_requirement(_net(role="load_side"), SIZED, _inputs())


@pytest.fixture(autouse=True)
def _clean_jobs():
    intent_jobs.clear()
    yield
    intent_jobs.clear()


def _row(intent, table, status="converged", outcome="pass"):
    return {
        "intent": intent,
        "status": status,
        "outcome": outcome,
        "bess_requirement": table,
        "sheet": None,
    }


def test_the_route_is_null_before_a_run_and_after_the_record_is_cleared(
    client, api_project, table
):
    name = api_project()
    r = client.get(URL.format(name))
    assert (r.status_code, r.json()) == (200, None)
    _job(_uuid(client, name), [_row("A", table)])
    assert client.get(URL.format(name)).json() is not None
    intent_jobs.clear()  # as a restart does: the record lives in memory
    assert client.get(URL.format(name)).json() is None


def test_the_route_gives_the_table_per_intent_and_none_from_a_partial_loop(
    client, api_project, table
):
    name = api_project()
    _job(
        _uuid(client, name),
        [
            _row("A", table),
            _row("B", table, "aborted", "aborted"),
            _row("C", table, "failed", "failed"),
            _row("D", None, "not_converged", "fail"),
        ],
    )
    body = client.get(URL.format(name)).json()
    assert body["status"] == "done" and body["job_id"] and body["error"] is None
    assert body["intents"] == [
        {"intent": "A", "outcome": "pass", "bess_requirement": table},
        {"intent": "B", "outcome": "aborted", "bess_requirement": None},
        {"intent": "C", "outcome": "failed", "bess_requirement": None},
        {"intent": "D", "outcome": "fail", "bess_requirement": None},
    ]
    assert set(body) == {
        "job_id",
        "status",
        "error",
        "finished_at",
        "intents",
        "sidecars_changed",
        "out_of_date",
        "could_not_check",
    }
    assert body["out_of_date"] == []
    one = client.get(URL.format(name), params={"intent": "B"}).json()
    assert one["intents"] == [
        {"intent": "B", "outcome": "aborted", "bess_requirement": None}
    ]


def test_a_running_job_lists_only_the_intents_it_finished(client, api_project, table):
    """GK B (101) 4/5: a running job's finished row carries its table, a partial row none; an intent the run
    holds but has not reached is 200 with its state and a null table, never 422."""
    import threading

    name = api_project()
    go, noted = threading.Event(), threading.Event()

    def work(stop, note):
        note("A", "done", _row("A", table))
        note("B", "done", _row("B", table, "aborted", "aborted"))
        note("C", "running", None)
        noted.set()
        go.wait(5)
        return {"rows": [_row("A", table), _row("B", table, "aborted", "aborted")]}

    intent_jobs.start(
        _uuid(client, name), [_Spec("A"), _Spec("B"), _Spec("C"), _Spec("D")], work
    )
    try:
        assert noted.wait(5)
        body = client.get(URL.format(name)).json()
        assert body["status"] == "running" and body["intents"] == [
            {"intent": "A", "outcome": "pass", "bess_requirement": table},
            {"intent": "B", "outcome": "aborted", "bess_requirement": None},
        ]
        for intent, state in (("C", "running"), ("D", "queued")):
            r = client.get(URL.format(name), params={"intent": intent})
            assert r.status_code == 200 and r.json()["intents"] == [
                {
                    "intent": intent,
                    "outcome": None,
                    "bess_requirement": None,
                    "state": state,
                }
            ]
        assert client.get(URL.format(name), params={"intent": "E"}).status_code == 422
    finally:
        go.set()


def test_the_polled_comparison_payload_is_unchanged_by_the_table(
    client, api_project, table
):
    name = api_project()
    uuid = _uuid(client, name)
    volatile = ("job_id", "started_at", "finished_at")

    def polled(t):
        intent_jobs.clear()
        _job(uuid, [_row("A", t), _row("B", t)])
        body = client.get(f"/api/projects/{name}/intent-comparison").json()
        return json.dumps(
            {k: v for k, v in body.items() if k not in volatile}, sort_keys=True
        )

    with_table = polled(table)
    assert with_table == polled(None)
    assert (
        "bess_requirement" not in with_table and "bess_sources_sha256" not in with_table
    )


#: GET .../intent-comparison's payload for `_job(uuid, [_row("A", t), _row("B", t)])` as master serves it
#: serves it, volatile fields left out (GK B (101), condition 3): the BESS work adds nothing to the poll.
POLLED_ON_MASTER = {
    "error": None,
    "fingerprint": None,
    "inputs": None,
    "progress": {"A": "queued", "B": "queued"},
    "rows": [
        {
            "intent": "A",
            "outcome": "pass",
            "sheet_flags": None,
            "sheet_ok": None,
            "status": "converged",
        },
        {
            "intent": "B",
            "outcome": "pass",
            "sheet_flags": None,
            "sheet_ok": None,
            "status": "converged",
        },
    ],
    "sidecar_digests": None,
    "sidecars_changed": None,
    "status": "done",
}


def test_the_polled_comparison_payload_is_masters_literal(client, api_project, table):
    name = api_project()
    _job(_uuid(client, name), [_row("A", table), _row("B", table)])
    body = client.get(f"/api/projects/{name}/intent-comparison").json()
    assert {
        k: v
        for k, v in body.items()
        if k not in ("job_id", "started_at", "finished_at")
    } == (POLLED_ON_MASTER)


def test_out_of_date_names_each_change_since_the_run(
    client, api_project, table, monkeypatch
):
    import hashlib

    name = api_project()
    uuid = _uuid(client, name)
    seen = []
    monkeypatch.setattr(
        "services.adequacy.bess_stage4_inputs.sources_sha256",
        lambda d: seen.append(d) or "now",
    )

    def run(**kw):
        intent_jobs.clear()
        _job(uuid, [_row("A", table)], **kw)
        return client.get(URL.format(name)).json()["out_of_date"]

    assert run(bess_sources_sha256="now") == []
    sha = hashlib.sha256((seen[0] / "network.nc").read_bytes()).hexdigest()
    assert run(fingerprint={"network_sha256": sha}, bess_sources_sha256="now") == []
    assert run(fingerprint={"network_sha256": "x"}) == [
        "the saved network changed since the comparison ran"
    ]
    assert run(bess_sources_sha256="then") == [
        "the backup setting or the study basis's availability target changed since the comparison ran"
    ]
    import pathlib

    real = pathlib.Path.read_bytes

    def unreadable(self):
        if self.name == "network.nc":
            raise PermissionError("no")
        return real(self)

    monkeypatch.setattr(pathlib.Path, "read_bytes", unreadable)
    # GK B (101) 1: a side that cannot be read is "could not check", never current.
    assert run(fingerprint={"network_sha256": "x"}, bess_sources_sha256="now") == []
    assert (
        "could not check whether the saved network changed (the saved network could not be read)"
        in client.get(URL.format(name)).json()["could_not_check"]
    )
    monkeypatch.setattr(pathlib.Path, "read_bytes", real)
    (seen[0] / "network.nc").rename(seen[0] / "network.nc.away")
    try:
        assert run(fingerprint={"network_sha256": sha}, bess_sources_sha256="now") == [
            "the saved network changed since the comparison ran"
        ]
    finally:
        (seen[0] / "network.nc.away").rename(seen[0] / "network.nc")
    monkeypatch.setattr("routers.compare._sidecars_changed", lambda d, rec: True)
    assert run() == [
        "the island settings, cuts or grid limits changed since the comparison ran"
    ]


# ── GK B (101): every fingerprint field, through a real POST .../intent-comparison ─────────


@pytest.fixture
def posted(client, api_project, monkeypatch):
    """A comparison POSTed on the project (sizing and the PoC values stubbed, as test_intent_comparison_endpoint
    does) under the project's own grid code, with the stage-4 digest held; returns (name, GET's two lists)."""
    import time

    from tests.test_intent_comparison_endpoint import INPUTS, stub_project_inputs
    from tests.test_intent_table import _result

    monkeypatch.setattr(
        "services.adequacy.sizing_loop_runner._check_inputs", lambda n, inp: None
    )
    stub_project_inputs(monkeypatch)
    monkeypatch.setattr(
        "services.adequacy.sizing_loop_runner.run_sizing", lambda *a, **k: _result()
    )
    monkeypatch.setattr("services.grid_code_setting.resolve", lambda row: {"id": "g1"})
    monkeypatch.setattr(
        "services.adequacy.bess_stage4_inputs.sources_sha256", lambda d: "s"
    )
    name = api_project()
    r = client.post(
        f"/api/projects/{name}/intent-comparison",
        json={
            "intents": [{"intent": "A"}, {"intent": "B"}],
            "critical_mw": 80.0,
            "inputs": INPUTS,
        },
    )
    assert r.status_code == 202, r.text
    uuid = _uuid(client, name)
    end = time.time() + 10
    while intent_jobs.get(uuid)["status"] == "running":
        assert time.time() < end
        time.sleep(0.02)

    def get():
        body = client.get(URL.format(name)).json()
        return body["out_of_date"], body["could_not_check"]

    return name, get


def test_a_fresh_run_is_current_on_every_fingerprint_field(posted):
    _, get = posted
    assert get() == ([], [])


def test_a_saved_network_change_reads_out_of_date(posted, monkeypatch):
    _, get = posted
    import pathlib

    real = pathlib.Path.read_bytes
    monkeypatch.setattr(
        pathlib.Path,
        "read_bytes",
        lambda self: real(self) + (b"x" if self.name == "network.nc" else b""),
    )
    assert get() == (["the saved network changed since the comparison ran"], [])


def test_a_grid_code_change_reads_out_of_date(posted, monkeypatch):
    _, get = posted
    monkeypatch.setattr("services.grid_code_setting.resolve", lambda row: {"id": "g2"})
    changed, unknown = get()
    assert changed == ["the grid code changed from g1 to g2 since the comparison ran"]
    monkeypatch.setattr("services.grid_code_setting.resolve", lambda row: {"id": None})
    assert get()[1][0] == (
        "could not check whether the grid code changed (it is not set or cannot be read)"
    )


def test_an_input_change_reads_out_of_date(posted, monkeypatch):
    """The project's PoC X/R, read by `project_inputs` when the request names none, moves `inputs_sha256`."""
    _, get = posted
    monkeypatch.setattr("services.project_settings.poc_xr", lambda d: 7.5)
    assert get() == (
        [
            "the comparison's inputs (PoC link, ramp limit, DC load envelope, PoC values or X/R) changed since "
            "the comparison ran"
        ],
        [],
    )
    monkeypatch.setattr(
        "routers.compare._intent_inputs",
        lambda *a, **k: (_ for _ in ()).throw(ValueError("gone")),
    )
    assert get() == (
        [],
        [
            "could not check whether the comparison's inputs changed (they no longer resolve)"
        ],
    )


def test_a_held_io_lock_reads_could_not_check_without_waiting(posted):
    """GK B (101) 2: the polled read never waits on the NetCDF writer's lock."""
    import time

    from services.pypsa_service import PyPSAService

    _, get = posted
    lock = PyPSAService.get_netcdf_io_lock()
    assert lock.acquire(timeout=5)
    try:
        t = time.monotonic()
        changed, unknown = get()
        assert time.monotonic() - t < 2
    finally:
        lock.release()
    assert changed == [] and unknown == [
        "could not check whether the saved network changed (the network is being written)",
        "could not check whether the comparison's inputs changed (the saved network was not read)",
    ]


def test_a_grid_code_the_run_asked_for_stays_current_when_the_projects_changes(
    posted, client, monkeypatch
):
    """The request's own grid code is the one compared, not the project's (mutant: request without it)."""
    name, get = posted
    from tests.test_intent_comparison_endpoint import INPUTS

    monkeypatch.setattr(
        "services.campus_electrical_service.grid_code_profile",
        lambda row, code: {"id": code},
    )
    monkeypatch.setattr(
        "services.design_intent.grid_code_warnings", lambda spec, profile: []
    )
    intent_jobs.clear()
    r = client.post(
        f"/api/projects/{name}/intent-comparison",
        json={
            "intents": [{"intent": "A"}, {"intent": "B"}],
            "critical_mw": 80.0,
            "inputs": INPUTS,
            "grid_code": "asked",
        },
    )
    assert r.status_code == 202, r.text
    uuid = _uuid(client, name)
    end = time.time() + 10
    while intent_jobs.get(uuid)["status"] == "running":
        assert time.time() < end
        time.sleep(0.02)
    monkeypatch.setattr(
        "services.grid_code_setting.resolve", lambda row: {"id": "other"}
    )
    assert get() == ([], [])


def _recorded(client, api_project, monkeypatch, **kw):
    """A job recorded with `kw` (fingerprint, request) on a project whose network is unchanged."""
    import hashlib

    name = api_project()
    uuid = _uuid(client, name)
    seen = []
    monkeypatch.setattr(
        "services.adequacy.bess_stage4_inputs.sources_sha256",
        lambda d: seen.append(d) or "s",
    )
    _job(uuid, [_row("A", None)], bess_sources_sha256="s")
    client.get(URL.format(name))  # the route reads the project's directory: `seen`
    sha = hashlib.sha256((seen[0] / "network.nc").read_bytes()).hexdigest()
    intent_jobs.clear()
    fp = {"network_sha256": sha, **kw.pop("fingerprint", {})}
    _job(uuid, [_row("A", None)], bess_sources_sha256="s", fingerprint=fp, **kw)
    body = client.get(URL.format(name)).json()
    return body["out_of_date"], body["could_not_check"]


_REQ = {
    "intents": [{"intent": "A"}],
    "critical_mw": 80.0,
    "inputs": {},
    "grid_code": None,
}
_NO_REQUEST = "could not check whether the comparison's inputs changed (the run recorded no request)"
_NO_GRID = (
    "could not check whether the grid code changed (it is not set or cannot be read)"
)


def test_an_inputs_digest_without_its_request_is_could_not_check(
    client, api_project, monkeypatch
):
    monkeypatch.setattr("services.grid_code_setting.resolve", lambda row: {"id": "g"})
    monkeypatch.setattr(
        "routers.compare._inputs_sha256_now",
        lambda *a: pytest.fail("recomputed without a request"),
    )
    changed, unknown = _recorded(
        client,
        api_project,
        monkeypatch,
        fingerprint={"grid_code": "g", "inputs_sha256": "i"},
    )
    assert changed == [] and _NO_REQUEST in unknown


def test_a_request_without_an_inputs_digest_is_could_not_check(
    client, api_project, monkeypatch
):
    monkeypatch.setattr("services.grid_code_setting.resolve", lambda row: {"id": "g"})
    monkeypatch.setattr(
        "routers.compare._inputs_sha256_now",
        lambda *a: pytest.fail("compared with no digest"),
    )
    changed, unknown = _recorded(
        client, api_project, monkeypatch, fingerprint={"grid_code": "g"}, request=_REQ
    )
    assert changed == [] and unknown == [_NO_REQUEST]


def test_a_run_with_no_grid_code_is_could_not_check_not_changed(
    client, api_project, monkeypatch
):
    monkeypatch.setattr("services.grid_code_setting.resolve", lambda row: {"id": "g"})
    monkeypatch.setattr("routers.compare._inputs_sha256_now", lambda *a: "i")
    changed, unknown = _recorded(
        client,
        api_project,
        monkeypatch,
        fingerprint={"inputs_sha256": "i"},
        request=_REQ,
    )
    assert (changed, unknown) == ([], [_NO_GRID])


def test_a_project_row_gone_after_authorization_is_404(
    client, api_project, monkeypatch
):
    from db.models import Organization

    name = api_project()
    _job(_uuid(client, name), [_row("A", None)])
    monkeypatch.setattr(
        "routers.compare.ProjectRow", Organization
    )  # db.get finds no such row
    r = client.get(URL.format(name))
    assert r.status_code == 404 and "not found" in r.text


def test_the_stage4_sources_digest_moves_with_the_basis_and_the_backup(
    tmp_path, monkeypatch
):
    from services.adequacy import dc_backup

    _basis(monkeypatch, {"value": 0.876, "unit": "h/yr"})
    _dc_project(tmp_path, {"mode": "bess"})
    first = S4.sources_sha256(tmp_path)
    assert S4.sources_sha256(tmp_path) == first
    _basis(monkeypatch, {"value": 1.0, "unit": "h/yr"})
    second = S4.sources_sha256(tmp_path)
    assert second != first
    meta = json.loads((tmp_path / dc_backup.META_FILE).read_text())
    meta["dc_load"]["spec"]["backup"]["autonomy_h"] = 9.0
    (tmp_path / dc_backup.META_FILE).write_text(json.dumps(meta))
    assert S4.sources_sha256(tmp_path) != second
    assert len(S4.sources_sha256(tmp_path / "missing")) == 64


def test_an_intent_the_run_does_not_hold_is_422_naming_the_ones_it_does(
    client, api_project, table
):
    name = api_project()
    _job(_uuid(client, name), [_row("A", table), _row("B", None)])
    r = client.get(URL.format(name), params={"intent": "C"})
    assert r.status_code == 422
    d = r.json()["detail"]
    assert d["error_kind"] == "unknown_design_intent" and d["message"].endswith(
        "it holds A, B."
    )


def test_the_route_is_a_copy_not_the_job_record(client, api_project, table):
    name = api_project()
    uuid = _uuid(client, name)
    _job(uuid, [_row("A", table)])
    got = intent_jobs.bess_requirements(uuid)
    got["intents"][0]["bess_requirement"]["schema"] = "changed"
    assert (
        intent_jobs.bess_requirements(uuid)["intents"][0]["bess_requirement"]["schema"]
        == bfs.SCHEMA
    )


def test_another_orgs_project_is_refused(client, api_project, table, other_org_client):
    name = api_project()
    _job(_uuid(client, name), [_row("A", table)])
    r = other_org_client.get(URL.format(name))
    assert r.status_code in (403, 404) and "Power" not in r.text


def test_the_table_holds_no_money_field(table):
    """GK B 6: the golden route surface is [] because SCHEMA 1 carries no cost."""
    text = json.dumps(table).lower()
    assert not any(w in text for w in ("eur", "cost", "capex", "price", "npv"))


# ── the chat read tool ───────────────────────────────────────────────────────


def _tool(monkeypatch, payload):
    from services.chat_dispatchers import bess_requirement as D

    calls = []
    monkeypatch.setattr(
        "services.study_chain.chat_scope.active_project", lambda: "proj"
    )
    monkeypatch.setattr(
        "services.chat_tools._route",
        lambda h, **kw: calls.append((h.__name__, kw)) or payload,
    )
    return D, calls


def _payload(rows, **kw):
    return {
        "job_id": "j",
        "status": "done",
        "error": None,
        "finished_at": 1.0,
        "sidecars_changed": False,
        "out_of_date": [],
        "intents": rows,
        **kw,
    }


def test_the_tool_says_no_comparison_is_held_in_this_server_session(monkeypatch):
    D, calls = _tool(monkeypatch, None)
    out = D.get_bess_requirement()
    assert out["status"] == "no_data" and out["kind"] == "bess_requirement"
    assert (
        "no intent comparison in this server session" in out["message"]
        and "Do NOT report a size of 0" in out["message"]
    )
    assert calls == [("get_bess_requirement", {"intent": None, "project": "proj"})]


def test_a_sized_table_names_the_binding_stage_per_quantity_per_group(
    monkeypatch, table
):
    D, calls = _tool(
        monkeypatch,
        _payload([{"intent": "A", "outcome": "pass", "bess_requirement": table}]),
    )
    got = D.get_bess_requirement("A")
    assert calls[0][1]["intent"] == "A"
    [r] = got["intents"]
    p = table["groups"]["load_side"]["quantities"]["power_mw"]["value"]
    assert r["summary"][0] == f"load-side: Power: {p:g} MW, set by stage 1 (power)"
    assert r["summary"][3] == (
        "load-side: Backup strings: not sized (no battery backup strings (genset backup "
        "or none given))"
    )
    assert all(
        line.startswith(("load-side: ", "generation-side: ")) for line in r["summary"]
    )
    assert not any(": 0 " in line for line in r["summary"])
    assert r["bess_requirement"]["groups"]["load_side"]["units"] == ["s"]


def test_a_quantity_raised_by_a_later_stage_names_that_stage():
    from services.compare.bess_requirement_view import summary

    q = {
        "label": "Power",
        "unit": "MW",
        "status": "sized",
        "value": 12.5,
        "binding_stage": 4,
        "reason": None,
    }
    assert summary({"groups": {"load_side": {"quantities": {"power_mw": q}}}}) == [
        "load-side: Power: 12.5 MW, set by stage 4 (availability)"
    ]
    q2 = {**q, "status": "not_sized", "value": None, "binding_stage": None}
    assert summary({"groups": {"g": {"quantities": {"p": q2}}}}) == [
        "g: Power: not sized (no driver)"
    ]


def test_the_string_availability_line_carries_the_subsystem_caveat():
    from services.compare.bess_requirement_view import summary

    a = {
        "label": "BESS string availability (subsystem)",
        "value_pct": 99.99,
        "strings": 4,
        "target_pct": 99.9,
        "indicative": False,
    }
    t = {"groups": {"load_side": {"quantities": {}, "availability": a}}}
    [line] = summary(t)
    assert line == (
        "load-side: BESS string availability (subsystem): 99.9900 % with 4 strings against a target of "
        "99.9000 % (the backup strings' own subsystem availability (a necessary floor), not the "
        "site's critical-load availability)"
    )
    [ind] = summary(
        {
            "groups": {
                "load_side": {
                    "quantities": {},
                    "availability": {**a, "indicative": True},
                }
            }
        }
    )
    assert (
        ind == line + "; indicative only: the per-string reliability is a placeholder"
    )


def test_refused_and_absent_tables_say_why(monkeypatch):
    D, _ = _tool(
        monkeypatch,
        _payload(
            [
                {
                    "intent": "A",
                    "outcome": "pass",
                    "bess_requirement": {"refused": "r"},
                },
                {"intent": "B", "outcome": "aborted", "bess_requirement": None},
            ]
        ),
    )
    a, b = D.get_bess_requirement()["intents"]
    assert a["summary"] == ["not built: r"] and a["bess_requirement"] == {
        "refused": "r"
    }
    assert b["summary"] == [
        "not built: this intent's sizing loop solved no round, or was aborted or failed"
    ]


@pytest.mark.parametrize(
    ("extra", "lead"),
    [
        (
            {"out_of_date": ["x changed", "y changed"]},
            ["out of date: x changed; y changed"],
        ),
        (
            {"status": "running"},
            [
                "running: the comparison is still running; only the intents it has finished "
                "are listed"
            ],
        ),
        (
            {"status": "failed", "error": "boom"},
            [
                "failed: the comparison stopped (boom); only the intents it "
                "finished are listed"
            ],
        ),
        (
            {"status": "failed"},
            [
                "failed: the comparison stopped (no reason recorded); only the intents it "
                "finished are listed"
            ],
        ),
        (
            {"status": "failed", "out_of_date": ["x"]},
            [
                "out of date: x",
                "failed: the comparison stopped (no "
                "reason recorded); only the intents it finished are listed",
            ],
        ),
        (
            {"status": "aborted"},
            [
                "aborted: the comparison was stopped; only the intents it finished are listed"
            ],
        ),
        (
            {
                "could_not_check": ["could not check whether c changed"],
                "out_of_date": ["x"],
            },
            ["could not check whether c changed", "out of date: x"],
        ),
    ],
)
def test_the_summary_leads_with_what_makes_the_run_not_current(
    monkeypatch, extra, lead
):
    D, _ = _tool(
        monkeypatch,
        _payload(
            [{"intent": "A", "outcome": "pass", "bess_requirement": None}], **extra
        ),
    )
    got = D.get_bess_requirement()
    [r] = got["intents"]
    assert r["summary"][: len(lead)] == lead and r["summary"][len(lead)].startswith(
        "not built:"
    )
    assert got["summary"] == lead
    # With no finished intent the run-level lines still reach the model.
    D, _ = _tool(monkeypatch, _payload([], **extra))
    assert D.get_bess_requirement()["summary"] == lead


def test_an_unfinished_intent_says_it_is_not_built_yet(monkeypatch):
    row = {"intent": "C", "outcome": None, "bess_requirement": None, "state": "queued"}
    D, _ = _tool(monkeypatch, _payload([row], status="running"))
    [r] = D.get_bess_requirement()["intents"]
    assert (
        r["summary"][-1]
        == "not built yet: this intent is queued in the running comparison"
    )


def test_the_tool_says_no_data_after_a_real_clear(world):
    """GK B (101): through the real dispatch and route, after `intent_jobs.clear()` (as a restart)."""
    from tests.test_dc_study_chain_read_tools import _result

    _job(str(world["project"]), [_row("A", None), _row("B", None)])
    assert _result(world, "get_bess_requirement")["intents"]
    intent_jobs.clear()
    out = _result(world, "get_bess_requirement")
    assert out["status"] == "no_data" and (
        "no intent comparison in this server session" in out["message"]
    )


def test_the_forwarded_table_and_the_summary_are_capped(monkeypatch, table):
    import copy

    from services.compare import bess_requirement_view as D

    big = copy.deepcopy(table)
    big["groups"]["load_side"]["units"] = [f"u{i}" for i in range(D.UNITS_CAP + 5)]
    big["groups"]["generation_side"]["units"] = [f"g{i}" for i in range(D.UNITS_CAP)]
    big["notes"] = [f"n{i}" for i in range(D.NOTES_CAP + 2)]
    out = D.capped_table(big)
    assert (
        out["groups"]["load_side"]["units"]
        == big["groups"]["load_side"]["units"][: D.UNITS_CAP]
    )
    assert out["groups"]["load_side"]["units_more"] == 5
    assert "units_more" not in out["groups"]["generation_side"]
    assert out["notes"] == big["notes"][: D.NOTES_CAP] and out["notes_more"] == 2
    small = D.capped_table(table)
    assert small == table and "notes_more" not in small
    assert (
        len(big["groups"]["load_side"]["units"]) == D.UNITS_CAP + 5
    )  # the input is not changed
    lines = D.summary(table, [f"lead {i}" for i in range(D.LINES_CAP)])
    assert (
        len(lines) == D.LINES_CAP and lines[-1] == "… 9 more lines in bess_requirement"
    )
    assert (
        len(D.summary(table, [f"lead {i}" for i in range(D.LINES_CAP - 8)]))
        == D.LINES_CAP
    )


def test_an_unknown_intent_is_refused_through_the_tool(monkeypatch, table):
    from fastapi import HTTPException

    from routers import compare
    from services.chat_dispatchers import bess_requirement as D

    class P:
        uuid, directory = "u-tool", None

    _job("u-tool", [_row("A", table)])
    monkeypatch.setattr("services.study_chain.chat_scope.active_project", lambda: P)
    monkeypatch.setattr("services.chat_tools._route", lambda h, **kw: h(**kw))
    assert compare.get_bess_requirement is not None
    with pytest.raises(HTTPException) as e:
        D.get_bess_requirement("Z")
    assert (
        e.value.status_code == 422
        and e.value.detail["error_kind"] == "unknown_design_intent"
    )


def test_the_description_claims_only_what_the_payload_carries():
    import re

    from harness.catalogue_tools import bess_requirement as C

    from services.chat_dispatchers import bess_requirement as D

    assert [t["name"] for t in C.TOOLS] == list(D.DISPATCHERS) == list(C.ROUTES)
    desc = json.dumps(C.TOOLS[0])
    top = re.search(r"Returns \{(.*?), intents: \[\{(.*?)\}\]\}", desc)
    assert top.group(1).split(", ") == [
        "job_id",
        "status",
        "error",
        "finished_at",
        "sidecars_changed",
        "out_of_date",
        "could_not_check",
        "summary",
    ]
    assert top.group(2).split(", ") == [
        "intent",
        "outcome",
        "bess_requirement",
        "summary",
    ]
    for state in (
        "no_data",
        "running",
        "failed",
        "refused",
        "not sized",
        "out of date",
        "could not check",
        "aborted",
        "not built yet",
        "unknown_design_intent",
        "units_more",
        "notes_more",
        "indicative",
        "subsystem",
    ):
        assert state in desc, state


def test_the_pick_record_does_not_carry_the_table(tmp_path, table, monkeypatch):
    """GK A F7: `chosen_sheet.choose` writes the picked row without the BESS table."""
    from services import control_settings
    from services.compare import chosen_sheet

    def files(sheet, j, c):
        j.write_text("{}")
        c.write_text("")
        return [j, c]

    monkeypatch.setattr(control_settings, "write_sheet_files", files)
    row = {
        "intent": "A",
        "status": "converged",
        "outcome": "pass",
        "sheet": {"ok": True, "flags": []},
        "bess_requirement": table,
    }
    record = {
        "job_id": "j",
        "status": "done",
        "rows": [row],
        "fingerprint": {"network_sha256": "x"},
        "started_at": 1.0,
    }
    chosen = chosen_sheet.choose(tmp_path, record, "A")
    assert "bess_requirement" not in chosen["row"] and chosen["row"]["intent"] == "A"
    saved = json.loads(
        (chosen_sheet.sheet_dir(tmp_path) / chosen_sheet.CHOSEN_FILE).read_text()
    )
    assert "bess_requirement" not in json.dumps(saved) and "Power" not in json.dumps(
        saved
    )


def test_an_unknown_intent_reaches_the_model_as_a_typed_refusal(world):
    """GK B 4: through the real tool dispatch, the model sees `unknown_design_intent` naming the held intents."""
    from tests.test_dc_study_chain_read_tools import _refusal

    _job(str(world["project"]), [_row("A", None), _row("B", None)])
    err = _refusal(world, "get_bess_requirement", {"intent": "Z"})
    assert (
        err["error_kind"] == "unknown_design_intent"
        and "it holds A, B." in err["message"]
    )


# ── edges the mutant run found untested ──────────────────────────────────────


def test_a_stored_planning_horizon_sets_the_backup_years(tmp_path, monkeypatch):
    from project_templates import eh_templates as t
    from services.adequacy import dc_backup

    _basis(monkeypatch, None)
    n = _dc_project(tmp_path, {"mode": "bess"})
    years = []
    real = dc_backup.size_bess
    monkeypatch.setattr(
        dc_backup,
        "size_bess",
        lambda *a, **kw: years.append(kw["years"]) or real(*a, **kw),
    )
    S4.stage4_inputs(n, tmp_path, {})
    meta = json.loads((tmp_path / dc_backup.META_FILE).read_text())
    native = t.NATIVE_PLANNING["eh_datacenter"]
    meta["planning"] = {"periods": [2030], "end_year": 2030 + native.analysis_years + 4}
    (tmp_path / dc_backup.META_FILE).write_text(json.dumps(meta))
    S4.stage4_inputs(n, tmp_path, {})
    assert years[0] == native.analysis_years and years[1] != years[0]


def test_a_basis_with_no_criteria_reads_as_no_target_and_still_digests(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        "services.study_chain.study_basis", lambda d: {"basis": {"criteria": None}}
    )
    assert S4.stage4_inputs(None, tmp_path, {})["bess_input_notes"][-1] == (
        "stage 4: the study basis holds no availability target"
    )
    with_criteria_none = S4.sources_sha256(tmp_path)
    monkeypatch.setattr(
        "services.study_chain.study_basis", lambda d: {"basis": None, "problem": "x"}
    )
    assert S4.sources_sha256(tmp_path) == with_criteria_none


def test_the_digest_moves_with_the_planning_horizon(tmp_path, monkeypatch):
    from services.adequacy import dc_backup

    _basis(monkeypatch, None)
    _dc_project(tmp_path, {"mode": "bess"})
    before = S4.sources_sha256(tmp_path)
    meta = json.loads((tmp_path / dc_backup.META_FILE).read_text())
    meta["planning"] = {"periods": [2030], "end_year": 2050}
    (tmp_path / dc_backup.META_FILE).write_text(json.dumps(meta))
    assert S4.sources_sha256(tmp_path) != before


def test_caps_hold_exactly_at_the_cap_and_tolerate_absent_lists(table):
    import copy

    from services.compare import bess_requirement_view as D

    lines = D.summary(table, [f"lead {i}" for i in range(D.LINES_CAP - 8)])
    assert len(lines) == D.LINES_CAP and not lines[-1].startswith("…")
    at = copy.deepcopy(table)
    at["notes"] = [f"n{i}" for i in range(D.NOTES_CAP)]
    at["groups"]["load_side"]["units"] = None
    del at["groups"]["generation_side"]["units"]
    out = D.capped_table(at)
    assert "notes_more" not in out and len(out["notes"]) == D.NOTES_CAP
    assert (
        out["groups"]["load_side"]["units"]
        == []
        == out["groups"]["generation_side"]["units"]
    )
    del at["notes"]
    assert D.capped_table(at)["notes"] == []


def test_an_intent_asked_of_a_run_with_no_finished_rows_names_the_held_ones(
    client, api_project
):
    import threading

    name = api_project()
    go = threading.Event()
    intent_jobs.start(
        _uuid(client, name),
        [_Spec("A")],
        lambda stop, note: go.wait(5) and {"rows": []},
    )
    try:
        r = client.get(URL.format(name), params={"intent": "Z"})
        assert r.status_code == 422 and r.json()["detail"]["message"].endswith(
            "it holds A."
        )
    finally:
        go.set()


def test_the_record_keeps_the_sidecar_digests_for_the_currency_check():
    intent_jobs.start(
        "u-d",
        [_Spec("A")],
        lambda stop, note: {"rows": []},
        sidecar_digests={"f": "1"},
        fingerprint={"network_sha256": "s"},
        bess_sources_sha256="b",
    )
    got = intent_jobs.bess_requirements("u-d")
    assert (got["sidecar_digests"], got["fingerprint"], got["bess_sources_sha256"]) == (
        {"f": "1"},
        {"network_sha256": "s"},
        "b",
    )


def test_without_stage4_inputs_the_table_has_no_target_basis_anywhere(table):
    """GK A (58) on S5: with no stage-4 input the availability block, and so `target_basis`, is absent; the
    table's shape is PR 1's, pinned as whole-dict literals."""
    assert set(table) == {"schema", "site_metric", "notes", "groups"}
    assert table["notes"] == []
    for g in table["groups"].values():
        assert set(g) == {"units", "stages", "quantities", "availability", "note"}
        assert g["availability"] is None
    assert table["groups"]["load_side"]["stages"][3] == {
        "stage": 4,
        "name": "availability",
        "quantity": "strings",
        "status": "not_sized",
        "value": None,
        "binding": None,
        "reason": "no battery backup strings (genset backup or none given)",
        "drivers": [],
    }
    assert "target_basis" not in json.dumps(table)


# ── GK A (58) NOT OK @eae20fbc: B1–B4 ───────────────────────────────────────


@pytest.mark.parametrize(
    ("planning", "kind"),
    [
        ({"periods": [2030]}, "the project's planning has no end year"),
        ({"periods": [2030], "end_year": "late"}, "the end year must be a whole year"),
        ({"periods": [None], "end_year": 2050}, "the periods must be whole years"),
        ({"periods": ["soon"], "end_year": 2050}, "the periods must be whole years"),
        (
            {"periods": "2030", "end_year": 2050},
            "the periods must be a list of whole years",
        ),
        # GK A (59) P1: a bool is never a year, and a fraction is not truncated.
        ({"periods": [True], "end_year": 2050}, "the periods must be whole years"),
        ({"periods": [2030.5], "end_year": 2050}, "the periods must be whole years"),
        ({"periods": [2030], "end_year": False}, "the end year must be a whole year"),
        ({"periods": [2030], "end_year": 2050.5}, "the end year must be a whole year"),
        (
            {"periods": [2030], "end_year": float("nan")},
            "the end year must be a whole year",
        ),
        (
            {"periods": [2030], "end_year": float("inf")},
            "the end year must be a whole year",
        ),
        ({"periods": ["2030"], "end_year": 2050}, "the periods must be whole years"),
        # P2: the horizon's own order.
        (
            {"periods": [2035, 2030], "end_year": 2050},
            "the periods must be increasing years",
        ),
        (
            {"periods": [2030, 2030], "end_year": 2050},
            "the periods must be increasing years",
        ),
        (
            {"periods": [2030, 2040], "end_year": 2035},
            "the end year must not be before the last period",
        ),
    ],
)
def test_a_malformed_planning_block_is_the_specs_refusal(
    tmp_path, monkeypatch, planning, kind
):
    """B1: each shape is a `DcBackupError`, so stage 4 names it in a note and the comparison still runs."""
    from project_templates import eh_templates as t
    from services.adequacy import dc_backup

    _basis(monkeypatch, None)
    n = _dc_project(tmp_path, {"mode": "bess"})
    meta = json.loads((tmp_path / dc_backup.META_FILE).read_text())
    meta["planning"] = planning
    (tmp_path / dc_backup.META_FILE).write_text(json.dumps(meta))
    # GK A (59): the user text names the field, literally, and never a Python class name.
    with pytest.raises(dc_backup.DcBackupError) as err:
        dc_backup.project_spec(tmp_path, t)
    assert str(err.value) == f"Planning: {kind}."
    assert not any(c in str(err.value) for c in ("KeyError", "ValueError", "TypeError"))
    s4 = S4.stage4_inputs(n, tmp_path, {})
    assert s4["backup_sizing"] is None
    assert s4["bess_input_notes"][0].startswith(
        f"stage 4: no backup strings read (Planning: {kind}."
    )


def test_an_integral_float_year_is_that_year(tmp_path, monkeypatch):
    """GK A (59) P1: 2030.0 is the year 2030 (JSON may carry it so); the end year may equal the last period."""
    from project_templates import eh_templates as t
    from services.adequacy import dc_backup

    _basis(monkeypatch, None)
    _dc_project(tmp_path, {"mode": "bess"})
    meta = json.loads((tmp_path / dc_backup.META_FILE).read_text())
    meta["planning"] = {"periods": [2030.0, 2035], "end_year": 2035.0}
    (tmp_path / dc_backup.META_FILE).write_text(json.dumps(meta))
    planning = dc_backup.project_spec(tmp_path, t)[2]
    assert planning == t.Planning((2030, 2035), 2035)
    assert all(type(y) is int for y in (*planning.years, planning.end_year))


def test_the_planning_log_names_the_field_and_value_only(tmp_path, monkeypatch, caplog):
    """GK A (59) P3: the kind and the offending value go to the log, never the project path."""
    import logging

    from project_templates import eh_templates as t
    from services.adequacy import dc_backup

    _basis(monkeypatch, None)
    _dc_project(tmp_path, {"mode": "bess"})
    meta = json.loads((tmp_path / dc_backup.META_FILE).read_text())
    meta["planning"] = {"periods": [2030.5], "end_year": 2050}
    (tmp_path / dc_backup.META_FILE).write_text(json.dumps(meta))
    with caplog.at_level(logging.INFO, logger=dc_backup.__name__):
        with pytest.raises(dc_backup.DcBackupError):
            dc_backup.project_spec(tmp_path, t)
    assert [r.getMessage() for r in caplog.records] == [
        "planning.periods refused: float 2030.5"
    ]
    assert str(tmp_path) not in caplog.text


def test_the_planning_log_cuts_a_long_value(tmp_path, monkeypatch, caplog):
    """GK A (59) P3: an offending value is logged as its repr cut at 80 characters."""
    import logging

    from project_templates import eh_templates as t
    from services.adequacy import dc_backup

    _basis(monkeypatch, None)
    _dc_project(tmp_path, {"mode": "bess"})
    meta = json.loads((tmp_path / dc_backup.META_FILE).read_text())
    meta["planning"] = {"periods": ["y" * 200], "end_year": 2050}
    (tmp_path / dc_backup.META_FILE).write_text(json.dumps(meta))
    with caplog.at_level(logging.INFO, logger=dc_backup.__name__):
        with pytest.raises(dc_backup.DcBackupError):
            dc_backup.project_spec(tmp_path, t)
    assert [r.getMessage() for r in caplog.records] == [
        "planning.periods refused: str " + repr("y" * 200)[:80]
    ]


@pytest.mark.parametrize("planning", [None, "absent"])
def test_an_absent_planning_entry_is_no_planning(tmp_path, monkeypatch, planning):
    """GK A (59) Q1: only an absent or null planning entry reads as no planning."""
    from project_templates import eh_templates as t
    from services.adequacy import dc_backup

    _basis(monkeypatch, None)
    _dc_project(tmp_path, {"mode": "bess"})
    meta = json.loads((tmp_path / dc_backup.META_FILE).read_text())
    if planning == "absent":
        meta.pop("planning", None)
    else:
        meta["planning"] = planning
    (tmp_path / dc_backup.META_FILE).write_text(json.dumps(meta))
    assert dc_backup.project_spec(tmp_path, t)[2] is None


@pytest.mark.parametrize(
    ("planning", "words"),
    [
        ([2030, 2040], "the project's planning is not a table"),
        ("2030", "the project's planning is not a table"),
        (0, "the project's planning is not a table"),
        ({"end_year": 2040}, "the project's planning has no periods"),
        ({"periods": [], "end_year": 2040}, "the project's planning has no periods"),
        ({"periods": None, "end_year": 2040}, "the project's planning has no periods"),
    ],
)
def test_a_present_but_unreadable_planning_block_is_refused(
    tmp_path, monkeypatch, caplog, planning, words
):
    """GK A (59) Q1, per GK A (48) G4-2: a planning entry that is not a table, or has no periods, is the spec's
    refusal (field "planning"), and the business case still sorts it as a planning refusal (its warning)."""
    import logging
    import types

    from project_templates import eh_templates as t
    from services.adequacy import dc_backup
    from services.business_case import linked_outputs

    _basis(monkeypatch, None)
    _dc_project(tmp_path, {"mode": "bess"})
    meta = json.loads((tmp_path / dc_backup.META_FILE).read_text())
    meta["planning"] = planning
    (tmp_path / dc_backup.META_FILE).write_text(json.dumps(meta))
    message = f"Planning: {words}."
    with pytest.raises(dc_backup.DcBackupError) as err:
        dc_backup.project_spec(tmp_path, t)
    assert str(err.value) == message
    assert err.value.field == "planning"
    with caplog.at_level(logging.WARNING, logger=linked_outputs.__name__):
        assert (
            linked_outputs._project_dc(types.SimpleNamespace(storage_dir=tmp_path))
            is None
        )
    assert message in caplog.text


@pytest.mark.parametrize("where", ["project_spec", "project_bess_sizing"])
def test_an_unnamed_error_propagates(tmp_path, monkeypatch, where):
    """B2: only the named refusals are caught; anything else is a real fault and raises."""
    from services.adequacy import dc_backup

    _basis(monkeypatch, None)
    n = _dc_project(tmp_path, {"mode": "bess"})

    def boom(*a, **kw):
        raise RuntimeError("not a refusal")

    monkeypatch.setattr(dc_backup, where, boom)
    with pytest.raises(RuntimeError, match="not a refusal"):
        S4.stage4_inputs(n, tmp_path, {})


#: B3: taken from master (08cb5e6e) by running this same flow there; only the saved network's sha256 is left out,
#: as its netCDF bytes differ between any two saves (checked below against the file that ran).
MASTER_INPUTS = {
    "sources": {"xr": "assumed"},
    "values": {
        "envelope": {"max": {}, "phases": []},
        "link": "poc",
        "pq": None,
        "ramp_mw_per_min": 10.0,
        "uc_inner": "project",
        "xr": None,
    },
}
MASTER_FINGERPRINT = {
    "grid_code": "eu_rfg_dcc_ce",
    "inputs_sha256": "7bb3ef43712e90dafd40ce293254d8987a088aa6c189c578e297a3d7845c5858",
}
MASTER_CHOSEN = {
    "files": {
        "control_settings.csv": "cb885f17e43aea1626a608df947f8319a07266f9d976385b074e56c52a27cd00",
        "control_settings.json": "c2621bcfea84e9db565995f00a53590f5fc0c7bc4954103185455c6a6b81cd5a",
    },
    "fingerprint": {
        "grid_code": "eu_rfg_dcc_ce",
        "inputs_sha256": "7bb3ef43712e90dafd40ce293254d8987a088aa6c189c578e297a3d7845c5858",
    },
    "format": "chosen_sheet v1. chosen.json holds {format, job_id, intent, status, outcome, sheet_ok, sheet_flag_count, row, fingerprint, comparison_started_at, chosen_at, files}. row is the picked intent-comparison row without its sheet; fingerprint is {network_sha256, grid_code, inputs_sha256} of the comparison (network_sha256 is the full-file sha256 of the project's saved network.nc that ran, null when it could not be pinned); files maps control_settings.json and control_settings.csv (the sheet, control_settings v1) to their sha256.",
    "intent": "A",
    "outcome": "pass",
    "row": {
        "assets": {
            "campus_poc": {"unit": "MW", "value": 90.0},
            "charger:bess": {"unit": "MW", "value": 80.0},
            "e_sm": {"unit": "MWh", "value": 2.0},
            "p_sm": {"unit": "MW", "value": 5.0},
            "q_dyn": {"unit": "Mvar", "value": 8.0},
            "q_ss": {"unit": "Mvar", "value": 12.0},
            "s_x:bess": {"unit": "Mvar", "value": 10.0},
            "store:bess": {"unit": "MWh", "value": 320.0},
        },
        "backup_autonomy_h": 4.0,
        "backup_energy_mwh": 320.0,
        "basis_note": "same LP; UC/MIP options not reproduced",
        "checks": [
            {
                "limit": None,
                "name": "transformer",
                "note": "",
                "state": "ok",
                "value": None,
            },
            {"limit": None, "name": "escr", "note": "", "state": "ok", "value": None},
            {
                "limit": None,
                "name": "harmonics",
                "note": "",
                "state": "not_run",
                "value": None,
            },
        ],
        "cost_eur": 1000000.0,
        "failing": [],
        "intent": "A",
        "not_run": ["harmonics"],
        "outcome": "pass",
        "statcom_mvar": 20.0,
        "status": "converged",
        "transformer_mva": 100.0,
        # Added after master's literal, by the transformer-cost fix (E8-01).
        "cost_rule": "transformer_included",
        # And by LOAD-PF-2: the reactive demand of the loads and of the links that draw power is counted.
        "load_rule": "power_factor_links",
        "loop_warnings": [],
        "loop_notes": [],
        "grid_code_warnings": [],
        "cost_note": None,
        "unresolved": [],
        "verdict": "v-converged",
        "warnings": [],
    },
    "sheet_flag_count": 1,
    "sheet_ok": False,
    "status": "converged",
}


def test_the_record_and_the_pick_are_masters_with_no_stage4_input(
    client, api_project, monkeypatch
):
    """B3: the recorded inputs, the fingerprint and the pick record are whole-dict literals from master."""
    import hashlib

    from tests import test_intent_comparison_endpoint as E

    monkeypatch.setattr(
        "services.adequacy.sizing_loop_runner._check_inputs", lambda n, inp: None
    )
    E.stub_project_inputs(monkeypatch)
    E._sheet_run(monkeypatch)
    seen = E._dir_of(monkeypatch)
    name = api_project()
    assert E._post(client, name, [{"intent": "A"}, {"intent": "B"}]).status_code == 202
    done = E._wait(client, name)
    rec = next(iter(intent_jobs._JOBS.values()))
    chosen = client.post(
        E.URL.format(name) + "/choose", json={"job_id": done["job_id"], "intent": "A"}
    ).json()
    sha = hashlib.sha256((seen["dir"] / "network.nc").read_bytes()).hexdigest()
    assert rec["inputs"] == MASTER_INPUTS
    assert rec["fingerprint"] == {**MASTER_FINGERPRINT, "network_sha256": sha}
    got = {
        k: v
        for k, v in chosen.items()
        if k not in ("job_id", "chosen_at", "comparison_started_at")
    }
    want = {
        **MASTER_CHOSEN,
        "fingerprint": {**MASTER_CHOSEN["fingerprint"], "network_sha256": sha},
    }
    assert got == want


def test_a_target_without_a_basis_row_omits_target_basis(tmp_path, monkeypatch):
    """B4: the key is absent, not null; the block is pinned as a key-set literal."""
    from tests.test_bess_four_stage import BACKUP

    t = _table(
        _net(role="load_side"),
        {},
        backup_sizing=BACKUP,
        availability_target=0.999,
        string_reliability=RELIABILITY,
    )
    a = t["groups"]["load_side"]["availability"]
    assert set(a) == {
        "key",
        "label",
        "availability",
        "value_pct",
        "downtime_minutes_per_year",
        "target",
        "target_pct",
        "meets_target",
        "strings",
        "k",
        "reliability_source",
        "indicative",
        "verdict_note",
        "note",
    }
    assert "target_basis" not in json.dumps(t)


def test_reserve_products_sizes_on_the_stored_planning_horizon(tmp_path, monkeypatch):
    """GK A (58): `_derive_dc` passes the project's planning to the shared helper (its drop mutant survived)."""
    from project_templates import eh_templates as t
    from services.adequacy import dc_backup
    from services.solver import reserve_products as RP

    n = _dc_project(tmp_path, {"mode": "bess"})
    native = t.NATIVE_PLANNING["eh_datacenter"]
    meta = json.loads((tmp_path / dc_backup.META_FILE).read_text())
    meta["planning"] = {"periods": [2030], "end_year": 2030 + native.analysis_years + 4}
    (tmp_path / dc_backup.META_FILE).write_text(json.dumps(meta))
    years = []
    real = dc_backup.size_bess
    monkeypatch.setattr(
        dc_backup,
        "size_bess",
        lambda *a, **kw: years.append(kw["years"]) or real(*a, **kw),
    )
    RP.derive_backup(n, tmp_path)
    assert years and years[0] != native.analysis_years


@pytest.mark.parametrize(
    ("planning", "words"),
    [
        ([2030, 2040], "the project's planning is not a table"),
        ({"end_year": 2040}, "the project's planning has no periods"),
        (
            {"periods": [2040, 2030], "end_year": 2050},
            "the periods must be increasing years",
        ),
    ],
)
def test_the_architecture_compare_shows_the_planning_refusal_as_is(
    tmp_path, monkeypatch, planning, words
):
    """GK A (60), UX 2 ask 8: dc_architecture rewrites "backup:" to "Power architecture:"; a planning refusal
    carries no "backup:", so it passes through whole, with no engine prefix and no doubled label."""
    from project_templates import eh_templates as t
    from services import dc_architecture
    from services.adequacy import dc_backup

    _basis(monkeypatch, None)
    _dc_project(tmp_path, {"mode": "bess"})
    meta = json.loads((tmp_path / dc_backup.META_FILE).read_text())
    meta["planning"] = planning
    (tmp_path / dc_backup.META_FILE).write_text(json.dumps(meta))
    with pytest.raises(dc_architecture.DcArchitectureError) as err:
        dc_architecture.compare_project(tmp_path, t)
    assert str(err.value) == f"Planning: {words}."
