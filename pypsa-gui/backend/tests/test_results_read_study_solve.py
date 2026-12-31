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
    "/api/results/storage_dispatch",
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
    "/api/results/co2_limit",
    "/api/results/process_uc_check",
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


def _live_leftovers(n):
    """An earlier solve's result snapshots and CO2 goal left in the live state: a study read that took
    any of them would answer differently from the live twin (R2)."""
    gens = n.generators_t.p.copy() * 0 + 999.0
    return {
        "lopf_results": {"generators_t.p": gens},
        "ac_pf_results": {"generators_t.p": gens},
        "last_co2_cap": {"limit_t": 1.0, "periods": {}},
    }


def test_every_results_route_reads_the_study_solve(
    client, live_answers, after_study, monkeypatch
):
    """Each route answers from the study's held solve exactly what it answers when the same solve is
    the live one, and says it is the study's; the live network itself has no dispatch, and the live
    state holds an earlier solve's side-results, snapshots and goal (R2)."""
    from routers import results as R

    held = after_study.solver_state[study_solve.KEY]["network"]
    for key, value in _live_leftovers(held).items():
        monkeypatch.setitem(R._state, key, value)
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
    # The LP charged each period once (objective weight 1); the capture counts its 10 years.
    assert dec["cost_before_shortfall_eur"] == pytest.approx(
        held["objective"] - capture["lost_load_objective_eur"]
    )


def test_the_summary_says_why_the_study_has_no_cost(client, after_study):
    from services.solver.assumptions import SOLVE_STRATEGY_META

    url = "/api/results/objective_decomposition"
    assert client.get(url).json()["cost_before_shortfall_reason"] is None
    held = after_study.solver_state[study_solve.KEY]
    held["network"].meta[SOLVE_STRATEGY_META] = "myopic"
    dec = client.get(url).json()
    assert dec["cost_before_shortfall_eur"] is None
    assert "solved one period at a time" in dec["cost_before_shortfall_reason"]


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
    assert dec["cost_before_shortfall_out_of_date"] is False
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
    ctx.solver_state["eh_study"] = {
        "status": "done",
        "started_at": 1700000000.5,
        "network_revision": dirty_state.revision(),
    }
    study_solve.keep(ctx.solver_state, _network(), None, _sink(_network(), 222.0))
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
    state = copy.deepcopy(dict(held["state"]))
    for url in ROUTES:
        client.get(url)
    after = _frames(n)
    assert after.keys() == before.keys()
    for key, df in before.items():
        pd.testing.assert_frame_equal(after[key], df, check_like=False, obj=str(key))
    assert dict(n.meta) == meta and n.objective == objective
    assert held["state"].keys() == state.keys()
    capture, kept = held["state"]["last_lost_load"], state["last_lost_load"]
    pd.testing.assert_frame_equal(capture["lost_load_t"], kept["lost_load_t"])
    assert {k: v for k, v in capture.items() if k != "lost_load_t"} == {
        k: v for k, v in kept.items() if k != "lost_load_t"
    }
    assert {k: v for k, v in held["state"].items() if k != "last_lost_load"} == {
        k: v for k, v in state.items() if k != "last_lost_load"
    }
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


def test_nothing_solved_every_route_answers_not_solved(client, after_study):
    """With no live solve and no study solve, every route answers its not-solved reply (never a 500,
    never figures, never the study header)."""
    after_study.solver_state.pop(study_solve.KEY)
    for url in ROUTES:
        r = client.get(url)
        assert r.status_code in (200, 204), (url, r.status_code, r.text[:200])
        assert SOURCE not in r.headers, url
        if url.endswith(("/adequacy", "/reserve_margin")):
            # These answer from the live stash, gated by its own settings, as before te 58: never the
            # study's figures.
            assert "222" not in r.text, url
            continue
        if url.endswith(
            "/objective_decomposition"
        ):  # the audit route answers on any state
            assert r.json()["cost_before_shortfall_eur"] is None
            continue
        if r.status_code == 200:  # an availability payload, not figures
            body = r.json()
            assert (
                body.get("available") is False
                or body.get("configured") is False
                or (body.get("status") == "unavailable")
            ), (url, str(body)[:200])


def test_explicit_state_is_read_as_given(after_study):
    """`_solved_settings(state, n)` reads the state it is handed (a scenario's, in the workbook), never
    the served run's."""
    from routers import results as R

    held = after_study.solver_state[study_solve.KEY]
    given = {"last_solve_settings": {"voll_eur_per_mwh": 5.0}}
    assert R._solved_settings(given, held["network"]) == {"voll_eur_per_mwh": 5.0}


def test_withheld_state_needs_a_held_solve(after_study):
    after_study.solver_state["eh_study"]["network_revision"] = (
        dirty_state.revision() + 1
    )
    assert study_solve.withheld_state(after_study) == "out_of_date"
    after_study.solver_state.pop(study_solve.KEY)
    assert study_solve.withheld_state(after_study) is None


def test_withheld_state_without_solver_state():
    from types import SimpleNamespace

    assert study_solve.withheld_state(SimpleNamespace(solver_state=None)) is None


# The side-results stashes a study and an earlier live solve each leave: every one differs (T1).
_STASHES = {
    "last_reserve_margin": lambda v: {
        "configured": True,
        "margin": v,
        "required_mw": v,
    },
    "last_co2_cap": lambda v: {"limit_t": v, "periods": {}},
    "last_process_uc_check": lambda v: {"periods": {"2030": {"extra_cost_eur": v}}},
}


@pytest.mark.parametrize(
    ("url", "key"),
    [
        ("/api/results/reserve_margin", "last_reserve_margin"),
        ("/api/results/co2_limit", "last_co2_cap"),
        ("/api/results/process_uc_check", "last_process_uc_check"),
    ],
)
def test_side_results_read_the_study_solves_stash(
    client, after_study, monkeypatch, url, key
):
    from routers import results as R

    held = after_study.solver_state[study_solve.KEY]
    for k, make in _STASHES.items():
        monkeypatch.setitem(R._state, k, make(111.0))
        held["state"][k] = make(222.0)
    r = client.get(url)
    assert r.status_code == 200 and r.headers.get(SOURCE) == "study", (
        url,
        r.text[:200],
    )
    assert "222" in r.text and "111" not in r.text, r.text[:200]


def test_process_view_reads_the_study_solves_capture(client, after_study, monkeypatch):
    """The process view is handed the held lost-load capture, not the live one (T1)."""
    from routers import results as R

    seen = {}

    def fake(n, lost_load=None):
        seen["lost_load"] = lost_load
        return {"units": []}

    monkeypatch.setattr(R, "compute_process_view", fake)
    assert client.get("/api/results/process_view").status_code == 200
    held = after_study.solver_state[study_solve.KEY]
    assert seen["lost_load"] is held["state"]["last_lost_load"]


def test_a_204_carries_no_study_header(client, after_study):
    """F4: a route that resolved the study run but had nothing to serve says no source."""
    r = client.get("/api/results/co2_limit")  # the held state has no CO2 goal
    assert r.status_code == 204 and SOURCE not in r.headers


def test_the_workbook_says_it_is_the_studys(client, after_study):
    """F3: the workbook and its chooser serve the study's solve, and say so."""
    r = client.get("/api/results/workbook/views")
    assert r.status_code == 200 and r.headers.get(SOURCE) == "study"
    r = client.get("/api/results/workbook.xlsx", params={"views": "dispatch"})
    assert r.status_code == 200 and r.headers.get(SOURCE) == "study"


def test_headline_kpis_resolve_one_run(client, after_study, monkeypatch):
    """F1: one response resolves its run once."""
    from routers import results as R

    calls = []
    real = R._results_run
    monkeypatch.setattr(R, "_results_run", lambda: calls.append(1) or real())
    assert client.get("/api/results/headline_kpis").status_code == 200
    assert len(calls) == 1


def test_a_study_start_drops_the_previous_held_solve():
    """T2 / R3: `run_eh_study` pops the held solve before anything else can fail, so a later done
    record never sits over an earlier study's solve."""
    import threading

    from models.energy_hub import default_strong_grid_pack
    from services.adequacy import eh_study as S

    store = {study_solve.KEY: {"network": object()}}

    def stop(_network):
        raise RuntimeError("stop after the private copy")

    with pytest.raises(RuntimeError, match="stop after"):
        S.run_eh_study(
            _network(),
            default_strong_grid_pack(),
            None,
            lock=threading.RLock(),
            stop_event=threading.Event(),
            store=store,
            on_private_copy=stop,
        )
    assert store[study_solve.KEY] is None


def test_the_summary_figure_with_an_objective_constant(client, after_study):
    """T3: with a non-zero objective constant the Summary's figure is still the study's
    cost_at_target (objective less shortfall), which is NOT the LP total less shortfall."""
    from services.adequacy.report import build_adequacy_report

    # A single-period solve whose extendable unit starts from existing capacity: PyPSA 1.x puts that
    # capacity's fixed cost in the objective constant (not in a multi-period solve). Non-unit
    # weightings, as R9.
    import pypsa

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    n.snapshot_weightings.loc[:, :] = 2190.0
    n.add("Bus", "A", carrier="AC")
    n.add("Load", "L", bus="A", p_set=[50.0, 60.0, 70.0, 55.0])
    n.add(
        "Generator",
        "gas",
        bus="A",
        p_nom_extendable=True,
        p_nom=20.0,
        capital_cost=60_000.0,
        marginal_cost=45.0,
    )
    n.optimize(solver_name="highs")
    constant = float(n.objective_constant)
    assert constant > 0
    held = after_study.solver_state[study_solve.KEY]
    ll = pd.DataFrame({"A": [0.0, 3.0, 0.0, 0.0]}, index=n.snapshots)
    capture = {
        "lost_load_t": ll,
        "lost_load_total_mwh": 3.0 * 2190.0,
        "lost_load_cost_eur": 3.0 * 2190.0 * 2220.0,
        "voll_eur_per_mwh": 2220.0,
    }
    study_solve.keep(
        after_study.solver_state, n, held["cfg"], {"last_lost_load": capture}
    )
    held = after_study.solver_state[study_solve.KEY]
    n = held["network"]
    capture = held["state"]["last_lost_load"]
    cost_at_target = build_adequacy_report(n, held["cfg"], {}, capture)["cost"][
        "total_system_cost_eur"
    ]
    dec = client.get("/api/results/objective_decomposition").json()
    assert dec["n_objective_constant"] == pytest.approx(constant)
    assert dec["cost_before_shortfall_eur"] == pytest.approx(cost_at_target, abs=1.0)
    assert dec["cost_before_shortfall_out_of_date"] is False
    assert dec["lp_total"] - capture["lost_load_cost_eur"] == pytest.approx(
        cost_at_target + constant, abs=1.0
    )


# ── te 72: the gaps the routers/results.py mutation run found ────────────────────────────────────

# Routes the no-solve sweep above leaves out: each gates on `_results_run() is None` itself and
# answers a plain not-solved reply. Without that gate the next line reads `run.network` and the route
# 500s, so the status code tells the gate from a later fallback. The sweep above does not name them:
# lcoh/losses/billing answer 204 and the grid-risk route a payload, not figures.
_NO_SOLVE_GATES = [
    "/api/results/lcoh",
    "/api/results/losses",
    "/api/results/billing",
]


@pytest.mark.parametrize("url", _NO_SOLVE_GATES)
def test_the_no_solve_gate_answers_204_before_reading_a_run(
    client, after_study, monkeypatch, url
):
    from routers import results as R

    after_study.solver_state.pop(study_solve.KEY)
    monkeypatch.setattr(R, "_results_run", lambda: None)
    r = client.get(url)
    assert r.status_code == 204 and SOURCE not in r.headers, (url, r.text[:200])


def test_the_grid_risk_gate_answers_unavailable_before_reading_a_run(monkeypatch):
    from routers import results as R

    monkeypatch.setattr(R, "_results_run", lambda: None)
    out = R.grid_risk_production_of(object(), "p-1")
    assert out == {"available": False, "project_id": "p-1", "omitted": None}


def _run(source, state):
    from routers import results as R

    return R.ResultsRun("net", state, "cfg", source)


@pytest.mark.parametrize("source", ["live", "snapshot"])
def test_side_results_read_the_live_state_unless_the_run_is_the_studys(
    monkeypatch, install_network, source
):
    """Only a study run lends its stash; a live run or a kept run's solve-time snapshot reads the live
    `_state`, as before te 58."""
    from routers import results as R

    install_network(_network(), name="P")
    monkeypatch.setattr(R, "_results_run", lambda: _run(source, {"marker": "other"}))
    run = R._side_results()
    assert run.state is R._state and run.source == "live"


def test_side_results_without_a_run_read_the_live_state(monkeypatch, install_network):
    from routers import results as R

    install_network(_network(), name="P")
    monkeypatch.setattr(R, "_results_run", lambda: None)
    assert R._side_results().state is R._state


def test_side_results_take_the_study_run_as_it_is(monkeypatch):
    from routers import results as R

    study = _run("study", {"marker": "study"})
    monkeypatch.setattr(R, "_results_run", lambda: study)
    assert R._side_results() is study


def test_renewable_fraction_reads_a_run_with_no_settings(
    client, after_study, monkeypatch
):
    """A solve that left no settings stash still answers (no enforced target), never a 500."""
    from routers import results as R

    monkeypatch.setattr(R, "_solved_settings", lambda *a, **k: None)
    r = client.get("/api/results/renewable_fraction")
    assert r.status_code == 200, r.text[:200]
    assert r.json().get("target") is None


def test_reserve_margin_without_a_stash_tells_unsolved_from_unconfigured(
    client, after_study, monkeypatch
):
    """No margin stash: 204 when the solve's settings are unknown, `configured: false` when the solve
    ran without a margin."""
    from routers import results as R

    held = after_study.solver_state[study_solve.KEY]
    held["state"].pop("last_reserve_margin", None)
    monkeypatch.setattr(R, "_solved_settings", lambda *a, **k: None)
    assert client.get("/api/results/reserve_margin").status_code == 204
    monkeypatch.setattr(
        R, "_solved_settings", lambda *a, **k: {"voll_eur_per_mwh": 0.0}
    )
    r = client.get("/api/results/reserve_margin")
    assert r.status_code == 200 and r.json() == {"configured": False}


def test_the_workbook_chooser_names_no_source_without_a_study_solve(
    client, install_network, after_study
):
    """No live dispatch and no study solve: the chooser lists every tab as empty and says no source."""
    after_study.solver_state.pop(study_solve.KEY)
    r = client.get("/api/results/workbook/views")
    assert r.status_code == 200 and SOURCE not in r.headers
    assert not any(v["available"] for v in r.json()["views"])


def test_headline_cards_resolve_the_served_run_when_given_none(client, after_study):
    """`_headline_cards()` with no run reads the study's solve, the same cards as when handed that run."""
    from routers import results as R

    run = R._results_run()
    assert run is not None and run.source == "study"
    assert R._headline_cards() == R._headline_cards(run)


def test_headline_cards_take_the_run_they_are_given(client, after_study, monkeypatch):
    from routers import results as R

    run = R._results_run()
    monkeypatch.setattr(R, "_results_run", lambda: pytest.fail("resolved a second run"))
    R._headline_cards(run)


def test_renewable_fraction_passes_the_solved_target(client, after_study, monkeypatch):
    from routers import results as R

    monkeypatch.setattr(
        R, "_solved_settings", lambda *a, **k: {"min_renewable_fraction": 0.5}
    )
    assert client.get("/api/results/renewable_fraction").json().get("target") == 0.5


def test_the_no_solve_sweep_covers_the_renewable_fraction_gate(
    client, after_study, monkeypatch
):
    from routers import results as R

    monkeypatch.setattr(R, "_results_run", lambda: None)
    assert client.get("/api/results/renewable_fraction").status_code == 204


@pytest.mark.parametrize(
    ("url", "fn"),
    [
        ("/api/results/lcoh", "compute_lcoh"),
        ("/api/results/losses", "compute_losses_summary"),
    ],
)
def test_a_none_payload_is_not_solved_and_a_payload_is_served(
    client, after_study, monkeypatch, url, fn
):
    from routers import results as R

    monkeypatch.setattr(R, fn, lambda *a, **k: None)
    assert client.get(url).status_code == 204
    monkeypatch.setattr(R, fn, lambda *a, **k: {"served": True})
    assert client.get(url).json() == {"served": True}


def test_lcoh_reads_the_runs_own_solver_config(client, after_study, monkeypatch):
    from routers import results as R
    from services.solver_service import SolverConfig

    seen = []
    monkeypatch.setattr(R, "compute_lcoh", lambda n, cfg, **k: seen.append(cfg) or {})
    cfg = SolverConfig()
    run = R.ResultsRun(R._results_run().network, {}, cfg, "study")
    monkeypatch.setattr(R, "_results_run", lambda: run)
    client.get("/api/results/lcoh")
    run2 = R.ResultsRun(run.network, {}, None, "study")
    monkeypatch.setattr(R, "_results_run", lambda: run2)
    client.get("/api/results/lcoh")
    assert seen[0] is cfg and isinstance(seen[1], SolverConfig) and seen[1] is not cfg


@pytest.mark.parametrize("held", [True, False])
def test_losses_say_whether_an_ac_pf_result_is_held(
    client, after_study, monkeypatch, held
):
    from routers import results as R

    seen = []
    monkeypatch.setattr(
        R, "compute_losses_summary", lambda n, src, flag, **k: seen.append(flag) or {}
    )
    base = R._results_run()
    state = {"ac_pf_results": {"x": 1}} if held else {}
    monkeypatch.setattr(
        R, "_results_run", lambda: R.ResultsRun(base.network, state, None, "study")
    )
    client.get("/api/results/losses")
    assert seen == [held]


def test_billing_refuses_mid_solve_and_serves_a_payload(
    client, after_study, monkeypatch
):
    from routers import results as R
    from services.results import billing

    monkeypatch.setattr(R, "_solver_in_flight", lambda: True)
    r = client.get("/api/results/billing")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "solver_in_flight"
    monkeypatch.setattr(R, "_solver_in_flight", lambda: False)
    monkeypatch.setattr(billing, "compute_billing", lambda *a, **k: None)
    assert client.get("/api/results/billing").status_code == 204
    monkeypatch.setattr(billing, "compute_billing", lambda *a, **k: {"bill": 1})
    assert client.get("/api/results/billing").json() == {"bill": 1}


def test_headline_cards_without_any_run_read_the_live_context(
    install_network, monkeypatch
):
    from routers import results as R

    from services.results import headline_kpis as H

    install_network(_network(), name="P")
    # A project loaded with dispatch reads "completed"; "idle" means an import.
    monkeypatch.setitem(R._state, "status", "completed")
    monkeypatch.setattr(R, "_results_run", lambda: None)
    monkeypatch.setattr(H, "headline_kpis", lambda ctx, **kw: {"ctx": ctx, **kw})
    out = R._headline_cards()
    assert out["ctx"] is R.PyPSAService.get_active_context()
    assert out["cost"] is not None and out["lost_load"] is not None
    assert out["settings_kept"] is True


def test_headline_cards_of_an_imported_solve_say_its_settings_are_unknown(
    install_network, monkeypatch
):
    """The same network with the status "idle": it came with an import, not from a solve or a load."""
    from routers import results as R

    from services.results import headline_kpis as H

    install_network(_network(), name="P")
    assert R._state["status"] == "idle"
    monkeypatch.setattr(R, "_results_run", lambda: None)
    monkeypatch.setattr(H, "headline_kpis", lambda ctx, **kw: {"ctx": ctx, **kw})
    out = R._headline_cards()
    assert out["cost"] is not None
    assert out["lost_load"] is None and out["settings_kept"] is False


def test_headline_cards_use_the_runs_config_or_a_default(after_study, monkeypatch):
    from routers import results as R
    from services.solver_service import SolverConfig

    seen = []
    monkeypatch.setattr(R, "compute_lcoh", lambda n, cfg, **k: seen.append(cfg) or {})
    base = R._results_run()
    cfg = SolverConfig()
    R._headline_cards(R.ResultsRun(base.network, base.state, cfg, "study"))
    R._headline_cards(R.ResultsRun(base.network, base.state, None, "study"))
    assert seen[0] is cfg and isinstance(seen[1], SolverConfig) and seen[1] is not cfg


def test_solved_settings_reads_what_it_is_handed(monkeypatch):
    from routers import results as R

    monkeypatch.setattr(R, "_results_run", lambda: pytest.fail("resolved a run"))
    given = {"last_solve_settings": {"k": 1}}
    assert R._solved_settings(given, None) == {"k": 1}  # a state alone
    assert R._solved_settings(given, object()) == {
        "k": 1
    }  # both, as the workbook reads a scenario


def test_solved_settings_follows_the_served_run(monkeypatch):
    from routers import results as R

    run = R.ResultsRun("net", {"last_solve_settings": {"k": 2}}, None, "study")
    monkeypatch.setattr(R, "_results_run", lambda: run)
    assert R._solved_settings() == {"k": 2}
    monkeypatch.setattr(R, "_results_run", lambda: None)
    monkeypatch.setitem(R._state, "last_solve_settings", {"k": 3})
    assert R._solved_settings() == {"k": 3}


def test_solved_settings_is_none_for_a_failed_or_undispatched_solve(monkeypatch):
    from routers import results as R

    seen = []
    monkeypatch.setattr(R, "_dispatch_ready", lambda n: seen.append(n) or True)
    assert R._solved_settings({"status": "failed"}, "net") is None
    assert R._solved_settings({"status": "done"}, "net") is not None
    assert seen == ["net"]
    monkeypatch.setattr(R, "_dispatch_ready", lambda n: False)
    assert R._solved_settings({"status": "done"}, "net") is None
    monkeypatch.setattr(R, "_dispatch_ready", lambda n: seen.append(n) or True)
    monkeypatch.setattr(R.PyPSAService, "get_network", staticmethod(lambda: "live"))
    seen.clear()
    assert R._solved_settings({"status": "done"}) is not None
    assert seen == ["live"]


def test_a_live_solve_chooser_never_says_it_reads_the_study(
    client, install_network, after_study
):
    """With a live solve and a held study solve, the chooser probes the live network and names no source."""
    from routers import results as R

    install_network(_network(load_scale=1.5), name="P")
    ctx = R.PyPSAService.get_active_context()
    ctx.solver_state["eh_study"] = {
        "status": "done",
        "started_at": 1700000000.5,
        "network_revision": dirty_state.revision(),
    }
    study_solve.keep(ctx.solver_state, _network(), None, _sink(_network(), 222.0))
    r = client.get("/api/results/workbook/views")
    assert r.status_code == 200 and SOURCE not in r.headers


def test_the_study_chooser_rows_carry_label_and_selection(client, after_study):
    rows = client.get("/api/results/workbook/views").json()["views"]
    assert any(r["selected"] for r in rows) and not all(r["selected"] for r in rows)
    renamed = [r for r in rows if r["renamed"]]
    assert [(r["view_id"], r["label"]) for r in renamed] == [
        ("overview", "Overview by period")
    ]


def test_the_chooser_names_the_study_even_while_a_solve_runs(
    client, after_study, monkeypatch
):
    """The study's tabs are not probed mid-solve (every tab reads empty), but the chooser still says it
    reads the study: only the chooser's own mark carries that header then."""
    from routers import results as R

    monkeypatch.setattr(R, "_solver_in_flight", lambda: True)
    r = client.get("/api/results/workbook/views")
    assert r.status_code == 200 and r.headers.get(SOURCE) == "study"
    assert not any(v["available"] for v in r.json()["views"])


def test_the_chooser_selects_exactly_the_default_views(
    client, after_study, monkeypatch
):
    from services.results_workbook import registry

    all_ids = [
        r["view_id"] for r in client.get("/api/results/workbook/views").json()["views"]
    ]
    chosen = all_ids[:2]
    monkeypatch.setattr(registry, "resolve_views", lambda scope: chosen)
    rows = client.get("/api/results/workbook/views").json()["views"]
    assert [r["view_id"] for r in rows if r["selected"]] == chosen


def test_solved_settings_given_only_a_network_reads_the_live_state(monkeypatch):
    from routers import results as R

    monkeypatch.setattr(R, "_results_run", lambda: pytest.fail("resolved a run"))
    monkeypatch.setitem(R._state, "last_solve_settings", {"k": 9})
    assert R._solved_settings(None, object()) == {"k": 9}


def test_the_canvas_reads_the_sizes_the_study_chose(client, after_study):
    """Walkthrough issue 19: the study's solve is a copy, so the project's own components keep size 0."""
    n = study_solve.fallback()["network"]
    sizes = client.get("/api/network/vintage_results").json()["study"]["sizes"]
    assert sizes["Generator"] == pytest.approx(n.generators.p_nom_opt.to_dict())


def test_the_projects_own_solve_names_no_study_sizes(
    client, install_network, monkeypatch
):
    _live_twin(install_network, monkeypatch)
    assert client.get("/api/network/vintage_results").json()["study"] is None
