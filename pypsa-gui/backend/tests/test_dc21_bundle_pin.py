# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""DC chain 21 against the scenario bundle (DC chain 31): the generalised
``bundle_run`` and the additive ``figures`` field of a fork's planning table.

- The scenario bundle's stored meta and GET body after a run equal a pin
  computed on master (``e587834907``), normalised by ``normalise`` below (the
  same function produced the pin there).
- A master-era record (a planning table without ``figures``) reads current
  after the upgrade, its GET body is unchanged, its bundle ranking is the same
  and the mix figures read ``not recorded``, never 0.
- RUN-NEVER-ORPHANED-1 holds for both families on the shared code: a gone or
  killed worker settles each family's run and fails its fork's running stage.
"""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import json
import math
import pathlib
import re
import threading
from types import SimpleNamespace

import pytest

from services import chat_tools, project_meta, project_registry, study_chain
from services.study import option_ranking as OR
from services.study_chain import bundle as B
from services.study_chain import bundle_chain as BC
from services.study_chain import bundle_run as BR
from services.study_chain import mix as M
from tests.test_scenario_bundle_routes import (  # noqa: F401
    URL,
    _wait_run,
    made,
)
from tests.test_template_marker import (  # noqa: F401
    baseline,
    dc_marker,
    eh_base,
    write_marker,
)

PIN = (
    pathlib.Path(__file__).parent / "fixtures" / "dc21_scenario_bundle_master_pin.json"
)

#: The fork meta keys the bundle writes or reads; every other key is the
#: project's own (its solve time and so on) and only its name is pinned.
FORK_KEYS = (
    "owner_bundle_base",
    "owner_bundle_id",
    "parent_project",
    "scenario_description",
    "scenario_overrides",
    "scenario_type",
    "study_chain",
)

# ── the normaliser (identical on master and here) ─────────────────────────

_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
_HEX12 = re.compile(r"\b[0-9a-f]{12}\b")
_TS = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:[+-]\d\d:\d\d|Z)?")


def normalise(payload, roots=()):
    """``payload`` with every uuid and 12-hex id replaced by ``<id N>`` in
    order of first appearance (keys walked sorted, so equal ids stay equal),
    every ISO timestamp by ``<ts>``, every path under ``roots`` by
    ``<root>``, and every float rounded to 9 significant figures. Content
    digests (64 hex) are kept: they must match. A record's ``upstream``
    digests hash the upstream records (their run time among them), so they
    read ``<digest N>`` in order of first appearance."""
    ids: dict[str, str] = {}
    digests: dict[str, str] = {}

    def _id(m):
        return ids.setdefault(m.group(0), f"<id {len(ids) + 1}>")

    def _digest(v):
        return digests.setdefault(v, f"<digest {len(digests) + 1}>")

    def text(s: str) -> str:
        for r in roots:
            s = s.replace(str(r), "<root>")
        s = _TS.sub("<ts>", s)
        s = _UUID.sub(_id, s)
        return _HEX12.sub(_id, s)

    def walk(x, key=None):
        if isinstance(x, dict):
            if key == "upstream":
                return {k: _digest(x[k]) for k in sorted(x, key=str)}
            return {text(str(k)): walk(x[k], k) for k in sorted(x, key=str)}
        if isinstance(x, (list, tuple)):
            return [walk(v, key) for v in x]
        if isinstance(x, str):
            return text(x)
        if isinstance(x, float) and math.isfinite(x) and x != 0:
            return float(f"{x:.8e}")
        return x

    return walk(payload)


def bundle_payload(client, made) -> dict:
    """The stored meta and the GET body of the made bundle, normalised."""
    base = project_meta.read_meta(made.base.dir)
    forks = [project_meta.read_meta(d) for d in made.dirs]
    raw = {
        "base_meta_keys": sorted(base),
        "index": base.get(B.META_KEY),
        "fork_meta_keys": [sorted(f) for f in forks],
        "fork_meta": [{k: f.get(k) for k in FORK_KEYS} for f in forks],
        "get": client.get(URL).json(),
    }
    roots = {made.base.dir.parent, *(d.parent for d in made.dirs)}
    return normalise(raw, roots=sorted(map(str, roots), key=len, reverse=True))


def _run(client):
    r = client.post(f"{URL}/run")
    assert r.status_code == 200, r.text
    run = _wait_run(client)
    assert (run["status"], run["failed"]) == ("done", [])


def _pin() -> dict:
    return json.loads(PIN.read_text())


def _strip_figures(dirs) -> None:
    """Make each fork's planning table what master wrote: no ``figures``."""
    for d in dirs:
        path = pathlib.Path(d) / BC.RESULT_FILE
        table = json.loads(path.read_text())
        table.pop("figures", None)
        path.write_text(json.dumps(table, indent=2))


# ── Q1: byte-identical to master ──────────────────────────────────────────


def test_a_bundle_runs_meta_and_get_body_equal_masters_pin(client, made):
    _run(client)
    got = bundle_payload(client, made)
    assert got == _pin()
    # The figures are written to the table and kept out of the body and meta.
    assert all("figures" in BC.read_result(d) for d in made.dirs)
    assert "figures" not in json.dumps(got)
    assert B.MIX_META_KEY not in project_meta.read_meta(made.base.dir)


# ── Q2: a master-era record after the upgrade ─────────────────────────────


def _mix_forks(made) -> list[dict]:
    names = [f"Tool Baseline-future-{i}" for i in (1, 2, 3)]
    return [
        {
            "option_id": f"future-{i}",
            "label": name,
            "mix": None,
            "state": BC.comparison_state(d, name),
            "result": BC.read_result(d),
        }
        for i, (name, d) in enumerate(zip(names, made.dirs), 1)
    ]


def test_a_master_era_record_reads_current_and_its_figures_not_recorded(client, made):
    _run(client)
    with_figures = client.get(URL).json()
    _strip_figures(made.dirs)
    assert not any("figures" in BC.read_result(d) for d in made.dirs)

    # Current, not stale: every fork's planning record is fresh and judged.
    view = client.get(URL).json()
    for fork in view["forks"]:
        planning = next(s for s in fork["chain"]["stages"] if s["stage"] == "planning")
        assert (planning["status"], planning["freshness"]) == ("done", "fresh")
    assert view["comparison"]["judged"] == 3
    # The GET body is master's and the ranking ignores the figures.
    assert view == with_figures
    assert bundle_payload(client, made) == _pin()

    # The mix figures read "not recorded", never 0, on the same forks.
    rows = OR.mix_figures(_mix_forks(made))
    assert [r["cost"] for r in rows] == [r["cost"] for r in view["comparison"]["rows"]]
    for row in rows:
        assert row["cost"] is not None
        for key in ("availability", "co2_t_per_yr", "cfe"):
            assert row[key] == {"value": None, "reason": M.NOT_RECORDED}
        assert (row["meets_target"], row["judged_availability"]) == (False, False)


def test_a_master_era_index_and_fork_meta_read_unchanged(client, made):
    """The stored records carry no new field: the branch reads master's
    index and fork keys exactly (the pin), and writes no mix index."""
    _run(client)
    pin = _pin()
    got = bundle_payload(client, made)
    for key in ("base_meta_keys", "index", "fork_meta_keys", "fork_meta"):
        assert got[key] == pin[key], key
    assert BR.read(made.base.dir, BR.MIX) is None


# ── RUN-NEVER-ORPHANED-1 for both families ────────────────────────────────

JOB_1 = "00000000-0000-0000-0000-000000000001"


@pytest.fixture(params=["scenario", "mix"])
def family(request, client, eh_base, monkeypatch):
    """One family's three forks made on the shared code (no MIX route yet).
    The test base offers only the free mix, so the mix forks are made as on
    a base that offers the default three: these tests hold the run's
    lifecycle, not which mixes a base offers."""
    if request.param == "scenario":
        r = client.post(
            URL,
            json={
                "forks": [
                    {"load_growth": 1.0},
                    {"load_growth": 1.2},
                    {"load_growth": 1.5},
                ]
            },
        )
        assert r.status_code == 201, r.text
        fam = BR.SCENARIO
    else:
        fam = BR.MIX
        with chat_tools._acting() as (db, user):
            row = project_registry.resolve_project(db, user, "Tool Baseline")
            monkeypatch.setattr(M, "offered_on_disk", lambda _d: list(M.DEFAULT_MIXES))
            BR.create(db, user.id, row, None, fam=fam)
    idx = BR.read(eh_base.dir, fam)
    assert idx is not None and idx["status"] == "ready"
    with chat_tools._acting() as (db, user):
        dirs = [
            project_registry.project_dir(
                project_registry.resolve_project(db, user, f["name"])
            )
            for f in idx["forks"]
        ]
    return SimpleNamespace(fam=fam, base=eh_base, idx=idx, dirs=dirs)


def _running(f, slot=1, job_id=JOB_1):
    def change(idx):
        idx["run"] = {
            "run_id": "r9",
            "status": "running",
            "slot": slot,
            "job_id": job_id,
            "reason": None,
            "steps": {
                "1": {"status": "done" if slot > 1 else "queued"},
                "2": {"status": "queued"},
                "3": {"status": "queued"},
            },
        }

    BR._update(f.base.dir, f.idx["bundle_id"], change, f.fam)


def _job(f, slot):
    return SimpleNamespace(
        solver_config_json=json.dumps(
            {"run_id": "r9", "base_dir": str(f.base.dir), "slot": slot}
        ),
        storage_dir=str(f.dirs[slot - 1]),
        project_id=f.idx["forks"][slot - 1]["name"],
        enqueued_by_user_id=None,
        id=JOB_1,
        kind=f.fam.kind,
    )


def test_a_gone_worker_settles_each_familys_run_and_fails_its_running_stage(
    family, monkeypatch
):
    """RUN-NEVER-ORPHANED-1: the worker died with the fork mid-stage and its
    job is gone; the next read settles the run and the fork's stage."""
    from services import solve_queue as sq

    _running(family, 2)
    study_chain.mark_attempt(family.dirs[1], "planning", "running")
    monkeypatch.setattr(sq.solve_queue, "get_job", lambda _id: None)
    run = BR.settle(family.base.dir, fam=family.fam)["run"]
    assert (run["status"], run["reason"]) == (
        "interrupted",
        "the fork's run-queue job was stopped or the app restarted",
    )
    assert BR.read(family.base.dir, family.fam)["run"]["status"] == "interrupted"
    [planning] = [
        s
        for s in study_chain.chain_state(family.dirs[1])["stages"]
        if s["stage"] == "planning"
    ]
    assert (planning["attempt"]["status"], planning["attempt"]["reason"]) == (
        "failed",
        "interrupted",
    )
    # The other family's index is never touched.
    other = BR.MIX if family.fam is BR.SCENARIO else BR.SCENARIO
    assert (BR.read(family.base.dir, other) or {}).get("run") is None


def test_an_interrupted_worker_names_each_familys_restart(family, monkeypatch):
    from services import solve_queue as sq

    _running(family, 1)
    monkeypatch.setattr(
        sq.solve_queue, "get_job", lambda _id: {"status": "interrupted"}
    )
    run = BR.settle(family.base.dir, fam=family.fam)["run"]
    assert (run["status"], run["reason"]) == (
        "interrupted",
        f"the app restarted while the {family.fam.noun} ran",
    )


def test_a_chain_that_could_not_run_is_settled_for_each_family(family, monkeypatch):
    """RUN-NEVER-ORPHANED-1: the job is terminal and `chain` raised, so
    nothing will queue the next fork; the next read stops the run."""
    from services import solve_queue as sq

    _running(family, 1)
    monkeypatch.setattr(sq.solve_queue, "get_job", lambda _id: {"status": "completed"})
    job = _job(family, 1)
    BR.chain_pending(job)
    # Before the chain has had its turn the run is left to it.
    assert BR.peek(family.base.dir, family.fam)["run"]["status"] == "running"

    def busy(fork, **kw):
        raise TimeoutError("project metadata busy")

    monkeypatch.setattr(BR, "_enqueue", busy)
    with pytest.raises(TimeoutError):
        BR.chain(job)
    run = BR.settle(family.base.dir, fam=family.fam)["run"]
    assert (run["status"], run["reason"]) == (
        "aborted",
        "the next fork could not be queued",
    )


def test_a_chain_failed_or_cancelled_job_stops_each_familys_run(family):
    _running(family, 1)
    BR.chain_failed(_job(family, 1))
    run = BR.read(family.base.dir, family.fam)["run"]
    assert (run["status"], run["reason"]) == (
        "aborted",
        "the next fork could not be queued",
    )
    _running(family, 1)
    BR.job_cancelled(_job(family, 1))
    run = BR.read(family.base.dir, family.fam)["run"]
    assert (run["status"], run["reason"]) == (
        "aborted",
        "the fork's run-queue job was stopped or the app restarted",
    )


def test_a_killed_worker_mid_chain_never_leaves_a_family_running(family, monkeypatch):
    """The worker is killed between the fork's stage and the chain: a real
    ``run_fork`` stops at a stage that never returns, the job is gone, and
    the next read settles the run."""
    from services import solve_queue as sq

    _running(family, 1)
    gate = threading.Event()

    def killed(r):
        gate.set()
        raise SystemExit("worker killed")

    monkeypatch.setitem(BC.STAGE_RUNNERS, "planning", killed)
    with pytest.raises(SystemExit):
        BC.run_fork(
            family.dirs[0],
            family.idx["forks"][0]["name"],
            "r9",
            threading.Event(),
            read_keys=family.fam.read_keys,
        )
    assert gate.is_set()
    monkeypatch.setattr(sq.solve_queue, "get_job", lambda _id: None)
    running = [
        s["stage"]
        for s in study_chain.chain_state(family.dirs[0])["stages"]
        if (s.get("attempt") or {}).get("status") == "running"
    ]
    assert running == ["planning"]
    run = BR.settle(family.base.dir, fam=family.fam)["run"]
    assert run["status"] == "interrupted"
    for stage in study_chain.chain_state(family.dirs[0])["stages"]:
        assert (stage.get("attempt") or {}).get("status") != "running", stage
