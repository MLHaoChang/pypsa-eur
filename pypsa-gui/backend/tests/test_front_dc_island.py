"""DC coherence C#02: the front reads the DC templates' island requirements.

The front solved every point in a private context with no project directory,
so the island rows found no ``island_config.json`` and every point was refused
(``island_refused``) although create writes the sidecar and the Grid study
panel shows it. The front now solves against a private copy of the project's
sidecars taken at start (GK A F2-1..F2-5).
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import time

import pytest

from tests.test_template_marker import eh_base, eh_case, sweep  # noqa: F401
from tests.test_workflow_tools import baseline, case  # noqa: F401

URL = "/api/results/front"
_BODY = {
    "levels": [100.0, 10.0],
    "co2_caps_t": [None],
    "lever": "ens_cap",
    "mc_draws": 10,
}


def _create(client, template_id: str, name: str = "front_dc") -> None:
    r = client.post(f"/api/projects/from_template/{template_id}", params={"name": name})
    assert r.status_code == 200, r.text


def _project_dir(session_ctx, client) -> pathlib.Path:
    return pathlib.Path(session_ctx(client).storage_dir)


def _run(client, body=_BODY, timeout: float = 400.0) -> dict:
    r = client.post(URL, json=body)
    assert r.status_code == 200, r.text
    deadline = time.time() + timeout
    while time.time() < deadline:
        rec = client.get(URL).json()
        if rec["status"] != "running":
            assert rec["status"] == "done", rec
            return rec
        time.sleep(0.2)
    raise AssertionError("the front never finished")


def _tree_digests(root: pathlib.Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


@pytest.mark.parametrize("template_id", ["eh_datacenter", "eh_datacenter_staged"])
def test_a_fresh_dc_project_solves_the_front_with_its_island_rows(
    client, tmp_projects_dir, session_ctx, template_id
):
    _create(client, template_id)
    d = _project_dir(session_ctx, client)
    assert (d / "island_config.json").is_file()
    before = _tree_digests(d)

    rec = _run(client)

    points = rec["result"]["points"]
    assert [p["status"] for p in points] == ["ok", "ok"], points
    assert not any("island_refused" in str(p.get("condition")) for p in points)
    # F2-3: the basis is the island sidecar the points read.
    digests = rec["result"]["sidecar_digests"]
    assert digests["island_config.json"] == before["island_config.json"]
    assert rec["edited_since_study"] is False
    assert "project_dir" not in rec
    # F2-2: no project file changed; the only new files are the study's own
    # run-evidence record, which every study run publishes.
    after = _tree_digests(d)
    assert {k: after.get(k) for k in before} == before
    assert all(k.startswith("run_evidence/") for k in set(after) - set(before)), after


def _sidecar(name: str) -> str:
    from services import template_marker
    from services.adequacy import grid_limits, island_config

    return {
        "island": island_config.SIDECAR_NAME,
        "marker": template_marker.MARKER_FILE,
        "grid_limits": grid_limits.SIDECAR_NAME,
    }[name]


@pytest.mark.parametrize("which", ["island", "marker", "grid_limits"])
def test_a_sidecar_save_after_the_front_makes_it_stale(
    client, tmp_projects_dir, session_ctx, which
):
    """F2-3: a sidecar save moves no edit counter, so its digest does. The
    grid limits are written by the readiness panel; a template ships none, so
    writing the file is the change there."""
    _create(client, "eh_datacenter")
    rec = _run(client)
    assert rec["edited_since_study"] is False
    path = _project_dir(session_ctx, client) / _sidecar(which)
    if path.is_file():
        # same content, other bytes: still a change
        path.write_text(json.dumps(json.loads(path.read_text()), indent=1))
    else:
        path.write_text("{}")

    assert client.get(URL).json()["edited_since_study"] is True
    from services import dirty_state

    rev = dirty_state.revision(session_ctx(client))
    r = client.post(f"{URL}/apply", json={"index": 0, "expected_revision": rev})
    assert r.status_code == 409, r.text
    assert "changed since the front study" in r.json()["detail"]


def test_a_sensitivity_case_reads_and_tracks_its_base_marker(
    eh_base,  # noqa: F811 (fixture)
    eh_case,  # noqa: F811 (fixture)
    monkeypatch,
):
    """A swept case has no marker of its own: the front's copy holds the base's
    (read through ``template_marker``), its basis records the base marker's
    sha256, and an edit of the base marker makes the case's front stale."""
    import hashlib

    from services import study_state, template_marker
    from services.adequacy import front_runner

    marker = template_marker.MARKER_FILE
    base_marker = eh_base.dir / marker
    assert not (eh_case / marker).exists()
    snap, digests = front_runner._snapshot_sidecars(str(eh_case))
    try:
        assert digests[marker] == hashlib.sha256(base_marker.read_bytes()).hexdigest()
        assert (pathlib.Path(snap) / marker).read_bytes() == base_marker.read_bytes()
    finally:
        import shutil

        shutil.rmtree(snap, ignore_errors=True)

    monkeypatch.setattr(study_state, "edited_since", lambda record: False)
    record = {"project_dir": str(eh_case), "result": {"sidecar_digests": digests}}
    assert front_runner.front_edited_since(record) is False
    base_marker.write_text(json.dumps(json.loads(base_marker.read_text()), indent=1))
    assert front_runner.front_edited_since(record) is True


def test_a_front_point_solves_the_same_model_as_the_main_solve(
    client, tmp_projects_dir, session_ctx, monkeypatch
):
    """F2-4: at a level that does not bind, a front point's objective equals the
    main solve's, so the island rows, reserves and curtailment the main solve
    reads are on the front too."""
    from services.adequacy import sweep as sweep_mod

    objectives: list[float] = []
    real = sweep_mod._solve_once

    def spy(cfg, n, lock, log_queue, sink):
        real(cfg, n, lock, log_queue, sink)
        objectives.append(float(n.objective))

    monkeypatch.setattr(sweep_mod, "_solve_once", spy)
    _create(client, "eh_datacenter")
    rec = _run(client, {**_BODY, "levels": [10_000.0]})
    p = rec["result"]["points"][0]
    assert p["status"] == "ok" and p["point"]["reliability_binding"] is False, p

    from tests.test_run_separability import _wait_idle

    assert client.post("/api/simulation/run").status_code == 200
    assert _wait_idle(client)["status"] == "completed"
    main = float(session_ctx(client).network.objective)
    assert objectives[0] == pytest.approx(main, rel=1e-6)


def _refusal_text(client) -> str:
    rec = _run(client, {**_BODY, "levels": [100.0]})
    points = rec["result"]["points"]
    assert all(p["status"].startswith("island_refused") for p in points), points
    text = rec["result"]["degenerate"]["text"]
    assert "island_refused" not in text
    return text


def test_a_missing_island_sidecar_reads_as_a_plain_line(
    client, tmp_projects_dir, session_ctx, monkeypatch
):
    from services.adequacy import front_runner

    snaps: list[str] = []
    real = front_runner._snapshot_sidecars

    def spy(project_dir):
        snap, digests = real(project_dir)
        snaps.append(snap)
        return snap, digests

    monkeypatch.setattr(front_runner, "_snapshot_sidecars", spy)
    _create(client, "eh_datacenter")
    (_project_dir(session_ctx, client) / "island_config.json").unlink()
    assert _refusal_text(client) == (
        "Island requirements: not saved yet. Save them in the Island block of Grid study. "
        "No point solved, so there is no front to read."
    )
    # The private copy is gone once the front finishes.
    assert snaps and snaps[0] and not pathlib.Path(snaps[0]).exists()


def test_an_invalid_island_sidecar_reads_as_a_plain_line(
    client, tmp_projects_dir, session_ctx
):
    _create(client, "eh_datacenter")
    (_project_dir(session_ctx, client) / "island_config.json").write_text(
        '{"units": 3}'
    )
    assert _refusal_text(client) == (
        "Island requirements: saved but not valid. Fix them in the Island block of "
        "Grid study. No point solved, so there is no front to read."
    )


_TAIL = " No point solved, so there is no front to read."


def _strategy(**kw) -> str:
    from services.solver.island import strategy_refusal

    return strategy_refusal(**{"solve_strategy": "full", "sclopf": False, **kw})


@pytest.mark.parametrize(
    ("why", "line"),
    [
        (
            "island constraints are on, but the project has no island_config.json "
            "to read the ride-through requirements from",
            "Island requirements: not saved yet. Save them in the Island block of Grid study.",
        ),
        (
            "island_config.json is not a valid island config: island_config: missing ['requirements']",
            "Island requirements: saved but not valid. Fix them in the Island block of Grid study.",
        ),
        (
            _strategy(sclopf=True),
            "Island requirements: cannot be used with Solver settings: Solve strategy.",
        ),
        (
            _strategy(solve_strategy="rolling"),
            "Island requirements: cannot be used with Solver settings: Solve strategy.",
        ),
        (
            _strategy(solve_strategy="myopic"),
            "Island requirements: cannot be used with Solver settings: Solve strategy.",
        ),
        (
            "island constraints need at least two snapshots per period",
            "Island requirements: need at least two evenly spaced time steps in each period. "
            "Change the Snapshot window in Model Horizon.",
        ),
        (
            "island constraints need evenly spaced snapshots; found steps of [1.0, 3.0] h",
            "Island requirements: need at least two evenly spaced time steps in each period. "
            "Change the Snapshot window in Model Horizon.",
        ),
        (
            "campus_input.yaml is not valid YAML, so its f_hz cannot be read: bad snapshots",
            "Island requirements: the campus electrical inputs could not be read.",
        ),
        (
            "island_cuts.json is not valid: snapshots missing",
            "Island requirements: the applied island cuts are not valid. "
            "Apply or take back cuts in Grid study.",
        ),
        (
            "something new",
            "Island requirements: cannot be used for this solve. "
            "Check them in the Island block of Grid study.",
        ),
    ],
)
def test_each_island_refusal_has_its_plain_line(why, line):
    from services.adequacy.front import degenerate_findings, refusal_line

    status = f"island_refused: {why}"
    assert refusal_line(status) == line
    out = degenerate_findings(
        [{"status": status}],
        "ens_cap",
        voll=1.0,
        outage_model=False,
        reference_co2=None,
    )
    assert out["text"] == line + _TAIL
    assert "island_refused" not in out["text"] and ".json" not in out["text"]


def test_a_record_without_a_sidecar_basis_is_unknown_not_current(monkeypatch):
    """A front that failed, or ran before the basis was recorded, cannot be
    called current: the apply refuses it."""
    from services import study_state
    from services.adequacy import front_runner

    monkeypatch.setattr(study_state, "edited_since", lambda record: False)
    assert (
        front_runner.front_edited_since({"project_dir": "/x", "result": None}) is None
    )
    assert front_runner.front_edited_since({"project_dir": "/x", "result": {}}) is None
    assert (
        front_runner.front_edited_since({"project_dir": None, "result": None}) is False
    )


def test_refusal_line_maps_only_island_refusals():
    from services.adequacy.front import degenerate_findings, refusal_line

    assert refusal_line("infeasible") is None
    assert refusal_line("error") is None
    # Mixed: the island line first, the consequence once, at the end.
    out = degenerate_findings(
        [{"status": "infeasible"}, {"status": "island_refused: x"}],
        "ens_cap",
        voll=1.0,
        outage_model=False,
        reference_co2=None,
    )
    assert out["text"] == (
        "Island requirements: cannot be used for this solve. Check them in the Island "
        "block of Grid study. No point solved (infeasible), so there is no front to read."
    )
    assert out["text"].count("No point solved") == 1


def _run_guided_front(client, timeout: float = 580.0) -> dict:
    """The Guided study with its opt-in front stage (DC COH 11), the request
    the Guided front tile sends: the pack's stages up to the solve, then the
    front."""
    body = {
        "archetype": "weak_flexible",
        "stages": ["apply_pack", "ens_solve", "front"],
        "mc_draws": 10,
    }
    r = client.post("/api/results/eh_study", json=body)
    assert r.status_code == 200, r.text
    deadline = time.time() + timeout
    while time.time() < deadline:
        rec = client.get("/api/results/eh_study").json()
        if rec.get("status") != "running":
            return rec
        time.sleep(0.2)
    raise AssertionError("the Guided study never finished")


def test_the_guided_front_stage_solves_an_island_project_against_its_sidecars(
    client, tmp_projects_dir, session_ctx
):
    # DC COH 11 (GK A on #2554): the Guided study's front stage reads the
    # project's sidecars through the study's snapshot, as the Expert front does,
    # so an island project gets solved points, not the "not saved yet" refusal.
    _create(client, "eh_datacenter")
    assert (_project_dir(session_ctx, client) / "island_config.json").is_file()

    study = _run_guided_front(client)
    assert study.get("status") == "done", {k: study.get(k) for k in ("status", "error")}

    r = client.get("/api/results/eh_front")
    assert r.status_code == 200, r.status_code
    points = r.json()["result"]["points"]
    assert any(p["status"] == "ok" for p in points), points
    assert not any("island_refused" in str(p.get("status")) for p in points), points
    assert not any("island_refused" in str(p.get("condition")) for p in points), points


@pytest.mark.parametrize(
    "why, lead, label, target",
    [
        (
            "island constraints are on, but the project has no island_config.json to read",
            "Island requirements: not saved yet.",
            "Save them in the Island block of Grid study (Expert)",
            "island",
        ),
        (
            "x is not a valid island config: units",
            "Island requirements: saved but not valid.",
            "Fix them in the Island block of Grid study (Expert)",
            "island",
        ),
        (
            "island_cuts.json is not valid: snapshots missing",
            "Island requirements: the applied island cuts are not valid.",
            "Apply or take back cuts in Grid study (Expert)",
            "island_cuts",
        ),
        (
            "something new",
            "Island requirements: cannot be used for this solve.",
            "Check them in the Island block of Grid study (Expert)",
            "island",
        ),
    ],
)
def test_guided_reads_each_island_refusal_with_its_expert_link(
    why, lead, label, target
):
    # DC COH 11, UX (49): Guided's Island requirements card cannot create,
    # fix or cut, so Guided's line leads in plain words and the fix is a
    # cross-mode link that names Expert. `text` stays Expert's, byte for byte.
    from services.adequacy import front
    from services.adequacy.front import degenerate_findings, refusal_line

    status = f"island_refused: {why}"
    out = degenerate_findings(
        [{"status": status}],
        "ens_cap",
        voll=1.0,
        outage_model=False,
        reference_co2=None,
    )
    assert out["text"] == refusal_line(status) + _TAIL
    assert out["text_guided"] == lead + _TAIL
    assert out["guided_links"] == [{"label": label, "target": target}]
    assert target in front.GUIDED_LINK_TARGETS


def _findings(statuses):
    from services.adequacy.front import degenerate_findings

    return degenerate_findings(
        [{"status": st} for st in statuses],
        "ens_cap",
        voll=1.0,
        outage_model=False,
        reference_co2=None,
    )


def test_a_front_with_no_guided_row_stores_only_the_engine_text():
    # GK A (53) ruling 3 (on #2720): Guided's fields only where a line has a
    # Guided row. An infeasible-only front, and the lines that read the same
    # in both modes (Solve strategy, campus inputs, Snapshot window).
    assert _findings(["infeasible"]) == {
        "axes": {},
        "all": False,
        "text": "No point solved (infeasible), so there is no front to read.",
    }
    assert _findings(
        [
            f"island_refused: {_strategy(solve_strategy='rolling')}",
            "island_refused: campus_input.yaml is not valid YAML, so its f_hz "
            "cannot be read: bad snapshots",
            "island_refused: island constraints need evenly spaced snapshots; "
            "found steps of [1.0, 3.0] h",
        ]
    ) == {
        "axes": {},
        "all": False,
        "text": (
            "Island requirements: cannot be used with Solver settings: Solve strategy. "
            "Island requirements: need at least two evenly spaced time steps in each "
            "period. Change the Snapshot window in Model Horizon. "
            "Island requirements: the campus electrical inputs could not be read."
            + _TAIL
        ),
    }


def test_the_guided_table_is_exactly_the_four_expert_fix_lines():
    # GK rule: a lookup map in user-facing text has a whole-dict test.
    from services.adequacy import front

    assert front._ISLAND_GUIDED == {
        "Island requirements: not saved yet. Save them in the Island block of Grid study.": (
            "Island requirements: not saved yet.",
            "Save them in the Island block of Grid study (Expert)",
            "island",
        ),
        "Island requirements: saved but not valid. Fix them in the Island block of Grid study.": (
            "Island requirements: saved but not valid.",
            "Fix them in the Island block of Grid study (Expert)",
            "island",
        ),
        "Island requirements: the applied island cuts are not valid. "
        "Apply or take back cuts in Grid study.": (
            "Island requirements: the applied island cuts are not valid.",
            "Apply or take back cuts in Grid study (Expert)",
            "island_cuts",
        ),
        "Island requirements: cannot be used for this solve. "
        "Check them in the Island block of Grid study.": (
            "Island requirements: cannot be used for this solve.",
            "Check them in the Island block of Grid study (Expert)",
            "island",
        ),
    }
    assert front.GUIDED_LINK_TARGETS == frozenset({"island", "island_cuts"})
    assert {t for _, _, t in front._ISLAND_GUIDED.values()} <= front.GUIDED_LINK_TARGETS


def test_a_front_with_no_points_carries_no_guided_text():
    # The fallback: readers use `text` when `text_guided` is absent.
    from services.adequacy.front import degenerate_findings

    out = degenerate_findings(
        [], "ens_cap", voll=1.0, outage_model=False, reference_co2=None
    )
    assert "text_guided" not in out and out["text"] is None
