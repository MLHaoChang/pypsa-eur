# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""DC 32 PR2 (F6, K4): a change to an input the network fingerprint leaves out ends the feedback run. The project is
the shipped data-centre template; its inputs are resolved and probed for real, and only the plan and the checks are
fakes, so no LP runs."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import json
import threading
import uuid
from types import SimpleNamespace

import pytest

from services import project_registry, project_settings, study_chain
from services.study_chain import feedback_run as FR
from services.study_chain import feedback_store as S
from services.study_chain import feedback_template as FT
from tests.test_chain_feedback_run import FakeTemplate, _ok, _plan
from tests.test_intent_comparison_dc_template import (  # noqa: F401
    _body,
    _defaults,
    hub,
)


@pytest.fixture
def run(client, hub, project_row, monkeypatch):
    """Run one feedback job on the template project; ``at(round)`` is called during that round's plan."""
    name, directory = hub
    row = project_row(name)
    sent = _body(_defaults(client, name), "BC")["inputs"]
    monkeypatch.setattr(FT, "Template", FakeTemplate)
    monkeypatch.setattr(FR, "_job_status", lambda job_id: "running")

    def go(at, *, rounds, leave_out=()):
        request = {k: v for k, v in sent.items() if k not in leave_out}
        FakeTemplate.plans = [_plan(100.0 + k) for k in range(rounds)]
        FakeTemplate.check_results = [
            *[_ok(cuts={"pst_rhs_mva": 5.0 - k}) for k in range(rounds - 1)],
            _ok(),
        ]
        FakeTemplate.during_plan = lambda s: at(s["round"])
        fp, _ = FR._fingerprint(FR._load(str(directory), name))
        spec = {
            "run_id": "bound",
            "project_uuid": str(row.id),
            "request": request,
            "grid_code": None,
            "max_rounds": 4,
            "budget_s": None,
            "fingerprint": fp,
        }
        job = SimpleNamespace(
            id=uuid.uuid4(),
            storage_dir=str(directory),
            project_id=name,
            project_key=project_registry.registry_key(row),
            solver_config_json=json.dumps(spec),
        )
        end = FR.run_queued(job, threading.Event())
        FakeTemplate.during_plan = None
        return end, S.read(directory)

    return SimpleNamespace(go=go, client=client, dir=directory)


def _set_goal(client):
    cfg = client.get("/api/simulation/solver_config").json()
    assert cfg["target_lole_h"] != 7.5
    r = client.put("/api/simulation/solver_config", json={**cfg, "target_lole_h": 7.5})
    assert r.status_code == 200, r.text


def _set_xr(directory):
    before = project_settings.poc_xr(directory)
    study_chain.project_meta.update_key(
        directory,
        project_settings.SETTINGS_KEY,
        lambda stored: {**(stored or {}), project_settings.POC_XR: 17.0},
    )
    assert before != project_settings.poc_xr(directory) == 17.0


def test_a_project_nobody_changes_converges(run):
    """The inputs resolve to the same digest each time, so an unchanged project is never read as changed."""
    end, log = run.go(lambda k: None, rounds=2)
    assert end.status == "completed" and log["status"] == "converged", log


def test_every_check_resolves_on_the_network_as_it_was_loaded(run, monkeypatch):
    """Resolving tags the grid connection of the network it is given. A check that resolved on that network again
    would read the first resolve's tags as the project's own values, and an assumed rating as a saved one."""
    given, tagged = [], []
    real = FR.resolve_inputs

    def spy(row, sd, network, *rest):
        given.append(network.links.to_csv())
        out = real(row, sd, network, *rest)
        tagged.append(network.links.to_csv())
        return out

    monkeypatch.setattr(FR, "resolve_inputs", spy)
    _, log = run.go(lambda k: None, rounds=2)
    assert log["status"] == "converged", log
    assert len(given) == 4  # the start, each round, the converged end
    assert tagged[0] != given[0]  # the template's link carries no tags of its own
    assert set(given) == {given[0]}


@pytest.mark.parametrize("what", ["goal", "xr"])
@pytest.mark.parametrize("rounds", [1, 3])
def test_a_goal_or_xr_change_ends_the_run(run, what, rounds):
    """``rounds`` 3: the change lands in round 1 and stops the run there. 1: it lands in the round that converges."""

    def change(k):
        if k == 1:
            _set_goal(run.client) if what == "goal" else _set_xr(run.dir)

    _, log = run.go(change, rounds=rounds)
    assert log["status"] == "inputs_changed" and len(log["rounds"]) == 1
    stored = study_chain.project_meta.read_key(run.dir, study_chain.META_KEY)
    assert "planning" not in (stored.get("records") or {})


@pytest.mark.parametrize("leave_out", [(), ("ramp_mw_per_min",)])
@pytest.mark.parametrize("rounds", [1, 3])
def test_a_study_basis_change_ends_the_run(run, leave_out, rounds):
    """The ramp limit is the basis's: it reaches the inputs when the request leaves it out, and the plan is judged
    against the basis when the request gives it."""

    def change(k):
        if k == 1:
            study_chain.override_criterion(run.dir, "poc_ramp", 9.0, "changed mid-run")

    _, log = run.go(change, rounds=rounds, leave_out=leave_out)
    assert log["status"] == "inputs_changed" and len(log["rounds"]) == 1
    stored = study_chain.project_meta.read_key(run.dir, study_chain.META_KEY)
    assert "planning" not in (stored.get("records") or {})
