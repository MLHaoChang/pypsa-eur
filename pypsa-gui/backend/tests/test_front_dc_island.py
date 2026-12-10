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


def test_an_island_save_after_the_front_makes_it_stale(
    client, tmp_projects_dir, session_ctx
):
    """F2-3: an island save moves no edit counter, so the sidecar digest does."""
    _create(client, "eh_datacenter")
    rec = _run(client)
    assert rec["edited_since_study"] is False
    path = _project_dir(session_ctx, client) / "island_config.json"
    cfg = json.loads(path.read_text())
    path.write_text(
        json.dumps(cfg, indent=1)
    )  # same content, other bytes: still a change

    assert client.get(URL).json()["edited_since_study"] is True
    from services import dirty_state

    rev = dirty_state.revision(session_ctx(client))
    r = client.post(f"{URL}/apply", json={"index": 0, "expected_revision": rev})
    assert r.status_code == 409, r.text
    assert "changed since the front study" in r.json()["detail"]


def test_a_front_point_solves_the_same_model_as_the_main_solve(
    client, tmp_projects_dir, session_ctx, monkeypatch
):
    """F2-4: at a level that does not bind, a front point's objective equals the
    main solve's, so the island rows, reserves and curtailment the main solve
    reads are on the front too."""
    from services.adequacy import sweep

    objectives: list[float] = []
    real = sweep._solve_once

    def spy(cfg, n, lock, log_queue, sink):
        real(cfg, n, lock, log_queue, sink)
        objectives.append(float(n.objective))

    monkeypatch.setattr(sweep, "_solve_once", spy)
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
