# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The results routes read the study's solve (template-e2e 58, option B of te 18, TRIAGE-1201).

After a Guided study the live network carries no dispatch. The results routes then read the
study's own held solve (`services/study_solve.py`), with that solve's state and solver config, and
say so in `X-Results-Source: study`. The live solve wins whenever it is ready.
"""

from __future__ import annotations

import pandas as pd
import pytest

from services import dirty_state, study_solve
from tests.test_results_workbook_views import _network
from tests import test_study_solve_fallback as _fallback
from tests.test_study_solve_fallback import _sink, _unsolved

# Every route a Results page reads its figures from (Summary, headline strip, tabs).
ROUTES = [
    "/api/results/cost_breakdown",
    "/api/results/objective_decomposition",
    "/api/results/economics_by_carrier",
    "/api/results/statistics",
    "/api/results/headline_kpis",
    "/api/results/generators",
    "/api/results/storage_units",
    "/api/results/carrier_kpis",
    "/api/results/renewable_fraction",
    "/api/results/operating_reserve",
    "/api/results/emissions",
    "/api/results/prices",
    "/api/results/price_drivers",
    "/api/results/curtailment",
    "/api/results/curtailment/by_cause",
    "/api/results/line_duals",
    "/api/results/unit_commitment",
    "/api/results/loads",
    "/api/results/lost_load",
    "/api/results/adequacy",
    "/api/results/reserve_margin",
    "/api/results/process_view",
    "/api/results/asset_economics",
    "/api/results/cfe_score",
    "/api/results/value_flows",
    "/api/results/energy_flows",
    "/api/results/load_shape",
    "/api/results/displayed/overview",
]
SOURCE = study_solve.SOURCE_HEADER
after_study = (
    _fallback.after_study
)  # the study fixture: live network without dispatch, a held study solve


def _read(client, url):
    r = client.get(url)
    body = (
        r.json()
        if r.status_code == 200 and "json" in r.headers.get("content-type", "")
        else None
    )
    return r, body


def _live_twin(install_network, monkeypatch):
    """The same solve as the study's, installed as the live network with the study's state: what the
    routes answer when this solve is the live one."""
    from routers import results as R
    from services.solver_service import SolverConfig

    n = _network()
    install_network(n, name="P")
    for key, value in _sink(n, 222.0).items():
        monkeypatch.setitem(R._state, key, value)
    cfg = SolverConfig()
    cfg.voll = 2220.0
    monkeypatch.setitem(R._state, "solver_config", cfg)


def _comparable(body):
    """A body without the fields that name the read itself (time, request) rather than the figures."""
    if isinstance(body, dict):
        return {
            k: _comparable(v)
            for k, v in body.items()
            if k not in ("comparison", "generated_at", "binding")
        }
    if isinstance(body, list):
        return [_comparable(v) for v in body]
    return body


@pytest.fixture
def live_answers(client, install_network, monkeypatch):
    _live_twin(install_network, monkeypatch)
    out = {}
    for url in ROUTES:
        r, body = _read(client, url)
        assert SOURCE not in r.headers, url
        out[url] = (r.status_code, _comparable(body))
    monkeypatch.undo()
    return out


def test_every_results_route_reads_the_study_solve(client, live_answers, after_study):
    """Each route answers from the study's held solve exactly what it answers when the same solve is
    the live one, and says it is the study's; the live network itself has no dispatch."""
    served = [u for u, (code, _) in live_answers.items() if code == 200]
    assert len(served) >= 20, served  # the fixture solve fills most tabs
    for url in ROUTES:
        r, body = _read(client, url)
        code, live_body = live_answers[url]
        assert r.status_code == code, (url, r.status_code, r.text[:200])
        if code == 200:
            assert r.headers.get(SOURCE) == "study", url
            assert _comparable(body) == live_body, url


def test_the_study_read_uses_the_study_solves_state_not_the_live_one(
    client, after_study
):
    """The live `_state` holds an earlier solve's side-results (111); the study's are 222."""
    lost = client.get("/api/results/lost_load").json()
    assert lost["voll_eur_per_mwh"] == pytest.approx(2220.0)
    held = after_study.solver_state[study_solve.KEY]
    capture = held["state"]["last_lost_load"]
    dec = client.get("/api/results/objective_decomposition").json()
    assert dec["cost_before_shortfall_eur"] == pytest.approx(
        held["objective"] - capture["lost_load_cost_eur"]
    )


def test_the_summary_figure_is_the_studys_cost_at_target(client, after_study):
    """R9: the Summary's cost before shortfall costs is the study's `cost_at_target` (the adequacy
    report's total system cost, `eh_study` stage cost), on a non-unit-weighted network; the status
    objective is the decomposition's objective."""
    from services.adequacy.report import build_adequacy_report

    held = after_study.solver_state[study_solve.KEY]
    report = build_adequacy_report(
        held["network"], held["cfg"], {}, held["state"]["last_lost_load"]
    )
    cost_at_target = report["cost"]["total_system_cost_eur"]
    assert float(held["network"].snapshot_weightings.objective.iloc[0]) != 1.0
    dec = client.get("/api/results/objective_decomposition").json()
    assert dec["cost_before_shortfall_eur"] == pytest.approx(cost_at_target, abs=1.0)
    assert client.get("/api/simulation/status").json()["objective"] == pytest.approx(
        dec["n_objective"]
    )


def test_a_live_solve_wins_over_the_study(
    client, install_network, after_study, monkeypatch
):
    from routers import results as R

    live = _network(load_scale=1.5)
    install_network(live, name="P")
    ctx = R.PyPSAService.get_active_context()
    study_solve.keep(ctx.solver_state, _network(), None, _sink(_network(), 222.0))
    ctx.solver_state["eh_study"] = {
        "status": "done",
        "network_revision": dirty_state.revision(),
    }
    r = client.get("/api/results/objective_decomposition")
    assert r.status_code == 200 and SOURCE not in r.headers
    assert r.json()["n_objective"] == pytest.approx(float(live.objective))


def test_an_edit_after_the_study_reads_out_of_date(client, after_study):
    after_study.solver_state["eh_study"]["network_revision"] = (
        dirty_state.revision() + 1
    )
    for url in (
        "/api/results/cost_breakdown",
        "/api/results/statistics",
        "/api/results/headline_kpis",
    ):
        r = client.get(url)
        assert r.status_code == 204, url
        assert r.headers.get("X-Results-State") == "out_of_date", url
        assert SOURCE not in r.headers, url


def test_a_study_whose_freshness_cannot_be_told_reads_unknown(client, after_study):
    after_study.solver_state["eh_study"]["network_revision"] = None
    r = client.get("/api/results/cost_breakdown")
    assert r.status_code == 204 and r.headers.get("X-Results-State") == "unknown"


def test_no_study_no_solve_is_a_plain_204(client, after_study):
    after_study.solver_state.pop(study_solve.KEY)
    after_study.solver_state.pop("eh_study")
    r = client.get("/api/results/cost_breakdown")
    assert r.status_code == 204
    assert "X-Results-State" not in r.headers and SOURCE not in r.headers


@pytest.mark.parametrize("status", ["running", "failed", "aborted"])
def test_an_unfinished_study_is_not_read(client, after_study, status):
    after_study.solver_state["eh_study"]["status"] = status
    r = client.get("/api/results/cost_breakdown")
    assert r.status_code == 204
    assert "X-Results-State" not in r.headers and SOURCE not in r.headers


def test_another_projects_study_is_never_read(client, install_network, after_study):
    """R1: the held solve belongs to the context that ran the study; a read of another project
    answers from that project's context."""
    install_network(_unsolved(_network(load_scale=2.0)), name="Q")
    from services.pypsa_service import PyPSAService

    assert PyPSAService.get_active_context() is not after_study
    r = client.get("/api/results/cost_breakdown")
    assert r.status_code == 204 and SOURCE not in r.headers


def _frames(n):
    out = {}
    for comp in n.components:
        out[(comp.name, "static")] = comp.static.copy()
        for attr, df in comp.dynamic.items():
            out[(comp.name, attr)] = df.copy()
    return out


def test_a_study_read_never_changes_the_held_solve(client, after_study):
    """R4: every route run on the held network leaves its frames, meta, objective and state as they were."""
    import copy

    held = after_study.solver_state[study_solve.KEY]
    n = held["network"]
    before, meta, objective = _frames(n), copy.deepcopy(dict(n.meta)), n.objective
    state = copy.deepcopy(
        {k: v for k, v in held["state"].items() if k != "last_lost_load"}
    )
    for url in ROUTES:
        client.get(url)
    after = _frames(n)
    assert after.keys() == before.keys()
    for key, df in before.items():
        pd.testing.assert_frame_equal(after[key], df, check_like=False, obj=str(key))
    assert dict(n.meta) == meta and n.objective == objective
    assert {k: v for k, v in held["state"].items() if k != "last_lost_load"} == state
    assert "solver_config" not in held["state"]


def test_the_cross_origin_client_can_read_the_source(client, after_study, monkeypatch):
    """R7: the header reaches a browser on an allowed origin."""
    import security

    origin = next(iter(sorted(security.allowed_origins())), None)
    if origin is None:
        pytest.skip("no CORS origin configured in this settings profile")
    r = client.get("/api/results/cost_breakdown", headers={"Origin": origin})
    assert r.headers.get(SOURCE) == "study"
    exposed = r.headers.get("access-control-expose-headers", "")
    assert SOURCE in exposed and "X-Results-State" in exposed


def test_the_header_stays_off_other_routes(client, after_study):
    r = client.get("/api/simulation/status")
    assert SOURCE not in r.headers


def test_note_outside_a_request_is_a_no_op():
    study_solve.note_study_read()  # no open record: nothing to mark, nothing raised
    served, token = study_solve.open_served()
    try:
        study_solve.note_study_read()
        assert served == {"source": "study"}
    finally:
        study_solve.close_served(token)


def test_a_displayed_view_binds_the_study_solve(after_study):
    """R5: a displayed view served from the study's solve names that solve's inputs in its binding,
    never the live network's; a re-read binds identically (the ui-ack contract)."""
    from routers import results, results_displayed
    from services import workflow_tools

    first = results_displayed.VIEWS["overview"]()
    assert first["status"] == "ok"
    run = results._results_run()
    assert run is not None and run.source == "study"
    held_inputs = workflow_tools._network_input_fingerprint(run.context(after_study))
    assert first["binding"]["input_sha256"] == held_inputs
    assert held_inputs != workflow_tools._network_input_fingerprint(after_study)
    assert results_displayed.VIEWS["overview"]()["binding"] == first["binding"]
