# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The mix comparison end to end (DC chain 21): its forks on the scenario
bundle's lifecycle (``bundle_run.MIX``), the shared ledger, the durable run,
the ranking read from each fork's own planning record, and the chat read
tool over it."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from services import chat_tools, project_meta, project_registry
from services.study_chain import bundle as B
from services.study_chain import bundle_chain as BC
from services.study_chain import bundle_run as BR
from services.study_chain import mix as M
from tests.test_template_marker import (  # noqa: F401
    baseline,
    dc_marker,
    eh_base,
    write_marker,
)

BASE = "Tool Baseline"
URL = f"/api/projects/{BASE}/mix-comparison"


def _fork_dirs(n=4):
    with chat_tools._acting() as (db, user):
        rows = [
            project_registry.resolve_project(db, user, f"{BASE}-mix-{i}")
            for i in range(1, n + 1)
        ]
        return [project_registry.project_dir(r) for r in rows]


def _offer_candidates(base_dir) -> None:
    """Put a candidate of each firm class on the base's saved network, typed
    by its pack technology (``mix.TECHNOLOGY``), so every mix is offered."""
    import pathlib

    import pypsa

    path = pathlib.Path(base_dir) / "network.nc"
    n = pypsa.Network(str(path))
    bus = n.buses.index[0]
    if "gas" not in n.carriers.index:
        n.add("Carrier", "gas", co2_emissions=0.2)
    for name, tech, cost in (
        ("cand_a", "scgt", 41.0),
        ("cand_b", "ccgt", 37.0),
        ("cand_c", "sofc", 53.0),
    ):
        n.add(
            "Generator",
            name,
            bus=bus,
            carrier="gas",
            p_nom=0.0,
            p_nom_extendable=True,
            p_nom_max=50.0,
            capital_cost=1000.0,
            marginal_cost=cost,
        )
        n.generators.at[name, M.TECHNOLOGY] = tech
    n.export_to_netcdf(str(path))


@pytest.fixture
def offering(eh_base):
    _offer_candidates(eh_base.dir)
    return eh_base


@pytest.fixture
def made(client, offering):
    r = client.post(URL)
    assert r.status_code == 201, r.text
    return SimpleNamespace(base=offering, view=r.json(), dirs=_fork_dirs())


def _run_all(dirs, run_id="r1"):
    for i, d in enumerate(dirs, 1):
        BC.run_fork(d, f"{BASE}-mix-{i}", run_id, threading.Event())


def _stage(view, slot, stage):
    fork = next(f for f in view["forks"] if f["slot"] == slot)
    return next(s for s in fork["chain"]["stages"] if s["stage"] == stage)


# ── create ────────────────────────────────────────────────────────────────


def test_create_makes_one_fork_per_default_mix(client, made):
    v = made.view
    assert [f["mix"] for f in v["forks"]] == list(M.DEFAULT_MIXES)
    assert [f["name"] for f in v["forks"]] == [f"{BASE}-mix-{i}" for i in (1, 2, 3, 4)]
    assert [f["overrides"] for f in v["forks"]] == [
        {B.CANDIDATE_MIX: m} for m in M.DEFAULT_MIXES
    ]
    assert v["comparison_set"]["status"] == "ready"
    # Its own index, never the scenario bundle's.
    assert project_meta.read_key(made.base.dir, B.MIX_META_KEY)["bundle_id"]
    assert project_meta.read_key(made.base.dir, B.META_KEY) is None
    for d, mix in zip(made.dirs, M.DEFAULT_MIXES):
        meta = project_meta.read_key(d, B.OVERRIDES_KEY)
        assert meta == {B.CANDIDATE_MIX: mix}
        assert project_meta.read_key(d, "owner_bundle_base") == made.base.id


def test_create_takes_named_mixes(client, offering):
    r = client.post(URL, json={"mixes": ["free", "cc_bess", "scgt_heavy"]})
    assert r.status_code == 201, r.text
    assert [f["mix"] for f in r.json()["forks"]] == ["free", "cc_bess", "scgt_heavy"]


@pytest.mark.parametrize(
    "body,kind",
    [
        ({"mixes": ["free", "cc_bess"]}, "mix_comparison_fork_count"),
        ({"mixes": ["free", "cc_bess", "cc_bess"]}, "mix_comparison_forks_not_distinct"),
        ({"mixes": ["free", "cc_bess", "coal"]}, "mix_overrides_invalid"),
        ({"forks": []}, "mix_comparison_body_invalid"),
    ],
)
def test_create_refuses_a_bad_body_and_writes_nothing(client, offering, body, kind):
    r = client.post(URL, json=body)
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (422, kind)
    assert project_meta.read_key(offering.dir, B.MIX_META_KEY) is None


def test_a_base_with_too_few_candidates_is_refused_naming_them(client, eh_base):
    r = client.post(URL)
    assert r.status_code == 409, r.text
    d = r.json()["detail"]
    assert d["error_kind"] == "mix_comparison_too_few_offered"
    assert "the combined-cycle (CCGT) candidate" in d["message"]
    assert "the fuel cell candidate" in d["message"]
    assert project_meta.read_key(eh_base.dir, B.MIX_META_KEY) is None


def test_a_named_mix_with_nothing_to_build_is_refused_by_name(client, eh_base):
    r = client.post(URL, json={"mixes": ["free", "cc_bess", "scgt_heavy"]})
    d = r.json()["detail"]
    assert (r.status_code, d["error_kind"]) == (409, "mix_not_offered")
    assert "Combined cycle + BESS" in d["message"]


def test_a_second_create_is_refused(client, made):
    r = client.post(URL)
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (
        409,
        "mix_comparison_exists",
    )


def test_a_fork_cannot_hold_a_comparison_or_a_bundle(client, made):
    fork = f"/api/projects/{BASE}-mix-1"
    r = client.post(f"{fork}/mix-comparison")
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (
        409,
        "mix_comparison_nested",
    )
    r = client.post(f"{fork}/scenario-bundle")
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (
        409,
        "scenario_bundle_nested",
    )


def test_the_bundle_and_the_comparison_live_side_by_side(client, made):
    r = client.post(
        f"/api/projects/{BASE}/scenario-bundle",
        json={"forks": [{"load_growth": 1.0}, {"load_growth": 1.2}, {"load_growth": 1.5}]},
    )
    assert r.status_code == 201, r.text
    assert len(client.get(URL).json()["forks"]) == 4
    # A bundle's fork edit never accepts a candidate mix.
    r = client.patch(
        f"/api/projects/{BASE}/scenario-bundle/forks/1",
        json={"overrides": {"candidate_mix": "free"}},
    )
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (
        422,
        "scenario_overrides_invalid",
    )


def test_get_with_no_comparison(client, eh_base):
    body = client.get(URL).json()
    assert (body["comparison_set"], body["forks"], body["ranking"]) == (None, [], None)
    assert list(body["mixes"]) == list(M.MIXES)


# ── the forks' records and the ranking ───────────────────────────────────


def test_the_ranking_reads_each_forks_own_planning_record(client, made):
    _run_all(made.dirs)
    body = client.get(URL).json()
    ranking = body["ranking"]
    assert ranking["variant"] == "best_mix"
    rows = {r["mix"]: r for r in ranking["rows"]}
    assert set(rows) == set(M.DEFAULT_MIXES)
    for r in ranking["rows"]:
        # cost from the planning record (issue 20/44), availability through
        # the agreed metric (issue 13/43): a value, or None with its reason.
        assert (r["cost"] is None) == (r["reason"] is not None)
        a = r["availability"]
        assert (a["value"] is None) == (a["reason"] is not None)
        for key in ("co2_t_per_yr", "cfe"):
            assert (r[key]["value"] is None) == (r[key]["reason"] is not None)
    for f in body["forks"]:
        assert _stage(body, f["slot"], "planning")["status"] == "done"
        assert set(f["result"]["figures"]) == {"availability", "co2_t_per_yr", "cfe"}
    if ranking["recommended"] is not None:
        top = rows[ranking["recommended"]]
        assert top["meets_target"] is True and top["rank"] == min(
            r["rank"] for r in ranking["rows"] if r["meets_target"]
        )
    else:
        assert ranking["no_pick_reason"]


def test_the_ranking_is_stable_across_reads_and_runs(client, made):
    _run_all(made.dirs, "r1")
    first = client.get(URL).json()["ranking"]
    assert client.get(URL).json()["ranking"] == first
    _run_all(made.dirs, "r2")
    again = client.get(URL).json()["ranking"]
    key = lambda rk: [(r["mix"], r["rank"], r["cost"], r["pareto"]) for r in rk["rows"]]  # noqa: E731
    assert key(again) == key(first)
    assert again["recommended"] == first["recommended"]


def test_the_free_mix_holds_nothing_and_a_restricted_one_says_what_it_held(client, made):
    _run_all(made.dirs)
    body = client.get(URL).json()
    notes = {f["mix"]: " ".join(f["result"]["notes"]) for f in body["forks"]}
    assert "every candidate may be built" in notes["free"]
    for mix in ("scgt_heavy", "cc_bess", "fc_pv_bess"):
        assert "held at their built size" in notes[mix]


def test_a_base_ledger_edit_marks_every_mix_out_of_date(client, made):
    _run_all(made.dirs)
    write_marker(
        made.base.dir,
        {**made.base.meta, "ledger": [{"item": "scr_min", "value": 4.0, "source": "user"}]},
    )
    body = client.get(URL).json()
    for f in body["forks"]:
        assert _stage(body, f["slot"], "planning")["freshness"] != "fresh"
        assert f["result"] is None
    assert body["ranking"]["refused"]["error_kind"] == "mix_too_few_forks"
    assert all(r["rank"] is None for r in body["ranking"]["rows"])


def test_the_mix_is_a_ledger_row_of_its_fork(made):
    from services import study_chain

    ledger, problem = study_chain._ledger(made.dirs[1])
    assert problem is None
    rows = [r for r in ledger if r.get("key") == B.LEDGER_PREFIX + B.CANDIDATE_MIX]
    assert [r["value"] for r in rows] == ["cc_bess"]


# ── the durable run (the shared lifecycle, RUN-NEVER-ORPHANED-1) ──────────


def _wait_run(client, timeout=400):
    end = time.monotonic() + timeout
    run = {}
    while time.monotonic() < end:
        run = (client.get(URL).json()["comparison_set"] or {}).get("run") or {}
        if run.get("status") in ("done", "done_with_failures", "aborted", "interrupted"):
            return run
        time.sleep(0.2)
    raise AssertionError(f"the run did not settle: {run}")


def test_the_run_chains_every_mix_on_the_queue_as_its_own_kind(client, made, monkeypatch):
    from services import solve_queue as sq

    kinds = []
    real = sq.solve_queue.enqueue_unique

    def spy(*a, **kw):
        kinds.append(kw.get("kind"))
        return real(*a, **kw)

    monkeypatch.setattr(sq.solve_queue, "enqueue_unique", spy)
    r = client.post(f"{URL}/run")
    assert r.status_code == 200, r.text
    again = client.post(f"{URL}/run")
    assert (again.status_code, again.json()["detail"]["error_kind"]) == (
        409,
        "mix_comparison_running",
    )
    run = _wait_run(client)
    assert (run["status"], run["failed"]) == ("done", [])
    assert kinds == ["mix_comparison"] * 4
    assert client.get(URL).json()["ranking"]["judged"] >= 2


def test_a_gone_job_settles_the_mix_run_on_the_next_read(client, made, monkeypatch):
    from services import solve_queue as sq

    monkeypatch.setattr(
        BR,
        "_enqueue",
        lambda fork, **kw: (
            SimpleNamespace(
                id="00000000-0000-0000-0000-00000000abcd",
                kind="mix_comparison",
                status="queued",
            ),
            True,
        ),
    )
    client.post(f"{URL}/run")
    monkeypatch.setattr(sq.solve_queue, "get_job", lambda _id: None)
    run = client.get(URL).json()["comparison_set"]["run"]
    assert (run["status"], run["reason"]) == (
        "interrupted",
        "the fork's run-queue job was stopped or the app restarted",
    )


def test_an_interrupted_mix_job_names_the_restart_and_fails_its_stage(
    client, made, monkeypatch
):
    from services import solve_queue as sq
    from services import study_chain
    from services.study_chain import record as R

    monkeypatch.setattr(
        BR,
        "_enqueue",
        lambda fork, **kw: (
            SimpleNamespace(
                id="00000000-0000-0000-0000-00000000abce",
                kind="mix_comparison",
                status="queued",
            ),
            True,
        ),
    )
    client.post(f"{URL}/run")
    study_chain.mark_attempt(made.dirs[0], "planning", R.RUNNING)
    monkeypatch.setattr(sq.solve_queue, "get_job", lambda _id: {"status": "interrupted"})
    run = client.get(URL).json()["comparison_set"]["run"]
    assert (run["status"], run["reason"]) == (
        "interrupted",
        "the app restarted while the mix comparison ran",
    )
    planning = next(
        s for s in study_chain.chain_state(made.dirs[0])["stages"] if s["stage"] == "planning"
    )
    assert planning["attempt"]["status"] == R.FAILED


def test_a_job_finds_its_family_by_kind():
    assert BR._family(SimpleNamespace(kind="mix_comparison")) is BR.MIX
    assert BR._family(SimpleNamespace(kind="scenario_bundle")) is BR.SCENARIO


def test_a_cancelled_mix_job_stops_its_run_not_a_bundles(client, made):
    idx = client.post(f"{URL}/run").json()["comparison_set"]
    BR.abort(made.base.dir, fam=BR.MIX)  # stop the real job first
    BR._update(
        made.base.dir,
        idx["bundle_id"],
        lambda i: i.__setitem__("run", {**idx["run"], "status": "running"}),
        BR.MIX,
    )
    job = SimpleNamespace(
        id="j",
        kind="mix_comparison",
        solver_config_json=(
            '{"run_id": "%s", "base_dir": "%s", "slot": %d}'
            % (idx["run"]["run_id"], made.base.dir, idx["run"]["slot"])
        ),
    )
    BR.job_cancelled(job)
    run = client.get(URL).json()["comparison_set"]["run"]
    assert run["status"] == "aborted"


def test_abort_and_delete(client, made):
    r = client.post(f"{URL}/abort")
    assert r.status_code == 200 and r.json()["comparison_set"].get("run") is None
    r = client.delete(URL)
    assert r.status_code == 200, r.text
    assert r.json()["deleted"] == [f"{BASE}-mix-{i}" for i in (1, 2, 3, 4)]
    assert project_meta.read_key(made.base.dir, B.MIX_META_KEY) is None
    r = client.delete(URL)
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (404, "mix_comparison_missing")


def test_deleting_a_fork_removes_it_from_the_comparison(client, made):
    r = client.delete(f"/api/projects/{BASE}-mix-2")
    assert r.status_code in (200, 204), r.text
    assert [f["mix"] for f in client.get(URL).json()["forks"]] == [
        "scgt_heavy",
        "fc_pv_bess",
        "free",
    ]


def test_a_save_of_the_base_keeps_its_comparison_index(client, made):
    from routers import projects

    assert "mix_comparison" in projects._MIX_COMPARISON_META_KEYS
    before = project_meta.read_key(made.base.dir, B.MIX_META_KEY)
    r = client.post(f"/api/projects/{BASE}/save")
    assert r.status_code in (200, 201, 404, 405), r.text
    assert project_meta.read_key(made.base.dir, B.MIX_META_KEY) == before


# ── the chat read tool ────────────────────────────────────────────────────


def _tool(**kw):
    from services.chat_dispatchers import mix_comparison as D

    return D.get_mix_comparison(**kw)


def test_the_tool_schema_offers_the_mixes_the_engine_holds():
    from harness.catalogue_tools import mix_comparison as T

    assert T.MIX_IDS == tuple(M.MIXES)
    (tool,) = T.TOOLS
    assert tool["input_schema"]["properties"]["mix"]["enum"] == list(M.MIXES)
    assert T.ROUTES == {
        "get_mix_comparison": [("GET", "/api/projects/{name}/mix-comparison")]
    }


def test_the_tool_answers_no_data_before_a_comparison(client, eh_base, session_ctx):
    out = _tool()
    assert out["status"] == "no_data" and out["kind"] == "mix_comparison"


def test_the_tool_refuses_an_unknown_mix(client, eh_base):
    with pytest.raises(HTTPException) as e:
        _tool(mix="coal")
    assert (e.value.status_code, e.value.detail["error_kind"]) == (
        422,
        "unknown_candidate_mix",
    )


def test_the_tool_reads_the_routes_ranking(client, made):
    _run_all(made.dirs)
    route = client.get(URL).json()["ranking"]
    out = _tool()
    assert out["status"] == "ok"
    assert out["recommended"] == route["recommended"]
    assert [r["mix"] for r in out["mixes"]] == [r["mix"] for r in route["rows"]]
    assert [r["rank"] for r in out["mixes"]] == [r["rank"] for r in route["rows"]]
    for r, src in zip(out["mixes"], route["rows"]):
        if src["cfe"]["value"] is None:
            assert r["cfe_pct"] is None and r["reasons"]["cfe"]
    assert out["summary"]
    one = _tool(mix="free")["mixes"]
    assert [r["mix"] for r in one] == ["free"]
