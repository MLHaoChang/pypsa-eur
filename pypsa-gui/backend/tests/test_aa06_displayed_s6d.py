"""Assistant-assurance 06, A5.2 S6d: Electrical design proves the data it
displayed.

Electrical design reads the campus state (`/campus-electrical/{name}`: the
investment, transformers, compensation, short circuit, critical hours and the
banners) and the equipment schedule (`/equipment-schedule`: the switchgear
rows). The view reads the open hub project's campus files under one guard and
binds each part's hash and state: shown, not run (the payload's own "nothing
yet" answer, kept and bound) or unreadable (its source raised), never
collapsed (GK B S4). It re-reads its campus digest after the part reads and
refuses a run that moved under it (GK B S2). It answers 204 only when the
campus state is not run, whatever the schedule says (GK B (112) E1: the
`gate` tuple). Payloads are literals here, never the adapter's.
"""

# ruff: noqa: F811 (the `baseline` fixture is imported, then taken as an argument)
from __future__ import annotations

import copy
import hashlib
import json
import os
import pathlib

import pytest

from harness import displayed_adapters, navigation
from routers import results_displayed
from routers.results_displayed import canonical
from services import campus_electrical_service as ce
from services import equipment_schedule as es
from services import result_views
from tests.test_aa06_displayed_s3a import _ack_body, _issue, _outcome, _turn
from tests.test_aa06_displayed_s6c import (
    _failing_listing,
    _failing_read,
    _make_planning,
    _project,
)
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

TAB = "electrical_design"
PARTS = displayed_adapters.ELECTRICAL_DESIGN_PARTS
PROJECT = "Tool Baseline"
# Each part and the old route the tab read it from.
ROUTES = {"state": "", "equipment_schedule": "/equipment-schedule"}
TABLE = pathlib.Path(__file__).parents[2] / (
    "frontend/src/utils/displayedBindingKeys.json"
)
# GK B (112) E3: the schedule's "not run" answer, one case table.
SCHEDULE_CASES = (
    pathlib.Path(__file__).parent / "fixtures" / "aa06_equipment_schedule_cases.json"
)


# ── Literal payloads: each part shown, and each part's own not-run answer ───

_STATE = {
    "campus_yaml": "campus:\n  name: hub\n",
    "skipped": [],
    "profiles": [],
    "settings": None,
    "stale": False,
    "grid_code_changed": False,
    "hub_cost": None,
    "hub_cost_reason": None,
    "milp": None,
    "run_in_progress": False,
    "run_job": None,
}
SHOWN = {
    "state": {
        **_STATE,
        "results": {
            "transformers": [{"name": "T1", "s_mva": 40.0}],
            "compensation": [],
            "short_circuit": [{"bus": "B1", "ik_ka": 12.5}],
            "selection": [{"period": 2030, "hour": 4, "reasons": ["peak"]}],
        },
    },
    "equipment_schedule": {
        "rows": [{"asset": "SWG-B1", "kind": "switchgear", "rating": 25.0}],
        "assumptions": [],
        "missing": [],
        "stale": False,
    },
}
NOT_RUN = {
    "state": {**_STATE, "results": None},
    "equipment_schedule": {
        "rows": [],
        "assumptions": [],
        "missing": ["no DC Grid study has run: run it in Campus electrical"],
        "stale": False,
    },
}
# Where each part's source is read (the routes and the view both call it).
SOURCES = {"state": (ce, "get_state"), "equipment_schedule": (es, "for_project")}


class Campus:
    """The stubbed campus sources: each part's payload (or a raise), and the
    campus run's staleness (the state's `stale`, which the digest's freshness
    reads too)."""

    def __init__(self, monkeypatch):
        self.payloads = copy.deepcopy(SHOWN)
        self.stale = False
        self.calls: list[str] = []
        for part, (module, name) in SOURCES.items():
            monkeypatch.setattr(module, name, self._source(part))

    def _source(self, part):
        def read(_project, *_a, **_k):
            self.calls.append(part)
            out = self.payloads[part]
            if isinstance(out, Exception):
                raise out
            out = copy.deepcopy(out)
            if part == "state":
                out["stale"] = self.stale
            return out

        return read

    def set(self, **parts):
        for part, how in parts.items():
            self.payloads[part] = (
                copy.deepcopy({"shown": SHOWN, "not_run": NOT_RUN}[how][part])
                if how in ("shown", "not_run")
                else RuntimeError("the source cannot be read")
            )


@pytest.fixture
def hub(baseline, monkeypatch):
    return Campus(monkeypatch)


def _get(client, **params):
    return client.get(f"/api/results/displayed/{TAB}", params=params or None)


def _old(client, part):
    response = client.get(f"/api/campus-electrical/{PROJECT}{ROUTES[part]}")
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


def _touch(path: pathlib.Path):
    """A real content change with the mtime kept when the file exists, by
    bytes (the network is binary): the digest hashes bytes, not st_mtime_ns."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        st = path.stat()
        path.write_bytes(path.read_bytes() + b" ")
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    else:
        path.write_bytes(b" ")


def _campus_run(project_id) -> pathlib.Path:
    run = ce.campus_dir(_project(project_id)) / "run"
    run.mkdir(parents=True, exist_ok=True)
    return run


# ── Byte-equal parity with the old routes (GK B (112) E5) ───────────────────


def test_the_view_is_every_old_route_byte_equal(client, hub):
    body = _get(client).json()
    data, binding = body["data"], body["binding"]
    assert list(data) == list(PARTS)
    for part in PARTS:
        assert data[part] == _old(client, part), part
        assert canonical(data[part]) == canonical(_old(client, part)), part
        assert data[part] == SHOWN[part]
        assert binding[f"{part}_sha256"] == _sha(SHOWN[part])
        assert binding[f"{part}_state"] == "shown"
    assert binding["data_sha256"] == _sha(data)


# ── GK B (112) E1: the gate is the campus state ─────────────────────────────


def test_the_state_not_run_answers_204_even_with_the_schedule_shown(client, hub):
    hub.set(state="not_run")
    response = _get(client)
    assert response.status_code == 204
    assert "X-Results-State" not in response.headers


def test_both_parts_not_run_answers_204(client, hub):
    hub.set(state="not_run", equipment_schedule="not_run")
    assert _get(client).status_code == 204


def test_the_schedule_not_run_beside_a_state_shown_is_served(client, hub):
    hub.set(equipment_schedule="not_run")
    response = _get(client)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["data"]["equipment_schedule"] == NOT_RUN["equipment_schedule"]
    assert body["binding"]["equipment_schedule_state"] == "not_run"
    assert body["binding"]["state_state"] == "shown"


@pytest.mark.parametrize("schedule", ["shown", "not_run", "unreadable"])
def test_an_unreadable_state_is_served_with_its_states_never_204(client, hub, schedule):
    hub.set(state="unreadable", equipment_schedule=schedule)
    response = _get(client)
    assert response.status_code == 200, response.text
    binding = response.json()["binding"]
    assert binding["state_state"] == "unreadable"
    assert binding["equipment_schedule_state"] == schedule


def test_an_unreadable_schedule_keeps_the_state_shown(client, hub):
    hub.set(equipment_schedule="unreadable")
    body = _get(client).json()
    assert body["data"]["equipment_schedule"] is None
    assert body["binding"]["equipment_schedule_state"] == "unreadable"
    assert body["binding"]["equipment_schedule_sha256"] == _sha(None)
    assert body["binding"]["state_state"] == "shown"


def test_an_unreadable_schedule_beside_a_state_not_run_is_204(client, hub):
    """Nothing under the gate renders, the schedule included (E1)."""
    hub.set(state="not_run", equipment_schedule="unreadable")
    assert _get(client).status_code == 204


@pytest.mark.parametrize(
    "gate,states,answers_204",
    [
        (True, {"a": "not_run", "b": "not_run"}, True),
        (True, {"a": "not_run", "b": "shown"}, False),
        (False, {"a": "not_run", "b": "not_run"}, False),
        (("a",), {"a": "not_run", "b": "shown"}, True),
        (("a",), {"a": "shown", "b": "not_run"}, False),
        (("a",), {"a": "unreadable", "b": "not_run"}, False),
        (("a", "b"), {"a": "not_run", "b": "shown"}, False),
        (("a", "b"), {"a": "not_run", "b": "unreadable"}, False),
        (("a", "b"), {"a": "not_run", "b": "not_run"}, True),
        ((), {"a": "not_run", "b": "not_run"}, False),
    ],
)
def test_the_gate_answers_204_only_when_its_parts_are_all_not_run(
    baseline, monkeypatch, gate, states, answers_204
):
    """`_parts_bound`'s gate on its own: True is every part (S6a/S6b), False
    none (S6c Grid-forming), a tuple the parts it names (S6d)."""
    monkeypatch.setattr(results_displayed, "_same_run", lambda *a: None)
    monkeypatch.setattr(
        results_displayed,
        "_read_part",
        lambda read: ({"part": read()}, states[read()]),
    )
    out = results_displayed._parts_bound(
        "t", {k: (lambda k=k: k) for k in states}, digest=lambda: 0, gate=gate
    )
    assert (out["status"] == "unavailable") is answers_204


# ── GK B (112) E3: the schedule's "not run", one case table ─────────────────


def _schedule_cases():
    return json.loads(SCHEDULE_CASES.read_text())["cases"]


@pytest.mark.parametrize("case", _schedule_cases(), ids=lambda c: c["name"])
def test_the_schedule_predicate_follows_the_shared_case_table(client, hub, case):
    hub.payloads["equipment_schedule"] = case["schedule"]
    binding = _get(client).json()["binding"]
    assert binding["equipment_schedule_state"] == (
        "shown" if case["shown"] else "not_run"
    )


def test_the_case_table_holds_the_named_cases():
    names = {c["name"] for c in _schedule_cases()}
    assert {
        "no_study_run",
        "a_run_with_no_switchgear",
        "a_run_with_switchgear",
        "no_study_run_reworded",
        "no_study_run_words_but_out_of_date",
        "no_study_run_words_with_rows",
    } <= names


def test_the_not_run_case_is_the_services_own_answer(baseline):
    """The case table's no-run payload is exactly what the real service
    answers for a hub with no DC Grid study run."""
    case = next(c for c in _schedule_cases() if c["name"] == "no_study_run")
    assert es.for_project(_project(baseline[1])) == case["schedule"]
    assert case["schedule"] == results_displayed._SCHEDULE_NOT_RUN


# ── GK B S6: a project that is not a hub ────────────────────────────────────


def test_a_project_that_is_not_a_hub_answers_as_the_campus_route(client, baseline):
    _make_planning(baseline[1])
    old = client.get(f"/api/campus-electrical/{PROJECT}")
    response = _get(client)
    assert old.status_code == 409
    assert (response.status_code, response.json()) == (old.status_code, old.json())
    assert response.json()["detail"]["error_kind"] == "campus_wrong_project_kind"


def test_a_fresh_hub_with_nothing_run_answers_204_from_the_real_sources(
    client, baseline
):
    assert _get(client).status_code == 204


# ── The ACK: rendered binding, changed parts, changed project ───────────────


def test_ack_of_the_rendered_default_binding_is_displayed_data(client, hub, baseline):
    _, ack = _issue(baseline[0], TAB)
    assert ack["version"] == 2
    assert ack["source_binding"] == _get(client).json()["binding"]
    _ack_ok(client, ack)


@pytest.mark.parametrize("part", PARTS)
def test_a_part_changed_after_display_refuses_the_ack(client, hub, baseline, part):
    _, ack = _issue(baseline[0], TAB)
    hub.set(**{part: "unreadable"})
    _refused_409(client, _ack_body(ack), ack["action_id"])


def test_the_freshness_changed_after_display_refuses_the_ack(client, hub, baseline):
    _, ack = _issue(baseline[0], TAB)
    hub.stale = True
    _refused_409(client, _ack_body(ack), ack["action_id"])


@pytest.mark.parametrize(
    "field,value",
    [("run_in_progress", True), ("run_job", {"id": "j1", "status": "running"})],
)
def test_a_run_started_after_display_refuses_the_ack(
    client, hub, baseline, field, value
):
    """GK B (112) E4: `run_in_progress` and `run_job` are held in memory in
    this server session, not in a file, so the digest does not bind them; a
    run started between display and ack moves the state's hash, and the ack
    is refused, never displayed_data."""
    _, ack = _issue(baseline[0], TAB)
    hub.payloads["state"][field] = value
    _refused_409(client, _ack_body(ack), ack["action_id"])


def test_ack_from_another_open_project_is_refused(client, hub, baseline):
    ctx = baseline[0]
    _, ack = _issue(ctx, TAB)
    original = ctx.project_uuid
    ctx.project_uuid = "00000000-0000-4000-8000-000000000001"
    try:
        assert client.post("/api/chat/ui-ack", json=_ack_body(ack)).status_code == 409
    finally:
        ctx.project_uuid = original
    assert _outcome(client, ack["action_id"]) == "submitted"


@pytest.mark.parametrize(
    "field,value",
    [
        *[(f"{p}_sha256", "0" * 64) for p in PARTS],
        *[(f"{p}_state", "unreadable") for p in PARTS],
        ("data_sha256", "0" * 64),
    ],
)
def test_ack_of_another_bound_value_is_refused_409(client, hub, baseline, field, value):
    _, ack = _issue(baseline[0], TAB)
    body = copy.deepcopy(_ack_body(ack))
    body["source_binding"][field] = value
    assert displayed_adapters.valid_binding(
        displayed_adapters.ADAPTERS[TAB], body["source_binding"]
    )
    _refused_409(client, body, ack["action_id"])


@pytest.mark.parametrize("change", ["drop_key", "extra_key", "bool_state"])
def test_a_malformed_binding_is_refused(client, hub, baseline, change):
    _, ack = _issue(baseline[0], TAB)
    binding = copy.deepcopy(ack["source_binding"])
    if change == "drop_key":
        binding.pop("state_state")
    elif change == "extra_key":
        binding["freshness"] = "current"
    else:
        binding["state_state"] = True
    assert not displayed_adapters.valid_binding(
        displayed_adapters.ADAPTERS[TAB], binding
    )


def test_a_source_is_refused(client, hub):
    response = _get(client, source="study")
    assert response.status_code == 422
    assert response.json()["detail"]["error_kind"] == "source_not_offered"


# ── GK B S2 / (112) E2: a campus run moved under the read is refused ────────


def test_the_own_marker_is_bound_when_its_source_cannot_be_resolved(
    hub, baseline, monkeypatch
):
    """`_marker_source` names nothing then, so the project's own marker is bound
    by its own entry, and a rewrite of it moves the digest."""
    from services import project_registry, template_marker

    def resolve(_folder):
        raise RuntimeError("no base row")

    monkeypatch.setattr(template_marker, "source_path", resolve)
    project = _project(baseline[1])
    own = project_registry.project_dir(project) / template_marker.MARKER_FILE
    own.write_text("a")
    before = results_displayed._campus_digest(project)
    own.write_text("b")
    assert results_displayed._campus_digest(project) != before


def _during_last_read(monkeypatch, change):
    module, name = SOURCES[PARTS[-1]]
    original = getattr(module, name)

    def read(*args, **kwargs):
        out = original(*args, **kwargs)
        change()
        return out

    monkeypatch.setattr(module, name, read)


def _campus_file(project, name) -> pathlib.Path:
    """Each file the parts read (`_campus_files`, GK B (112) E2), by the name
    the case uses."""
    from services import project_registry, study_solve, template_marker

    d = ce.campus_dir(project)
    run = d / "run"
    folder = project_registry.project_dir(project)
    return {
        "campus_input": d / ce.CAMPUS_FILE,
        "draft_notes": d / "draft_notes.json",
        "settings": d / "settings.json",
        "grid_code_setting": d / "grid_code.json",
        "library": d / ce.LIBRARY_FILE,
        "compliance": run / ce.cs.COMPLIANCE_CSV,
        "manifest": run / ce.cs.CAMPUS_MANIFEST,
        "sizing_trafo": run / ce.cs.SIZING_TRAFO_CSV,
        "kept_library": run / es.RATINGS_LIBRARY_FILE,
        "grid_code_profile": ce.grid_codes_dir(project) / "custom.yaml",
        "network": folder / ce.NETWORK_FILE,
        "study_solve": folder / study_solve.FILE,
        "study_solve_stamp": folder / study_solve.STAMP_FILE,
        "marker": folder / template_marker.MARKER_FILE,
        "case": folder / template_marker.CASE_FILE,
        "metadata": folder / "metadata.json",
        "readiness_limits": folder / "grid_readiness_limits.json",
        "milp_summary": d / "run_milp" / "campus_milp_summary.json",
        "background_meta": d / "background" / "meta.json",
        "contingency_meta": d / "contingency_list" / "meta.json",
    }[name]


_CAMPUS_FILES = [
    "campus_input",
    "draft_notes",
    "settings",
    "grid_code_setting",
    "library",
    "compliance",
    "manifest",
    "sizing_trafo",
    "kept_library",
    "grid_code_profile",
    "network",
    "study_solve",
    "study_solve_stamp",
    "marker",
    "case",
    "metadata",
    "readiness_limits",
    "milp_summary",
    "background_meta",
    "contingency_meta",
]


@pytest.mark.parametrize("component", ["project_id", "freshness", *_CAMPUS_FILES])
def test_a_campus_run_moved_during_the_read_is_refused_409(
    client, hub, baseline, monkeypatch, component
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
    _during_last_read(monkeypatch, change)
    try:
        response = _get(client)
    finally:
        ctx.project_uuid = original
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_kind"] == f"{TAB}_run_changed"


@pytest.mark.parametrize("name", _CAMPUS_FILES)
def test_a_file_rewritten_with_its_mtime_kept_moves_the_digest(hub, baseline, name):
    """By content (GK B (111) ask 2): same mtime, other bytes, other digest."""
    project = _project(baseline[1])
    path = _campus_file(project, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("a")
    st = path.stat()
    before = results_displayed._campus_digest(project)
    path.write_text("b")
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert results_displayed._campus_digest(project) != before


@pytest.mark.parametrize("name", _CAMPUS_FILES)
def test_a_campus_file_removed_during_the_read_is_refused_409(
    client, hub, baseline, monkeypatch, name
):
    _campus_run(baseline[1])
    path = _campus_file(_project(baseline[1]), name)
    _touch(path)
    _during_last_read(monkeypatch, path.unlink)
    response = _get(client)
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_kind"] == f"{TAB}_run_changed"


def test_the_shipped_library_is_hashed_when_the_project_has_none(hub, baseline):
    """E2: the library a run now would use lives outside the project when the
    project keeps no copy; it is bound too."""
    project = _project(baseline[1])
    own = _campus_file(project, "library")
    if own.exists():
        own.unlink()
    shipped = pathlib.Path(ce.cs.ASSET_LIBRARY_PATH)
    assert shipped in results_displayed._campus_files(project)


def test_the_shipped_grid_codes_are_bound(hub, baseline):
    """E2: the shipped grid-code profiles the state's profiles read live
    outside the project; they are bound too (a test never rewrites them)."""
    from gridspine.templates import grid_codes

    assert grid_codes._DEFAULT in results_displayed._campus_files(_project(baseline[1]))


def test_the_base_marker_a_case_reads_is_bound(hub, baseline, monkeypatch, tmp_path):
    """E2: a sensitivity case reads its base's template marker (the layout
    pin); that file is bound, and a rewrite of it moves the digest."""
    from services import template_marker

    base = tmp_path / "base_eh_template.json"
    base.write_text("a")
    monkeypatch.setattr(template_marker, "source_path", lambda _folder: base)
    project = _project(baseline[1])
    assert base in results_displayed._campus_files(project)
    before = results_displayed._campus_digest(project)
    base.write_text("b")
    assert results_displayed._campus_digest(project) != before


@pytest.mark.parametrize("source", [None, RuntimeError("no base row")])
def test_no_marker_source_or_one_that_cannot_be_resolved_names_nothing(
    hub, baseline, monkeypatch, source
):
    from services import template_marker

    def resolve(_folder):
        if isinstance(source, Exception):
            raise source
        return source

    monkeypatch.setattr(template_marker, "source_path", resolve)
    folder = pathlib.Path("/nowhere")
    assert results_displayed._marker_source(folder) == []


@pytest.mark.parametrize("folder", ["campus", "run", "grid_codes"])
def test_a_folder_that_cannot_be_listed_is_unreadable_never_500(
    client, hub, baseline, monkeypatch, folder
):
    project = _project(baseline[1])
    path = {
        "campus": ce.campus_dir(project),
        "run": _campus_run(baseline[1]),
        "grid_codes": ce.grid_codes_dir(project),
    }[folder]
    path.mkdir(parents=True, exist_ok=True)
    _failing_listing(monkeypatch, path, PermissionError(str(path)))
    assert (str(path), "unreadable") in results_displayed._campus_digest(project)[2]
    assert _get(client).status_code == 200


def test_an_unreadable_campus_file_is_served_never_500(
    client, hub, baseline, monkeypatch
):
    project = _project(baseline[1])
    path = _campus_file(project, "settings")
    _touch(path)
    _failing_read(monkeypatch, path, PermissionError(str(path)))
    assert (str(path), "unreadable") in results_displayed._campus_digest(project)[2]
    assert _get(client).status_code == 200


# ── GK B S7 / (112) E7: read-to-words ───────────────────────────────────────


def _study_read(state):
    """What the real campus_get_study tool returns for `state`."""
    from harness.campus_cards import sha256_text

    return {**state, "campus_sha256": sha256_text(state.get("campus_yaml"))}


def test_a_campus_get_study_read_names_only_the_state(client, hub, baseline):
    turn, ack = _issue(baseline[0], TAB)
    turn.note_read(
        "campus_get_study", _study_read(SHOWN["state"]), {"project_id": PROJECT}
    )
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert (out["say"], out["parts"]) == ("showing state", ["state"])


def test_the_real_tool_read_resolves_to_the_state_part(client, hub, baseline):
    """E7: the ref resolves through the real campus_get_study dispatcher."""
    from services.chat_dispatchers.campus_electrical import campus_get_study

    read = campus_get_study(baseline[1])
    ref = displayed_adapters.ADAPTERS[TAB].read_ref(read)
    assert ref == {"state_sha256": _get(client).json()["binding"]["state_sha256"]}


def test_a_read_of_other_figures_names_nothing(client, hub, baseline):
    turn, ack = _issue(baseline[0], TAB)
    other = copy.deepcopy(SHOWN["state"])
    other["results"]["transformers"][0]["s_mva"] = 63.0
    turn.note_read("campus_get_study", _study_read(other), {"project_id": PROJECT})
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert out["say"] == "opened" and "differs_from_read" in out


def test_the_state_ref_needs_its_keys_and_results():
    ref = displayed_adapters.ADAPTERS[TAB].read_ref
    read = _study_read(SHOWN["state"])
    assert ref(read) == {"state_sha256": _sha(SHOWN["state"])}
    assert ref(_study_read(NOT_RUN["state"])) is None
    assert ref(SHOWN["state"]) is None  # no campus_sha256: not this tool's read
    for key in ("campus_yaml", "results", "stale"):
        assert ref({k: v for k, v in read.items() if k != key}) is None
    assert ref([*read]) is None
    assert ref(SHOWN["equipment_schedule"]) is None


def test_no_read_claims_the_equipment_schedule():
    adapter = displayed_adapters.ADAPTERS[TAB]
    assert adapter.read_tool == "campus_get_study"
    assert adapter.ref_keys == ("state_sha256", "equipment_schedule_sha256")
    assert adapter.read_ref(SHOWN["equipment_schedule"]) is None


def test_a_read_with_freshness_words_claims_the_same_payload():
    ref = displayed_adapters.ADAPTERS[TAB].read_ref
    base = _study_read(SHOWN["state"])
    assert ref({**base, "results_current": True}) == ref(base)


def test_a_turn_with_no_read_says_nothing_about_a_part(client, hub, baseline):
    turn = _turn(baseline[0])
    ack = navigation.issue(
        turn, {"kind": "navigate", "panel_id": "results", "results_tab": TAB}
    )
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert not out.get("parts")


# ── Registry and the shared key table ───────────────────────────────────────


def test_the_s6d_view_claims_displayed_data_and_the_registry_holds():
    views = {v.tab: v for v in result_views.RESULT_VIEWS}
    assert views[TAB].verification == "displayed_data"
    assert (
        displayed_adapters.for_target({"panel_id": "results", "results_tab": TAB})
        is displayed_adapters.ADAPTERS[TAB]
    )
    assert views["grid_code"].verification == "mounted_view"
    displayed_adapters.check_registry(result_views.RESULT_VIEWS)


def test_the_served_binding_has_exactly_the_tables_keys(client, hub):
    table = json.loads(TABLE.read_text())["tabs"]
    assert sorted(_get(client).json()["binding"]) == sorted(table[TAB])
    assert sorted(table[TAB]) == sorted(displayed_adapters.ADAPTERS[TAB].binding_keys)


def test_each_part_is_read_once_in_order(client, hub):
    """The state is read by the digest's freshness before and after the
    parts, and once as its part, then the schedule."""
    hub.calls.clear()
    _get(client)
    assert hub.calls == ["state", "state", "equipment_schedule", "state"]


# ── GK B (110): a not-run payload is bound by hash ──────────────────────────


def test_a_schedule_not_run_reworded_moves_its_hash(client, hub):
    hub.set(equipment_schedule="not_run")
    before = _get(client).json()["binding"]["equipment_schedule_sha256"]
    hub.payloads["equipment_schedule"]["assumptions"] = ["reworded"]
    after = _get(client).json()["binding"]
    assert after["equipment_schedule_sha256"] != before


# ── Mutant survivors (E8) ───────────────────────────────────────────────────


def _manifest_names(project, named):
    manifest = ce.campus_dir(project) / "run" / ce.cs.CAMPUS_MANIFEST
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({"network_path": named}))


def test_the_network_the_manifest_names_is_bound(client, hub, baseline, tmp_path):
    """The freshness hashes the network the run's manifest names; a rewrite of
    it with its mtime kept moves the digest."""
    project = _project(baseline[1])
    named = tmp_path / "run_network.nc"
    named.write_bytes(b"a")
    _manifest_names(project, str(named))
    assert named in results_displayed._campus_files(project)
    st = named.stat()
    before = results_displayed._campus_digest(project)
    named.write_bytes(b"b")
    os.utime(named, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert results_displayed._campus_digest(project) != before


@pytest.mark.parametrize("named", ["", 123, None, ["a.nc"]])
def test_a_manifest_naming_no_network_path_names_nothing(hub, baseline, named):
    """Only a non-empty string is a path: "" (which would read the working
    folder) and a non-string name nothing, never a 500."""
    project = _project(baseline[1])
    _manifest_names(project, named)
    manifest = ce.campus_dir(project) / "run" / ce.cs.CAMPUS_MANIFEST
    assert results_displayed._manifest_network(manifest) == []


@pytest.mark.parametrize("text", ["not json", "[1, 2]"])
def test_a_manifest_that_does_not_parse_names_nothing(hub, baseline, text):
    project = _project(baseline[1])
    manifest = ce.campus_dir(project) / "run" / ce.cs.CAMPUS_MANIFEST
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(text)
    assert results_displayed._manifest_network(manifest) == []


def test_the_state_ref_claims_a_read_with_exactly_its_keys():
    """Probe for `<=` -> `<`: a read holding exactly the four keys is claimed."""
    ref = displayed_adapters.ADAPTERS[TAB].read_ref
    exact = {
        "campus_yaml": "c",
        "results": {"x": 1},
        "stale": False,
        "campus_sha256": "s",
    }
    assert ref(exact) == {
        "state_sha256": _sha({"campus_yaml": "c", "results": {"x": 1}, "stale": False})
    }
