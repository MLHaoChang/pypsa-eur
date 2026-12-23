"""Assistant-assurance 06, A5.2 S6c: Island and Grid-forming prove the data
they displayed.

Island reads the island study, the island report and the cuts; Grid-forming
the grid-forming settings and the control strategy. Each view reads the open
hub project's campus files under one guard and binds each part's hash and
state: shown, not run (the payload's own "nothing yet" answer, kept and
bound) or unreadable (its source raised), never collapsed (GK B S4). Island
also binds the island study's date and the campus run's freshness (the Out of
date pill). Each view re-reads its campus digest after the part reads and
refuses a run that moved under it (GK B S2). Island answers 204 only when
every part is not run; Grid-forming always serves its states (its sections
render the not-run payloads' own words and actions). Payloads are literals
here, never the adapter's.
"""

# ruff: noqa: F811 (the `baseline` fixture is imported, then taken as an argument)
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import pathlib

import pytest

from harness import displayed_adapters, navigation
from routers import results_displayed
from routers.results_displayed import canonical
from services import campus_electrical_service as ce
from services import campus_island_cuts as cic
from services import campus_island_report as cir
from services import campus_island_tuning as cit
from services import control_strategy as cst
from services import result_views
from tests.test_aa06_displayed_s3a import _ack_body, _issue, _outcome, _turn
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

TABS = ["island", "grid_forming"]
PARTS = {
    "island": displayed_adapters.ISLAND_PARTS,
    "grid_forming": displayed_adapters.GRID_FORMING_PARTS,
}
PROJECT = "Tool Baseline"
# Each part and the old route the tab read it from.
ROUTES = {
    "study": "island",
    "report": "island/report",
    "cuts": "island/cuts",
    "gfm": "island/gfm-settings",
    "control_strategy": "island/control-strategy",
}
TABLE = pathlib.Path(__file__).parents[2] / (
    "frontend/src/utils/displayedBindingKeys.json"
)
# GK B S5: the "report shows a result" predicate, one case table.
REPORT_CASES = (
    pathlib.Path(__file__).parent / "fixtures" / "aa06_island_report_cases.json"
)


# ── Literal payloads: each part shown, and each part's own not-run answer ───

SHOWN = {
    "study": {
        "config": {"units": []},
        "study": {"rows": [{"case": "ride", "ok": True}]},
        "study_at": "2026-12-01T10:00:00+00:00",
        "presets": [],
        "warnings": [],
    },
    "report": {
        "tables": [
            {"group": "inputs", "rows": [1]},
            {"group": "ride_through", "rows": [{"t_s": 0.2}]},
        ]
    },
    "cuts": {
        "limit": 5,
        "max_trials": 3,
        "applied": [],
        "trials": [],
        "proposed": [{"period": 2030, "hour": 4, "kind": "inertia"}],
    },
    "gfm": {
        "state": "ready",
        "reason": None,
        "recommendation": {"units": [{"id": "b1", "h": 4.0}]},
        "applied": None,
        "island_rows_now": True,
        "recommended_at": "2026-12-02T09:00:00+00:00",
    },
    "control_strategy": {
        "state": "ready",
        "reason": None,
        "label": "GFM at the PoC",
        "rows": [{"unit": "b1", "control": "gfm"}],
    },
}
NOT_RUN = {
    "study": {
        "config": {"units": []},
        "study": None,
        "study_at": None,
        "presets": [],
        "warnings": [],
    },
    "report": {"tables": [{"group": "inputs", "rows": [1]}]},
    "cuts": {"limit": 5, "max_trials": 3, "proposed": [], "applied": [], "trials": []},
    "gfm": {
        "state": "not_run",
        "reason": "no campus run",
        "recommendation": None,
        "applied": None,
        "island_rows_now": False,
        "recommended_at": None,
    },
    "control_strategy": {"state": "not_run", "reason": "no campus run", "rows": []},
}
# Where each part's source is read (the routes and the views both call it).
SOURCES = {
    "study": (ce, "get_island"),
    "report": (cir, "island_report"),
    "cuts": (cic, "get_cuts"),
    "gfm": (cit, "get_settings"),
    "control_strategy": (cst, "proposal"),
}


class Campus:
    """The stubbed campus sources: each part's payload (or a raise), and the
    campus run's staleness."""

    def __init__(self, monkeypatch):
        self.payloads = copy.deepcopy(SHOWN)
        self.stale = False
        self.calls: list[str] = []
        for part, (module, name) in SOURCES.items():
            monkeypatch.setattr(module, name, self._source(part))
        monkeypatch.setattr(ce, "get_state", self._state)

    def _source(self, part):
        def read(_project, *_a, **_k):
            self.calls.append(part)
            out = self.payloads[part]
            if isinstance(out, Exception):
                raise out
            return copy.deepcopy(out)

        return read

    def _state(self, _project):
        if isinstance(self.stale, Exception):
            raise self.stale
        return {"stale": self.stale}

    def set(self, **parts):
        for part, how in parts.items():
            self.payloads[part] = (
                {"shown": SHOWN, "not_run": NOT_RUN}[how][part]
                if how in ("shown", "not_run")
                else RuntimeError("the source cannot be read")
            )


@pytest.fixture
def hub(baseline, monkeypatch):
    return Campus(monkeypatch)


def _get(client, tab, **params):
    return client.get(f"/api/results/displayed/{tab}", params=params or None)


def _old(client, part):
    response = client.get(f"/api/campus-electrical/{PROJECT}/{ROUTES[part]}")
    assert response.status_code == 200, response.text
    return response.json()


def _sha(payload):
    return hashlib.sha256(canonical(payload).encode()).hexdigest()


def _ack_ok(client, ack):
    response = client.post("/api/chat/ui-ack", json=_ack_body(ack))
    assert response.status_code == 200, response.text
    assert response.json()["verification"] == "browser_displayed_data"


def _refused_409(client, body, action_id):
    response = client.post("/api/chat/ui-ack", json=body)
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_kind"] == "ui_ack_mismatch"
    assert _outcome(client, action_id) == "submitted"


def _project(project_id):
    from services import chat_tools, project_registry

    with chat_tools._acting() as (db, user):
        return project_registry.resolve_project(db, user, project_id)


def _campus_run(project_id) -> pathlib.Path:
    run = ce.campus_dir(_project(project_id)) / "run"
    run.mkdir(parents=True, exist_ok=True)
    return run


# ── Byte-equal parity with the old routes ───────────────────────────────────


@pytest.mark.parametrize("tab", TABS)
def test_the_view_is_every_old_route_byte_equal(client, hub, tab):
    body = _get(client, tab).json()
    data, binding = body["data"], body["binding"]
    assert list(data) == list(PARTS[tab])
    for part in PARTS[tab]:
        assert canonical(data[part]) == canonical(_old(client, part)), part
        assert data[part] == SHOWN[part]
        assert binding[f"{part}_sha256"] == _sha(SHOWN[part])
        assert binding[f"{part}_state"] == "shown"
    assert binding["data_sha256"] == _sha(data)


def test_the_island_binding_carries_the_study_date_and_freshness(client, hub):
    binding = _get(client, "island").json()["binding"]
    assert (binding["study_at"], binding["freshness"]) == (
        "2026-12-01T10:00:00+00:00",
        "current",
    )
    hub.stale = True
    assert _get(client, "island").json()["binding"]["freshness"] == "stale"
    hub.stale = RuntimeError("the campus state cannot be read")
    assert _get(client, "island").json()["binding"]["freshness"] == "unreadable"
    hub.set(study="not_run")
    assert _get(client, "island").json()["binding"]["study_at"] is None


# ── GK B S1: the 204 gate, one killing case per part ────────────────────────


@pytest.mark.parametrize("only", displayed_adapters.ISLAND_PARTS)
def test_island_with_only_one_part_shown_answers_200(client, hub, only):
    hub.set(**{p: "not_run" for p in displayed_adapters.ISLAND_PARTS if p != only})
    response = _get(client, "island")
    assert response.status_code == 200, response.text
    binding = response.json()["binding"]
    for part in displayed_adapters.ISLAND_PARTS:
        assert binding[f"{part}_state"] == ("shown" if part == only else "not_run")


def test_island_answers_204_only_when_every_part_is_not_run(client, hub):
    hub.set(study="not_run", report="not_run", cuts="not_run")
    response = _get(client, "island")
    assert response.status_code == 204
    assert "X-Results-State" not in response.headers


@pytest.mark.parametrize("only", displayed_adapters.GRID_FORMING_PARTS)
def test_grid_forming_with_only_one_part_shown_answers_200(client, hub, only):
    hub.set(
        **{p: "not_run" for p in displayed_adapters.GRID_FORMING_PARTS if p != only}
    )
    binding = _get(client, "grid_forming").json()["binding"]
    for part in displayed_adapters.GRID_FORMING_PARTS:
        assert binding[f"{part}_state"] == ("shown" if part == only else "not_run")


def test_grid_forming_with_nothing_run_serves_its_not_run_payloads_never_204(
    client, hub
):
    hub.set(gfm="not_run", control_strategy="not_run")
    response = _get(client, "grid_forming")
    assert response.status_code == 200, response.text
    body = response.json()
    for part in displayed_adapters.GRID_FORMING_PARTS:
        # the section renders the payload's own words and actions: kept and bound
        assert body["data"][part] == NOT_RUN[part]
        assert body["binding"][f"{part}_sha256"] == _sha(NOT_RUN[part])
        assert body["binding"][f"{part}_state"] == "not_run"


@pytest.mark.parametrize("state", ["stale", "incomplete", "not_evaluated"])
def test_a_control_strategy_out_of_date_or_incomplete_is_shown(client, hub, state):
    hub.payloads["control_strategy"] = {**SHOWN["control_strategy"], "state": state}
    hub.payloads["gfm"] = {**SHOWN["gfm"], "state": "stale"}
    binding = _get(client, "grid_forming").json()["binding"]
    assert (binding["gfm_state"], binding["control_strategy_state"]) == (
        "shown",
        "shown",
    )


# ── GK B S4: unreadable per part, never "not run" ───────────────────────────


@pytest.mark.parametrize("tab,part", [(t, p) for t in TABS for p in PARTS[t]])
def test_one_part_unreadable_keeps_the_others_shown(client, hub, tab, part):
    hub.set(**{part: "unreadable"})
    body = _get(client, tab).json()
    assert body["data"][part] is None
    assert body["binding"][f"{part}_state"] == "unreadable"
    assert body["binding"][f"{part}_sha256"] == _sha(None)
    for other in PARTS[tab]:
        if other != part:
            assert body["binding"][f"{other}_state"] == "shown"


@pytest.mark.parametrize("tab", TABS)
def test_every_part_unreadable_serves_its_states_never_204(client, hub, tab):
    hub.set(**{p: "unreadable" for p in PARTS[tab]})
    response = _get(client, tab)
    assert response.status_code == 200
    assert {response.json()["binding"][f"{p}_state"] for p in PARTS[tab]} == {
        "unreadable"
    }


def test_an_unreadable_report_beside_parts_not_run_is_not_204(client, hub):
    hub.set(study="not_run", cuts="not_run", report="unreadable")
    response = _get(client, "island")
    assert response.status_code == 200
    assert response.json()["binding"]["report_state"] == "unreadable"


# ── GK B S5: the "report shows a result" predicate, one case table ──────────


def _report_cases():
    return json.loads(REPORT_CASES.read_text())["cases"]


@pytest.mark.parametrize("case", _report_cases(), ids=lambda c: c["name"])
def test_the_report_predicate_follows_the_shared_case_table(client, hub, case):
    hub.payloads["report"] = case["report"]
    assert results_displayed._island_report_shown(case["report"]) is case["shown"]
    binding = _get(client, "island").json()["binding"]
    assert binding["report_state"] == ("shown" if case["shown"] else "not_run")


def test_the_case_table_holds_the_three_named_cases():
    names = {c["name"] for c in _report_cases()}
    assert {"only_inputs_tables", "empty_report", "one_non_inputs_table"} <= names


@pytest.mark.parametrize(
    "payload,shown",
    [
        ({**NOT_RUN["cuts"], "applied": [{"period": 2030, "hour": 4}]}, True),
        ({**NOT_RUN["cuts"], "trials": [{"n": 1}]}, True),
        (NOT_RUN["cuts"], False),
    ],
)
def test_cuts_are_shown_with_any_proposed_applied_or_trial(client, hub, payload, shown):
    hub.payloads["cuts"] = payload
    assert _get(client, "island").json()["binding"]["cuts_state"] == (
        "shown" if shown else "not_run"
    )


# ── GK B S6: a project that is not a hub ────────────────────────────────────


def _make_planning(project_id):
    import uuid

    from db.models import Project
    from services import chat_tools

    with chat_tools._acting() as (db, _user):
        row = db.get(Project, uuid.UUID(project_id))
        row.project_kind = "planning_dynamics"
        db.commit()


@pytest.mark.parametrize("tab", TABS)
def test_a_project_that_is_not_a_hub_answers_as_the_island_route(client, baseline, tab):
    _make_planning(baseline[1])
    old = client.get(f"/api/campus-electrical/{PROJECT}/island")
    response = _get(client, tab)
    assert old.status_code == 409
    assert (response.status_code, response.json()) == (old.status_code, old.json())
    assert response.json()["detail"]["error_kind"] == "campus_wrong_project_kind"


def test_a_fresh_hub_with_nothing_run_answers_204_from_the_real_sources(
    client, baseline
):
    assert _get(client, "island").status_code == 204


# ── The ACK: rendered binding, changed parts, changed project ───────────────


@pytest.mark.parametrize("tab", TABS)
def test_ack_of_the_rendered_default_binding_is_displayed_data(
    client, hub, baseline, tab
):
    _, ack = _issue(baseline[0], tab)
    assert ack["version"] == 2
    assert ack["source_binding"] == _get(client, tab).json()["binding"]
    _ack_ok(client, ack)


@pytest.mark.parametrize("change", ["apply", "take_back"])
def test_a_cut_applied_or_taken_back_after_display_refuses_the_ack(
    client, hub, baseline, change
):
    if change == "take_back":
        hub.payloads["cuts"]["applied"] = [
            {"period": 2030, "hour": 4, "kind": "inertia"}
        ]
    _, ack = _issue(baseline[0], "island")
    if change == "apply":
        hub.payloads["cuts"]["applied"] = [
            {"period": 2030, "hour": 4, "kind": "inertia"}
        ]
    else:
        hub.payloads["cuts"]["applied"] = []
    assert _get(client, "island").json()["binding"] != ack["source_binding"]
    _refused_409(client, _ack_body(ack), ack["action_id"])


@pytest.mark.parametrize("tab,part", [(t, p) for t in TABS for p in PARTS[t]])
def test_a_part_changed_after_display_refuses_the_ack(client, hub, baseline, tab, part):
    _, ack = _issue(baseline[0], tab)
    hub.set(**{part: "not_run"})
    _refused_409(client, _ack_body(ack), ack["action_id"])


def test_the_freshness_changed_after_display_refuses_the_island_ack(
    client, hub, baseline
):
    _, ack = _issue(baseline[0], "island")
    hub.stale = True
    _refused_409(client, _ack_body(ack), ack["action_id"])


@pytest.mark.parametrize("tab", TABS)
def test_ack_from_another_open_project_is_refused(client, hub, baseline, tab):
    ctx = baseline[0]
    _, ack = _issue(ctx, tab)
    original = ctx.project_uuid
    ctx.project_uuid = "00000000-0000-4000-8000-000000000001"
    try:
        assert client.post("/api/chat/ui-ack", json=_ack_body(ack)).status_code == 409
    finally:
        ctx.project_uuid = original
    assert _outcome(client, ack["action_id"]) == "submitted"


@pytest.mark.parametrize(
    "tab,field,value",
    [
        *[(t, f"{p}_sha256", "0" * 64) for t in TABS for p in PARTS[t]],
        *[(t, f"{p}_state", "unreadable") for t in TABS for p in PARTS[t]],
        ("island", "study_at", "2020-01-01T00:00:00+00:00"),
        ("island", "freshness", "stale"),
        ("island", "data_sha256", "0" * 64),
        ("grid_forming", "data_sha256", "0" * 64),
    ],
)
def test_ack_of_another_bound_value_is_refused_409(
    client, hub, baseline, tab, field, value
):
    _, ack = _issue(baseline[0], tab)
    body = copy.deepcopy(_ack_body(ack))
    body["source_binding"][field] = value
    assert displayed_adapters.valid_binding(
        displayed_adapters.ADAPTERS[tab], body["source_binding"]
    )
    _refused_409(client, body, ack["action_id"])


@pytest.mark.parametrize("tab", TABS)
@pytest.mark.parametrize("change", ["drop_key", "extra_key", "bool_freshness"])
def test_a_malformed_binding_is_refused(client, hub, baseline, tab, change):
    _, ack = _issue(baseline[0], tab)
    binding = copy.deepcopy(ack["source_binding"])
    if change == "drop_key":
        binding.pop(f"{PARTS[tab][0]}_state")
    elif change == "extra_key":
        binding["window_from"] = 0
    else:
        binding["freshness"] = True
    assert not displayed_adapters.valid_binding(
        displayed_adapters.ADAPTERS[tab], binding
    )


@pytest.mark.parametrize("tab", TABS)
def test_a_source_is_refused(client, hub, tab):
    response = _get(client, tab, source="study")
    assert response.status_code == 422
    assert response.json()["detail"]["error_kind"] == "source_not_offered"


# ── GK B S2: a campus run moved under the read is refused ───────────────────


_LAST_READ = {"island": "cuts", "grid_forming": "control_strategy"}


def _during_last_read(monkeypatch, tab, change):
    module, name = SOURCES[_LAST_READ[tab]]
    original = getattr(module, name)

    def read(*args, **kwargs):
        out = original(*args, **kwargs)
        change()
        return out

    monkeypatch.setattr(module, name, read)


def _touch(path: pathlib.Path):
    """A real content change with the mtime kept when the file exists: the
    digest hashes bytes, not st_mtime_ns (GK B (112) ask 2)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        st = path.stat()
        path.write_text(path.read_text() + " ")
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    else:
        path.write_text(" ")


def _campus_file(project, name) -> pathlib.Path:
    """Each file a part reads (`_campus_files`), by the name the case uses."""
    from services import campus_island_cuts as cic
    from services import campus_island_tuning as cit
    from services import project_registry

    run = ce.campus_dir(project) / "run"
    sidecar, study = ce._island_paths(project)
    return {
        "sidecar": sidecar,
        "study": study,
        "cuts_state": cic._cuts_path(project),
        "applied": cit._applied_path(project),
        "solver_config": project_registry.project_dir(project) / "solver_config.json",
        "manifest": run / ce.cs.CAMPUS_MANIFEST,
        "gfm_settings": run / ce.cs.GFM_SETTINGS_JSON,
        "freq_events": run / ce.cs.FREQ_EVENTS_CSV,
        "freq_cuts": run / cic.FREQ_CUTS_CSV,
        "freq_cuts_summary": run / cic.FREQ_CUTS_SUMMARY_JSON,
        "freq_summary": run / ce.cs.FREQ_SUMMARY_JSON,
        "strength": run / ce.cs.STRENGTH_CSV,
        "selected_hours": run / "campus_selected.csv",
        "grid_code_setting": ce.campus_dir(project) / "grid_code.json",
        "grid_code_profile": ce.grid_codes_dir(project) / "custom.yaml",
    }[name]


_CAMPUS_FILES = [
    "sidecar",
    "study",
    "cuts_state",
    "applied",
    "solver_config",
    "manifest",
    "gfm_settings",
    "freq_events",
    "freq_cuts",
    "freq_cuts_summary",
    "freq_summary",
    "strength",
    "selected_hours",
    "grid_code_setting",
    "grid_code_profile",
]


@pytest.mark.parametrize("tab", TABS)
@pytest.mark.parametrize("component", ["project_id", "freshness", *_CAMPUS_FILES])
def test_a_campus_run_moved_during_the_read_is_refused_409(
    client,
    hub,
    baseline,
    monkeypatch,
    tab,
    component,
):
    ctx, pid, _path = baseline
    _campus_run(pid)
    project = _project(pid)

    def change():
        if component == "project_id":
            ctx.project_uuid = "00000000-0000-4000-8000-000000000002"
        elif component == "freshness":
            hub.stale = True
        else:
            _touch(_campus_file(project, component))

    original = ctx.project_uuid
    _during_last_read(monkeypatch, tab, change)
    try:
        response = _get(client, tab)
    finally:
        ctx.project_uuid = original
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_kind"] == f"{tab}_run_changed"


@pytest.mark.parametrize("name", _CAMPUS_FILES)
def test_a_file_rewritten_with_its_mtime_kept_moves_the_digest(
    client, hub, baseline, name
):
    """By content (GK B (111) ask 2): same mtime, other bytes, other digest."""
    from routers import results_displayed as RD

    project = _project(baseline[1])
    path = _campus_file(project, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("a")
    st = path.stat()
    before = RD._campus_digest(project)
    path.write_text("b")
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert RD._campus_digest(project) != before


@pytest.mark.parametrize("tab", TABS)
@pytest.mark.parametrize("name", ["study", "gfm_settings", "freq_cuts"])
def test_a_campus_file_removed_during_the_read_is_refused_409(
    client, hub, baseline, monkeypatch, tab, name
):
    _campus_run(baseline[1])
    path = _campus_file(_project(baseline[1]), name)
    _touch(path)
    _during_last_read(monkeypatch, tab, path.unlink)
    response = _get(client, tab)
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_kind"] == f"{tab}_run_changed"


def _failing_read(monkeypatch, target, exc):
    original = pathlib.Path.read_bytes

    def read_bytes(self):
        if self == target:
            raise exc
        return original(self)

    monkeypatch.setattr(pathlib.Path, "read_bytes", read_bytes)


@pytest.mark.parametrize("tab", TABS)
def test_a_file_removed_between_listing_and_read_reads_as_absent(
    client, hub, baseline, monkeypatch, tab
):
    """GK B (111) hand-off: removed after it was listed, never a 500."""
    from routers import results_displayed as RD

    project = _project(baseline[1])
    path = _campus_file(project, "gfm_settings")
    _touch(path)
    _failing_read(monkeypatch, path, FileNotFoundError(str(path)))
    assert (str(path), None) in RD._campus_digest(project)[2]
    assert _get(client, tab).status_code == 200


def _failing_listing(monkeypatch, target, exc):
    original = pathlib.Path.iterdir

    def iterdir(self):
        if self == target:
            raise exc
        return original(self)

    monkeypatch.setattr(pathlib.Path, "iterdir", iterdir)


@pytest.mark.parametrize("tab", TABS)
def test_a_run_folder_removed_while_listed_lists_no_outputs(
    client, hub, baseline, monkeypatch, tab
):
    from routers import results_displayed as RD

    project = _project(baseline[1])
    run = _campus_run(baseline[1])
    _touch(run / ce.cs.GFM_SETTINGS_JSON)
    _failing_listing(monkeypatch, run, FileNotFoundError(str(run)))
    assert not any(p.parent == run for p in RD._campus_files(project))
    assert _get(client, tab).status_code == 200


@pytest.mark.parametrize("tab", TABS)
@pytest.mark.parametrize("folder", ["run", "grid_codes"])
def test_a_folder_that_cannot_be_listed_is_unreadable_never_500(
    client, hub, baseline, monkeypatch, tab, folder
):
    """GK B (112) ask 1: a PermissionError listing a folder stamps the folder
    "unreadable" in both digests, so the view is served."""
    from routers import results_displayed as RD

    project = _project(baseline[1])
    path = _campus_run(baseline[1]) if folder == "run" else ce.grid_codes_dir(project)
    path.mkdir(parents=True, exist_ok=True)
    _failing_listing(monkeypatch, path, PermissionError(str(path)))
    assert (str(path), "unreadable") in RD._campus_digest(project)[2]
    assert _get(client, tab).status_code == 200


@pytest.mark.parametrize("tab", TABS)
def test_a_run_path_that_is_a_file_lists_no_outputs(client, hub, baseline, tab):
    """GK B (112) ask 1: `run` a file, not a folder, is no run; never a 500."""
    from routers import results_displayed as RD

    project = _project(baseline[1])
    run = ce.campus_dir(project) / "run"
    if run.is_dir():
        shutil.rmtree(run)
    run.parent.mkdir(parents=True, exist_ok=True)
    run.write_text("not a folder")
    assert not any(p.parent == run for p in RD._campus_files(project))
    assert _get(client, tab).status_code == 200


@pytest.mark.parametrize("tab", TABS)
def test_an_unreadable_campus_file_is_served_never_500(
    client, hub, baseline, monkeypatch, tab
):
    """A file that cannot be read stamps "unreadable" in both digests, so the
    view is served (the part reading it reports itself), never a 500."""
    from routers import results_displayed as RD

    project = _project(baseline[1])
    _campus_run(baseline[1])
    path = _campus_file(project, "gfm_settings")
    _touch(path)
    _failing_read(monkeypatch, path, PermissionError(str(path)))
    assert (str(path), "unreadable") in RD._campus_digest(project)[2]
    assert _get(client, tab).status_code == 200


def test_with_no_project_open_the_digest_names_none_as_empty(client, hub, baseline):
    """Probe for the mutant `project_uuid or ''` -> `project_uuid`: no open
    project reads as "", never the word "None"."""
    from routers import results_displayed as RD

    ctx, pid, _path = baseline
    project = _project(pid)
    original = ctx.project_uuid
    ctx.project_uuid = None
    try:
        assert RD._campus_digest(project)[0] == ""
    finally:
        ctx.project_uuid = original


@pytest.mark.parametrize("tab", TABS)
def test_reads_of_one_campus_run_are_served(client, hub, baseline, tab):
    _campus_run(baseline[1])
    assert _get(client, tab).status_code == 200


# ── GK B S7: read-to-words ──────────────────────────────────────────────────


def test_an_island_config_read_names_only_the_study(client, hub, baseline):
    turn, ack = _issue(baseline[0], "island")
    turn.note_read(
        "campus_island_config", copy.deepcopy(SHOWN["study"]), {"project_id": PROJECT}
    )
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert (out["say"], out["parts"]) == ("showing study", ["study"])


def test_a_gfm_settings_read_names_only_the_gfm_part(client, hub, baseline):
    turn, ack = _issue(baseline[0], "grid_forming")
    turn.note_read(
        "campus_island_gfm_settings",
        {**SHOWN["gfm"], "job": None},
        {"project_id": PROJECT},
    )
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert (out["say"], out["parts"]) == ("showing gfm", ["gfm"])


def test_a_read_of_other_figures_names_nothing(client, hub, baseline):
    turn, ack = _issue(baseline[0], "grid_forming")
    other = copy.deepcopy(SHOWN["gfm"])
    other["recommendation"]["units"][0]["h"] = 5.0
    turn.note_read(
        "campus_island_gfm_settings", {**other, "job": None}, {"project_id": PROJECT}
    )
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert out["say"] == "opened" and "differs_from_read" in out


def _gfm_ref(result):
    return displayed_adapters.ADAPTERS["grid_forming"].read_ref(result)


def test_the_gfm_ref_drops_only_the_job():
    base = {**SHOWN["gfm"], "job": None}
    ref = _gfm_ref(base)
    assert ref == {"gfm_sha256": _sha(SHOWN["gfm"])}
    assert (
        _gfm_ref({**base, "job": {"stage": "gfm_settings", "status": "running"}}) == ref
    )
    for key in SHOWN["gfm"]:
        moved = copy.deepcopy(base)
        moved[key] = "moved"
        assert _gfm_ref(moved) != ref, key


@pytest.mark.parametrize(
    "result",
    [
        None,
        [],
        {"state": "not_run", "recommendation": None, "job": None},
        {"tables": []},
        "text",
    ],
)
def test_the_gfm_ref_claims_nothing_without_a_recommendation(result):
    assert _gfm_ref(result) is None


def test_the_study_ref_claims_only_an_island_config_with_a_study():
    ref = displayed_adapters.ADAPTERS["island"].read_ref
    assert ref(SHOWN["study"]) == {"study_sha256": _sha(SHOWN["study"])}
    assert ref(NOT_RUN["study"]) is None
    assert ref(SHOWN["report"]) is None
    assert ref({**SHOWN["cuts"], "job": None}) is None


def test_no_read_claims_the_report_cuts_or_control_strategy():
    island = displayed_adapters.ADAPTERS["island"]
    gfm = displayed_adapters.ADAPTERS["grid_forming"]
    assert (island.read_tool, gfm.read_tool) == (
        "campus_island_config",
        "campus_island_gfm_settings",
    )
    for payload in (
        SHOWN["report"],
        {**SHOWN["cuts"], "job": None},
        SHOWN["control_strategy"],
    ):
        assert island.read_ref(payload) is None
        assert gfm.read_ref(payload) is None


def test_the_mounted_tab_still_has_no_adapter():
    assert (
        displayed_adapters.for_target(
            {"panel_id": "results", "results_tab": "investment"}
        )
        is None
    )


# ── Registry and the shared key table ───────────────────────────────────────


def test_the_s6c_views_claim_displayed_data_and_the_registry_holds():
    views = {v.tab: v for v in result_views.RESULT_VIEWS}
    for tab in TABS:
        assert views[tab].verification == "displayed_data"
        assert (
            displayed_adapters.for_target({"panel_id": "results", "results_tab": tab})
            is displayed_adapters.ADAPTERS[tab]
        )
    for tab in ("grid_code", "electrical_design", "investment"):
        assert views[tab].verification == "mounted_view"
    displayed_adapters.check_registry(result_views.RESULT_VIEWS)


@pytest.mark.parametrize("tab", TABS)
def test_the_served_binding_has_exactly_the_tables_keys(client, hub, tab):
    table = json.loads(TABLE.read_text())["tabs"]
    assert sorted(_get(client, tab).json()["binding"]) == sorted(table[tab])
    assert sorted(table[tab]) == sorted(displayed_adapters.ADAPTERS[tab].binding_keys)


@pytest.mark.parametrize("tab", TABS)
def test_each_part_is_read_once_in_order(client, hub, tab):
    hub.calls.clear()
    _get(client, tab)
    assert hub.calls == list(PARTS[tab])


def test_a_turn_with_no_read_says_nothing_about_a_part(client, hub, baseline):
    turn = _turn(baseline[0])
    ack = navigation.issue(
        turn, {"kind": "navigate", "panel_id": "results", "results_tab": "island"}
    )
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert not out.get("parts")


# ── GK B (110): a not-run payload is bound by hash ──────────────────────────


@pytest.mark.parametrize("part", ["gfm", "control_strategy"])
def test_a_not_run_reason_reworded_moves_its_hash(client, hub, part):
    hub.set(gfm="not_run", control_strategy="not_run")
    before = _get(client, "grid_forming").json()["binding"][f"{part}_sha256"]
    hub.payloads[part] = {
        **NOT_RUN[part],
        "reason": "Run the campus study with island requirements first.",
    }
    after = _get(client, "grid_forming").json()["binding"]
    assert after[f"{part}_state"] == "not_run"
    assert after[f"{part}_sha256"] != before


# ── Mutant survivors: the refs' shape tests ─────────────────────────────────


def test_the_study_ref_needs_a_dict_with_its_keys():
    ref = displayed_adapters.ADAPTERS["island"].read_ref
    exact = {"config": {}, "study": {"rows": [1]}}
    assert ref(exact) == {"study_sha256": _sha(exact)}
    assert ref({"study": {"rows": [1]}}) is None
    assert ref(["config", "study"]) is None


def test_the_gfm_ref_needs_its_keys_a_run_and_a_recommendation():
    ref = displayed_adapters.ADAPTERS["grid_forming"].read_ref
    rec = {"units": [{"id": "b1"}]}
    exact = {"state": "ready", "recommendation": rec, "job": None}
    assert ref(exact) == {"gfm_sha256": _sha({"state": "ready", "recommendation": rec})}
    assert ref({"state": "ready", "recommendation": rec}) is None
    assert ref({**exact, "state": "not_run"}) is None
    assert ref({**exact, "recommendation": None}) is None


def test_a_read_with_freshness_words_claims_the_same_payload():
    ref = displayed_adapters.ADAPTERS["grid_forming"].read_ref
    base = {**SHOWN["gfm"], "job": None}
    assert ref({**base, "results_current": True}) == ref(base)
