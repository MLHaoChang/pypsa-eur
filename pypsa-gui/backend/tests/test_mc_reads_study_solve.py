# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa: F401, F811
"""After a study with no LOPF, the Monte Carlo run and its ELCC candidates read the study's own solve,
as the COPT does (dc-expert 02, GK A's conditions M1 to M6)."""

from __future__ import annotations

import pytest

from services import dirty_state, study_solve
from tests.test_adequacy_reads_study_solve import (
    BUILT,
    BUILT_MW,
    _cfg,
    _get,
    _solved,
    after_study,
    template,
)

MC = "/api/results/mc"
CANDIDATES = f"{MC}/elcc_candidates"
SMALL = {"draws": 8, "seed": 3, "cov_target": 1.0}


def _run(client, ctx, **body):
    r = client.post(MC, json={**SMALL, **body})
    assert r.status_code == 200, r.text
    record = ctx.solver_state["mc"]
    record["thread"].join(timeout=120)
    assert record["status"] == "done", record["error"]
    return record


@pytest.fixture
def sampled(monkeypatch):
    """The fleet the engine is handed, and the config it was built with."""
    from services.adequacy import link_supply as L
    from services.adequacy import mc as M
    from services.adequacy import mc_zonal as Z

    seen = {}
    real_mc, real_fleet = M.mc_adequacy, L.assemble_fleet
    real_zonal = Z.zonal_mc_adequacy

    def engine(inputs, **kw):
        seen.setdefault("inputs", inputs)
        return real_mc(inputs, **kw)

    def with_grid(site, **kw):
        # E4-13: the tab draws the grid behind the import Link too.
        seen.setdefault("inputs", site.hub)
        return real_zonal(site, **kw)

    def fleet(n, *a, **kw):
        seen["cfg"] = kw["cfg"]
        return real_fleet(n, *a, **kw)

    monkeypatch.setattr(M, "mc_adequacy", engine)
    monkeypatch.setattr(Z, "zonal_mc_adequacy", with_grid)
    monkeypatch.setattr(L, "assemble_fleet", fleet)
    return seen


def _fleet(units):
    return {str(u.name): (u.capacity_mw, u.q) for u in units}


# ── M1, M6: one solve for the whole snapshot ────────────────────────────────


def test_the_run_samples_the_fleet_the_copt_counts(
    client, after_study, sampled, monkeypatch
):
    from services.adequacy import copt

    held = after_study.solver_state[study_solve.KEY]
    held["cfg"] = _cfg(voll=7777.0)
    screened = {}
    real = copt.screening_analysis

    def spy(units, *a, **kw):
        screened["units"] = units
        return real(units, *a, **kw)

    monkeypatch.setattr(copt, "screening_analysis", spy)
    _get(client, "/api/results/copt")
    record = _run(client, after_study)
    assert sampled["cfg"] is held["cfg"]
    mine, theirs = _fleet(sampled["inputs"].units), _fleet(screened["units"])
    assert mine[BUILT][0] == BUILT_MW
    # E7-02: the COPT screens on the hub side as the run does, with the trusted import Link as a unit,
    # so the two fleets are the same, unit for unit.
    assert any(k.startswith("link:") for k in mine) and mine == theirs
    assert record["solve_source"] == "study:90.0"


def test_after_an_edit_the_run_samples_the_live_network(client, after_study, sampled):
    dirty_state.bump_revision(after_study)
    record = _run(client, after_study)
    assert BUILT not in _fleet(sampled["inputs"].units)
    assert sampled["cfg"] is after_study.solver_state["solver_config"]
    assert record["solve_source"] == study_solve.LIVE


def test_the_users_own_solve_gives_the_same_run_with_or_without_a_study(
    client, after_study, template
):
    after_study.network = _solved(template, built=12.0)
    beside = _run(client, after_study, elcc_portfolio=True)
    for key in (study_solve.KEY, "eh_study"):
        after_study.solver_state.pop(key)
    alone = _run(client, after_study, elcc_portfolio=True)
    assert beside["result"] == alone["result"]
    assert beside["solve_source"] == alone["solve_source"] == study_solve.LIVE


@pytest.fixture
def portfolio(monkeypatch):
    from services.adequacy import portfolio as P

    seen = {}

    def block(inputs, population, **kw):
        seen.update(kw, population=population)
        return {"status": "ok"}

    monkeypatch.setattr(P, "portfolio_block", block)
    return seen


def test_the_portfolio_population_is_the_studys(
    client, after_study, portfolio, monkeypatch
):
    from services.adequacy import portfolio as P

    after_study.solver_state[study_solve.KEY]["network"].generators.loc[
        "rooftop_pv", ["p_nom", "p_nom_opt"]
    ] = 9.0
    real, seen = P.portfolio_population, []

    def spy(n, inputs):
        seen.append(float(n.generators.at["rooftop_pv", "p_nom"]))
        return real(n, inputs)

    monkeypatch.setattr(P, "portfolio_population", spy)
    _run(client, after_study, elcc_portfolio=True)
    assert seen == [9.0] and portfolio["population"]["members"]


def test_the_margin_compared_is_the_same_solves(client, after_study, portfolio):
    from services.adequacy.portfolio import network_fingerprint

    held = after_study.solver_state[study_solve.KEY]
    after_study.solver_state["last_reserve_margin"] = {"of": "another solve"}
    _run(client, after_study, elcc_portfolio=True)
    assert portfolio["margin_payload"] is None
    assert "another solve" in portfolio["margin_missing"]
    assert portfolio["snapshot_fingerprint"] == network_fingerprint(held["network"])

    held["state"] = {"last_reserve_margin": {"of": "the study"}}
    _run(client, after_study, elcc_portfolio=True)
    assert portfolio["margin_payload"] == {"of": "the study"}
    assert portfolio["margin_missing"] is None

    # No margin anywhere: the block keeps its own words.
    held["state"] = {}
    after_study.solver_state["last_reserve_margin"] = None
    _run(client, after_study, elcc_portfolio=True)
    assert portfolio["margin_payload"] is portfolio["margin_missing"] is None

    after_study.solver_state["last_reserve_margin"] = {"of": "the live solve"}
    dirty_state.bump_revision(after_study)
    _run(client, after_study, elcc_portfolio=True)
    assert portfolio["margin_payload"] == {"of": "the live solve"}
    assert portfolio["margin_missing"] is None


def test_the_block_says_why_it_has_no_margin():
    from types import SimpleNamespace

    from services.adequacy import portfolio as P

    inputs = SimpleNamespace(periods=[])
    population = {"members": [P.Member("generator", "g", 1.0)]}
    kw = dict(
        margin_payload=None,
        snapshot_fingerprint="x",
        seed=1,
        draws=1,
        cov_target=1.0,
        baseline=None,
        baseline_key=None,
    )
    real, P.elcc_of_portfolio = P.elcc_of_portfolio, lambda *a, **k: []
    try:
        said = P.portfolio_block(inputs, population, margin_missing="why", **kw)
        plain = P.portfolio_block(inputs, population, **kw)
    finally:
        P.elcc_of_portfolio = real
    assert (said["status"], said["reason"]) == ("margin_unavailable", "why")
    assert plain["reason"].startswith("the last solve set no reserve margin")


# ── M2: no second read, no partial effects ──────────────────────────────────


def _replace_study_during(monkeypatch, ctx, template, times):
    """Every ``assemble_fleet`` up to ``times`` ends with another study's solve in place of the first."""
    from services.adequacy import link_supply as L

    real, calls = L.assemble_fleet, []

    def fleet(n, *a, **kw):
        out = real(n, *a, **kw)
        calls.append(n)
        if len(calls) <= times:
            started = 90.0 + len(calls)
            ctx.solver_state["eh_study"] = {
                **ctx.solver_state["eh_study"],
                "started_at": started,
            }
            study_solve.keep(
                ctx.solver_state, _solved(template, built=20.0 + len(calls)), _cfg()
            )
        return out

    monkeypatch.setattr(L, "assemble_fleet", fleet)
    return calls


def test_a_study_replaced_during_the_read_is_read_again_whole(
    client, after_study, template, monkeypatch, sampled
):
    calls = _replace_study_during(monkeypatch, after_study, template, times=1)
    record = _run(client, after_study)
    assert len(calls) == 2
    assert _fleet(sampled["inputs"].units)[BUILT][0] == 21.0
    assert record["solve_source"] == "study:91.0"


def test_a_study_replaced_at_every_read_starts_nothing(
    client, after_study, template, monkeypatch
):
    _replace_study_during(monkeypatch, after_study, template, times=99)
    r = client.post(MC, json=SMALL)
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (409, "network_busy")
    assert not after_study.solver_state.get("mc")


def test_a_refusal_reaches_the_user_unchanged(client, after_study, monkeypatch):
    from services.adequacy import link_supply as L

    r = client.post(
        MC, json={**SMALL, "elcc_assets": [{"kind": "generator", "name": "gone"}]}
    )
    assert r.status_code == 404 and "gone" in r.json()["detail"]

    def refuse(*a, **kw):
        raise ValueError("bad rate")

    monkeypatch.setattr(L, "assemble_fleet", refuse)
    r = client.post(MC, json=SMALL)
    assert (r.status_code, r.json()["detail"]) == (422, "bad rate")
    r = client.get(CANDIDATES)
    assert (r.status_code, r.json()["detail"]) == (422, "bad rate")


# ── M3, M4: staleness and the sentence ──────────────────────────────────────


def test_a_run_of_the_solve_shown_carries_no_sentence(client, after_study):
    _run(client, after_study)
    body = _get(client, MC).json()
    assert body["edited_since_study"] is False
    assert "solve_note" not in body and "solve_match" not in body


@pytest.mark.parametrize("change", ["study run again", "own solve", "edit"])
def test_a_run_of_another_solve_is_stale_and_says_so(
    client, after_study, template, change
):
    _run(client, after_study)
    if change == "study run again":
        after_study.solver_state["eh_study"] = {
            **after_study.solver_state["eh_study"],
            "started_at": 91.0,
        }
    elif change == "own solve":
        after_study.network = _solved(template)
    else:
        dirty_state.bump_revision(after_study)
    body = _get(client, MC).json()
    assert body["edited_since_study"] is True
    assert body["solve_match"] == "other"
    assert body["solve_note"] == study_solve.SOLVE_NOTES["mc"]["other"]
    assert body["stale_note"] == study_solve.MC_STALE_NOTE


def test_a_run_before_the_study_is_not_the_studys(client, after_study):
    study = after_study.solver_state.pop("eh_study")
    _run(client, after_study)
    assert "solve_note" not in _get(client, MC).json()
    after_study.solver_state["eh_study"] = study
    assert _get(client, MC).json()["solve_match"] == "other"


def test_a_run_from_before_the_stamp_reads_not_known(client, after_study):
    _run(client, after_study).pop("solve_source")
    body = _get(client, MC).json()
    assert body["solve_match"] == "unknown"
    assert body["solve_note"] == study_solve.SOLVE_NOTES["mc"]["unknown"]
    assert "stale_note" not in body
    assert body["edited_since_study"] is False


@pytest.mark.parametrize("status", ["running", "failed"])
def test_a_run_with_no_figures_carries_no_sentence(client, after_study, status):
    after_study.solver_state["mc"] = {"status": status, "result": None}
    assert "solve_note" not in _get(client, MC).json()


def test_another_projects_record_is_judged_by_its_own_solve(after_study):
    """`edited_since` with ``ctx`` never reads the active project's study."""
    from types import SimpleNamespace

    from services import study_state
    from services.adequacy import study_rules

    record = {
        "status": "done",
        "network_revision": 5,
        "solve_source": "live",
        **study_rules.mark(),
    }
    other = SimpleNamespace(
        solver_state={}, network_revision=5, network=after_study.network
    )
    assert study_state.edited_since(record, revision=5, ctx=other) is False
    other.solver_state = {
        **after_study.solver_state,
        "eh_study": {**after_study.solver_state["eh_study"], "network_revision": 5},
    }
    assert study_state.edited_since(record, revision=5, ctx=other) is True


def test_the_campaign_log_agrees_with_the_run(client, after_study, monkeypatch):
    from services.adequacy import campaign

    # A request leaves the test thread on another context.
    monkeypatch.setattr(campaign, "_context", lambda: after_study)
    campaign.start("test")
    record = _run(client, after_study)
    campaign.record("mc", 0, network_revision=record["network_revision"])
    assert campaign.status()["entries"][0]["edited_since_study"] is False
    after_study.solver_state["eh_study"] = {
        **after_study.solver_state["eh_study"],
        "started_at": 91.0,
    }
    assert campaign.status()["entries"][0]["edited_since_study"] is True


def _report_of(client, ctx):
    from services import chat_tools
    from services.reports.evidence import collect_evidence

    def read(kind):
        if kind != "mc":
            return None
        return chat_tools._adequacy_payload("mc", _get(client, MC).json())

    from services.adequacy.study_report import build_study_report

    return collect_evidence(
        study_report=build_study_report(ctx.network, read),
        eh_report=None,
        worksheet=None,
    )


def test_the_report_must_say_when_the_run_is_another_solves(client, after_study):
    from services.reports.evidence import slice_for

    _run(client, after_study)
    note = study_solve.SOLVE_NOTES["mc"]["other"]
    assert note not in _report_of(client, after_study).required_disclosures
    dirty_state.bump_revision(after_study)
    report = _report_of(client, after_study)
    assert note in report.required_disclosures
    # The section's own writer is told, not only the document.
    assert note in slice_for(report, "mc")["required_disclosures"]


@pytest.mark.parametrize("why", ["edited", "not loaded"])
def test_a_run_that_leaves_out_the_studys_unit_says_so(client, after_study, why):
    from services.reports.evidence import slice_for

    if why == "edited":
        dirty_state.bump_revision(after_study)
    else:
        after_study.solver_state.pop(study_solve.KEY)
    line = _get(client, "/api/results/copt").json()["left_out"]
    _run(client, after_study)
    assert _get(client, MC).json()["left_out"] == line
    report = _report_of(client, after_study)
    assert line["text"] in report.required_disclosures
    assert line["text"] in slice_for(report, "mc")["required_disclosures"]


def test_the_evidence_names_only_a_studys_solve(client, after_study, monkeypatch):
    from routers import simulation
    from services import run_evidence

    record = _run(client, after_study)
    # A request leaves the test thread on another context.
    monkeypatch.setattr(simulation, "_state", after_study.solver_state)
    kept = {k: v for k, v in record.items() if k not in run_evidence._PROCESS_KEYS}
    monkeypatch.setattr("routers.results.get_mc", lambda: dict(kept))
    assert run_evidence._study_result("mc", record)["solve_source"] == "study:90.0"
    kept["solve_source"] = study_solve.LIVE
    out = run_evidence._study_result("mc", record)
    assert out and "solve_source" not in out and "left_out" not in out


def test_a_report_saved_before_the_stamp_stays_current(
    client, after_study, monkeypatch
):
    """A project with no study and a run from before the stamp: the report says the solve is not known,
    and the hash a stored report is compared by is the one master wrote."""
    from services.reports.evidence import evidence_hash

    after_study.solver_state.pop("eh_study")
    _run(client, after_study).pop("solve_source")
    now = _report_of(client, after_study)
    assert study_solve.SOLVE_NOTES["mc"]["unknown"] in now.required_disclosures
    monkeypatch.setattr(study_solve, "solve_note", lambda *a: {})
    before = _report_of(client, after_study)
    assert "solve_note" not in before.sections["mc"].payload
    assert evidence_hash(now) == evidence_hash(before)
    assert "solve_note" in now.sections["mc"].payload  # hashing changes nothing


# ── M5: the candidates ──────────────────────────────────────────────────────


def test_every_candidate_offered_is_accepted_by_the_run(client, after_study):
    r = _get(client, CANDIDATES)
    body = r.json()
    offered = {(a["kind"], a["name"]): a["nameplate_mw"] for a in body["assets"]}
    assert offered[("generator", BUILT)] == pytest.approx(BUILT_MW)
    assert r.headers[study_solve.SOURCE_HEADER] == "study"
    names = [{"kind": k, "name": n} for k, n in offered]
    for i in range(0, len(names), body["max_assets"]):
        chunk = names[i : i + body["max_assets"]]
        rows = _run(client, after_study, elcc_assets=chunk)["result"]["elcc"]
        assert [{"kind": x["kind"], "name": x["name"]} for x in rows] == chunk


def test_the_candidates_are_read_with_the_studys_config(
    client, after_study, monkeypatch
):
    from services.adequacy import elcc

    real, seen = elcc.elcc_candidates, []

    def spy(n, **kw):
        seen.append((n, kw["cfg"]))
        return real(n, **kw)

    monkeypatch.setattr(elcc, "elcc_candidates", spy)
    held = after_study.solver_state[study_solve.KEY]
    _get(client, CANDIDATES)
    ((n, cfg),) = seen
    assert n is held["network"] and cfg is held["cfg"]


def test_after_an_edit_the_unit_is_not_offered(client, after_study):
    dirty_state.bump_revision(after_study)
    assert BUILT not in {a["name"] for a in _get(client, CANDIDATES).json()["assets"]}
