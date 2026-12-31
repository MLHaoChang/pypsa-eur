"""Recommended GFM settings on demand (E2E demo plan 2026-10-14 §7.2, slice 5,
GFM-b): gridspine's ``gfm_settings_campus`` run on the last campus run as a
``campus`` job of the solve queue (the gatekeeper: on the solver's job and
progress path), read back with whether it is still the run's.

The recommender is replaced by a fast stand-in that writes what gridspine
writes, so the queue, the claim and the persisted status are real while the
search is not (``tests/gridspine/test_gfm_tuning.py`` covers it).
"""
import json
import os
import time
import uuid
from pathlib import Path

import pytest
from fastapi import HTTPException

from services import campus_electrical_service as ce
from services import campus_island_tuning as cit
from services import solve_queue as sq
from tests.test_campus_run_queue import _clean_queue, _job, _wait, hub  # noqa: F401

REC = {"label": "heuristic screening", "ledger": ["droop_pct 1-10 % (assumed)"],
       "status": "not_achievable", "achievable": False, "changed": False,
       "settings": {"bess_new_2030": {"model": "gfm_droop",
                                      "current": {"droop_pct": 4.0, "tau_f_s": 0.1, "i_max_pu": 1.2},
                                      "recommended": {"droop_pct": 2.0, "tau_f_s": 0.5,
                                                      "i_max_pu": 1.2}}},
       "cases": [{"key": "2030 h5 seamless E1", "ok_before": False, "binding_before": "rocof",
                  "ok_after": False, "binding_after": "rocof"}],
       "capacity": [{"case": "2030 h5 seamless E1", "kind": "inertia", "delta": 40.0,
                     "unit": "MW·s", "binding": "rocof", "derivation": "f0·ΔP/RoCoF",
                     "feasible": True, "note": ""}],
       "comparison": [], "simulations": 32, "max_simulations": 400, "margin": 0.1,
       "bounds": {}, "allow_i_max": False, "notes": [], "excluded": ["E4"], "failing_left_out": []}


def _run_dir(project):
    d = ce.campus_dir(project) / "run"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _frequency_checked(project):
    (_run_dir(project) / ce.cs.FREQ_EVENTS_CSV).write_text("period,hour,event\n")
    (_run_dir(project) / ce.cs.FREQ_SUMMARY_JSON).write_text("{}")
    ce._record_plan_rule(_run_dir(project))


def fake_recommend(seen, *, fail=None):
    def recommend(run_dir, *, allow_i_max=False, max_sims=400, should_stop=None, progress=None):
        seen.append({"run_dir": run_dir, "allow_i_max": allow_i_max})
        if fail:
            raise ce.ContractError(fail)
        (run_dir / ce.cs.GFM_SETTINGS_JSON).write_text(json.dumps(REC))
        return REC
    return recommend


def test_without_a_recommendation_it_is_not_run(hub):  # noqa: F811
    _db, _user, project = hub
    out = cit.get_settings(project)
    assert out["state"] == "not_run" and out["recommendation"] is None
    assert "Recommend" in out["reason"]


def test_it_needs_the_runs_frequency_check(hub, monkeypatch):  # noqa: F811
    _db, user, project = hub
    monkeypatch.setattr(cit, "recommend", lambda *a, **k: pytest.fail("never queued"))
    with pytest.raises(HTTPException) as exc:
        cit.enqueue_settings(project, user)
    assert exc.value.status_code == 422 and "frequency check" in exc.value.detail
    assert sq.solve_queue.list_jobs() == []


def test_the_recommendation_is_a_campus_job_and_reads_back(hub, monkeypatch):  # noqa: F811
    _db, user, project = hub
    _frequency_checked(project)
    seen = []
    monkeypatch.setattr(cit, "recommend", fake_recommend(seen))
    job = cit.enqueue_settings(project, user, allow_i_max=True)
    assert job["kind"] == sq.KIND_CAMPUS
    assert _wait(lambda: _job(job["id"])["status"] == "completed"), _job(job["id"])
    (call,) = seen
    assert call["allow_i_max"] is True
    assert str(call["run_dir"]) == str(_run_dir(project))
    state = ce.run_job_state(project)
    assert state["stage"] == cit.STAGE and state["stage_done"] == state["stage_total"]
    out = cit.get_settings(project)
    assert out["state"] == "ready" and out["recommendation"] == REC
    assert out["recommendation"]["label"] == "heuristic screening"


def test_a_newer_frequency_check_makes_it_stale(hub, monkeypatch):  # noqa: F811
    _db, _user, project = hub
    _frequency_checked(project)
    run = _run_dir(project)
    (run / ce.cs.GFM_SETTINGS_JSON).write_text(json.dumps(REC))
    later = time.time() + 5
    os.utime(run / ce.cs.FREQ_EVENTS_CSV, (later, later))
    out = cit.get_settings(project)
    assert out["state"] == "stale" and out["recommendation"] == REC
    assert "campus run" in out["reason"]


def test_a_campus_run_stale_against_its_inputs_makes_it_stale(hub, monkeypatch):  # noqa: F811
    """#303 review: a campus file, network or library changed since the run
    (``ce._stale``) makes the recommendation stale too, without a rerun."""
    _db, _user, project = hub
    _frequency_checked(project)
    (_run_dir(project) / ce.cs.GFM_SETTINGS_JSON).write_text(json.dumps(REC))
    later = time.time() + 5
    os.utime(_run_dir(project) / ce.cs.GFM_SETTINGS_JSON, (later, later))
    assert cit.get_settings(project)["state"] == "ready"
    monkeypatch.setattr(ce, "_stale", lambda p, d: True)
    out = cit.get_settings(project)
    assert out["state"] == "stale" and "campus file" in out["reason"]


def test_an_unreadable_recommendation_is_stale_not_a_500(hub):  # noqa: F811
    _db, _user, project = hub
    _frequency_checked(project)
    (_run_dir(project) / ce.cs.GFM_SETTINGS_JSON).write_text('{"label": "heuri')
    out = cit.get_settings(project)
    assert out["state"] == "stale" and out["recommendation"] is None
    assert "could not be read" in out["reason"]


def test_a_collapse_on_disk_reads_back_as_null_not_a_500(hub):  # noqa: F811
    """Guided smoke 2026-10-16 (H2 hub): a recommendation written before
    gridspine wrote strict JSON holds ``Infinity`` (a collapse); it reads back
    with null there, so the route can answer it."""
    _db, _user, project = hub
    _frequency_checked(project)
    rec = {**REC, "capacity": [{**REC["capacity"][0], "delta": float("inf"), "feasible": False}],
           "comparison": [{"unit": "bess_new_2030", "model": "gfm_droop", "worst_rocof_hz_per_s": float("inf"),
                           "worst_nadir_hz": float("-inf"), "worst_rocof0_hz_per_s": 0.4, "ok": False,
                           "note": None}]}
    text = json.dumps(rec)
    assert "Infinity" in text
    (_run_dir(project) / ce.cs.GFM_SETTINGS_JSON).write_text(text)
    got = cit.get_settings(project)["recommendation"]
    json.dumps(got, allow_nan=False)
    assert got["capacity"][0]["delta"] is None
    assert got["comparison"][0]["worst_rocof_hz_per_s"] is None and got["comparison"][0]["worst_nadir_hz"] is None


#: The live H2 hub run's recommendation as gridspine wrote it before the fix
#: (Guided smoke 2026-10-16; master 622149df, k=3), trimmed to three
#: collapsing cases, two passing ones and their capacity rows: ``Infinity``
#: in capacity[].delta and comparison[].worst_rocof_hz_per_s / worst_nadir_hz.
H2_PRE_FIX = Path(__file__).parent / "fixtures" / "gfm_settings_h2_collapse_pre_fix.json"


def test_the_live_h2_collapse_reads_back_renders_and_answers_200(hub):  # noqa: F811
    from starlette.responses import JSONResponse

    from services.reports import chapters

    _db, _user, project = hub
    _frequency_checked(project)
    text = H2_PRE_FIX.read_text()
    assert "Infinity" in text
    (_run_dir(project) / ce.cs.GFM_SETTINGS_JSON).write_text(text)
    later = time.time() + 5
    os.utime(_run_dir(project) / ce.cs.GFM_SETTINGS_JSON, (later, later))
    got = cit.get_settings(project)
    rec = got["recommendation"]
    assert rec["status"] == "not_achievable"
    # what routers/campus_electrical.get_gfm_settings answers: it rendered a 500 before
    body = json.loads(JSONResponse(content=got).body, parse_constant=lambda c: pytest.fail(c))
    assert body["recommendation"]["capacity"][0]["delta"] is None
    assert {c["worst_nadir_hz"] for c in body["recommendation"]["comparison"]} == {None}
    # the report reads the same get_settings (routers/reports.py) and names the collapse
    tables = chapters.island_tables(chapters.island_payload({"gfm": got}), "island")
    rows = tables["island_gfm_capacity"].rows
    assert rows and all("needs a former" in r[2] and "+" not in r[2] for r in rows)
    assert all("frequency collapse" in r[3] for r in rows)


def test_no_job_while_the_cuts_are_being_applied(hub, monkeypatch):  # noqa: F811
    """#303 review: the cuts' trials rerun the campus study outside the queue,
    replacing the frequency check the search would read."""
    from services import campus_island_cuts as cic

    _db, user, project = hub
    _frequency_checked(project)
    monkeypatch.setattr(cic, "_running", lambda record: True)
    with pytest.raises(HTTPException) as exc:
        cit.enqueue_settings(project, user)
    assert exc.value.status_code == 409 and "frequency cuts" in exc.value.detail
    assert sq.solve_queue.list_jobs() == []


def test_an_abort_mid_search_stops_it_and_writes_nothing(hub, monkeypatch):  # noqa: F811
    """#303 review: the abort reaches the search (asked before every
    simulation); the job reads aborted and there is no recommendation."""
    import threading

    from gridspine.static.gfm_tuning import SearchStopped

    _db, user, project = hub
    _frequency_checked(project)
    started, sims = threading.Event(), []

    def searching(run_dir, *, allow_i_max=False, max_sims=400, should_stop=None, progress=None):
        started.set()
        for _ in range(max_sims):
            if should_stop():
                raise SearchStopped("stopped")
            sims.append(1)
            time.sleep(0.01)
        (run_dir / ce.cs.GFM_SETTINGS_JSON).write_text(json.dumps(REC))
    monkeypatch.setattr(cit, "recommend", searching)
    job = cit.enqueue_settings(project, user)
    assert started.wait(10)
    sq.solve_queue.abort(uuid.UUID(job["id"]))
    assert _wait(lambda: _job(job["id"])["status"] == "aborted"), _job(job["id"])
    assert len(sims) < cit.MAX_SIMS
    assert cit.get_settings(project)["state"] == "not_run"


def test_a_campus_rerun_drops_an_old_recommendation():
    assert ce.cs.GFM_SETTINGS_JSON in ce._island_hours_files()


def test_a_second_job_while_one_is_queued_is_a_409(hub, monkeypatch):  # noqa: F811
    import threading

    _db, user, project = hub
    _frequency_checked(project)
    gate = threading.Event()

    def slow(run_dir, **kw):
        gate.wait(5)
        return fake_recommend([])(run_dir, **kw)
    monkeypatch.setattr(cit, "recommend", slow)
    first = cit.enqueue_settings(project, user)
    with pytest.raises(HTTPException) as exc:
        cit.enqueue_settings(project, user)
    assert exc.value.status_code == 409
    gate.set()
    assert _wait(lambda: _job(first["id"])["status"] == "completed")


def test_a_failing_recommendation_is_a_failed_job_with_its_reason(hub, monkeypatch):  # noqa: F811
    _db, user, project = hub
    _frequency_checked(project)
    monkeypatch.setattr(cit, "recommend", fake_recommend([], fail="the run has no island units"))
    job = cit.enqueue_settings(project, user)
    assert _wait(lambda: _job(job["id"])["status"] == "failed")
    assert "the run has no island units" in _job(job["id"])["error"]
    assert cit.get_settings(project)["state"] == "not_run"


def test_the_campus_run_itself_is_unchanged(hub, monkeypatch):  # noqa: F811
    """A campus job without the action is the run, as before."""
    _db, user, project = hub
    seen = []
    monkeypatch.setattr(cit, "recommend", lambda *a, **k: pytest.fail("not a GFM job"))
    monkeypatch.setattr(ce, "run", lambda p, s, **kw: seen.append(s) or {})
    job = ce.enqueue_run(project, {}, user)
    assert _wait(lambda: _job(job["id"])["status"] == "completed")
    assert len(seen) == 1 and "action" not in seen[0]
    assert uuid.UUID(job["id"])


# ── the routes ──────────────────────────────────────────────────────────────


from db.models import Project  # noqa: E402
from tests.test_campus_island_service import hub as router_hub  # noqa: E402,F401
from tests.test_worksheet_foreign_lock import _is_lock_refusal, same_org_other_user  # noqa: E402,F401

_BASE = "/api/campus-electrical/Router Hub/island/gfm-settings"


def test_the_read_route_answers_the_settings(client, router_hub, monkeypatch):  # noqa: F811
    calls = []
    monkeypatch.setattr(cit, "get_settings", lambda *a, **kw: calls.append((a, kw)) or {"ok": 1})
    resp = client.get(_BASE)
    assert resp.status_code == 200 and resp.json() == {"ok": 1}
    (args, kw), = calls
    assert isinstance(args[0], Project) and args[0].name == "Router Hub" and kw == {}


@pytest.mark.parametrize("body, allow", [(None, False), ({"allow_i_max": True}, True)])
def test_the_start_route_queues_the_job(client, router_hub, seeded_identity, monkeypatch,  # noqa: F811
                                        body, allow):
    calls = []
    monkeypatch.setattr(cit, "enqueue_settings", lambda *a, **kw: calls.append((a, kw)) or {"id": "j"})
    resp = client.post(_BASE, json=body) if body is not None else client.post(_BASE)
    assert resp.status_code == 202, resp.text
    assert resp.json() == {"id": "j"}
    (args, kw), = calls
    assert isinstance(args[0], Project) and args[1].id == seeded_identity["user_id"]
    assert kw == {"allow_i_max": allow}


def test_the_start_is_refused_under_another_users_lock_and_the_read_is_not(
        client, router_hub, same_org_other_user, monkeypatch):  # noqa: F811
    monkeypatch.setattr(cit, "get_settings", lambda *a, **kw: {"ok": True})
    monkeypatch.setattr(cit, "enqueue_settings", lambda *a, **kw: {"ok": True})
    assert client.post("/api/projects/Router Hub/lock").status_code == 200
    assert _is_lock_refusal(same_org_other_user.post(_BASE))
    assert same_org_other_user.get(_BASE).status_code == 200


# ── UX review N7: does the hub solve read island rows? ───────────────────────


def _set_island_constraints(project, on):
    from services import project_registry
    (project_registry.project_dir(project) / "solver_config.json").write_text(
        json.dumps({"island_constraints": on}))


def test_the_state_says_whether_the_hubs_island_rows_are_on_now_in_every_state(hub, monkeypatch):  # noqa: F811
    """"Not achievable: capacity is needed" means nothing to a user who does not know the hub solve
    ignores island constraints. The flag is read from the solver settings as they are now (the
    gatekeeper: it says "now", not "when the hub was last solved") and sits in every state."""
    _db, _user, project = hub
    _set_island_constraints(project, False)
    assert cit.get_settings(project)["island_rows_now"] is False            # not_run
    _set_island_constraints(project, True)
    assert cit.get_settings(project)["island_rows_now"] is True

    _frequency_checked(project)
    (_run_dir(project) / ce.cs.GFM_SETTINGS_JSON).write_text(json.dumps(REC))
    ready = cit.get_settings(project)
    assert ready["state"] in ("ready", "stale") and ready["island_rows_now"] is True
    _set_island_constraints(project, False)
    assert cit.get_settings(project)["island_rows_now"] is False


def test_a_missing_solver_config_means_the_rows_are_off(hub):  # noqa: F811
    _db, _user, project = hub
    from services import project_registry
    _set_island_constraints(project, True)
    (project_registry.project_dir(project) / "solver_config.json").unlink()
    assert cit.get_settings(project)["island_rows_now"] is False


def test_a_stale_state_carries_the_flag_too(hub):  # noqa: F811
    _db, _user, project = hub
    (_run_dir(project) / ce.cs.GFM_SETTINGS_JSON).write_text(json.dumps(REC))
    time.sleep(0.02)
    _frequency_checked(project)                      # the run's check is newer than the recommendation
    _set_island_constraints(project, True)
    out = cit.get_settings(project)
    assert out["state"] == "stale" and out["island_rows_now"] is True


NO_FLOW = [{"why": "the island load flow does not hold: overload: T1", "hours": 71, "first": [2030, 3]},
           {"why": "GEN1 has no result", "hours": 1, "first": [2030, 9]}]
WHY = ("71 hours were not checked because the island load flow does not hold (overload: T1), first at hour 3 of 2030. "
       "1 hour was not checked because GEN1 has no result, at hour 9 of 2030. Fix the island load flow first, then run the campus study again.")


@pytest.mark.parametrize("status, checked, total, words", [
    ("unchanged", 96, 168, "at the 96 of 168 hours that could be checked"),
    ("recommended", 96, 168, "at the 96 of 168 hours that could be checked"),
    ("unchanged", 0, 168, "at the 0 of 168 hours that could be checked"),
    ("unchanged", 168, 168, ""),
    ("not_achievable", 96, 168, ""),
    ("incomplete", 96, 168, "")])
def test_a_pass_says_at_which_hours_it_holds(hub, status, checked, total, words):  # noqa: F811
    _db, _user, project = hub
    _frequency_checked(project)
    (_run_dir(project) / ce.cs.GFM_SETTINGS_JSON).write_text(json.dumps(
        {**REC, "status": status, "hours_checked": checked, "hours_total": total, "not_checked": NO_FLOW}))
    got = cit.get_settings(project)["recommendation"]
    assert got.get("hours_limit", "") == words
    assert got.get("hours_why", "") == (WHY if words else "")


@pytest.mark.parametrize("hours", [
    {}, {"hours_checked": 168}, {"hours_checked": True, "hours_total": True}, {"hours_checked": 0, "hours_total": 0},
    {"hours_checked": 169, "hours_total": 168}, {"hours_checked": "168", "hours_total": "168"}])
def test_a_pass_without_a_readable_count_never_reads_as_every_hour(hours):
    assert "was not recorded" in cit.hours_limit({"status": "unchanged", **hours})


@pytest.mark.parametrize("reasons", [None, [], "x", [{}], [{"why": "w", "hours": 2, "first": []}]])
def test_a_missing_or_odd_reason_is_said_to_be_missing(reasons):
    words = cit.hours_why({"status": "recommended", "hours_checked": 1, "hours_total": 3, "not_checked": reasons})
    assert words == "Why the other hours were not checked is not recorded."


def test_many_reasons_are_counted_not_listed():
    reasons = [{"why": f"w{i}", "hours": 2, "first": [2030, i]} for i in range(5)]
    words = cit.hours_why({"status": "unchanged", "hours_checked": 1, "hours_total": 11, "not_checked": reasons})
    assert "w2" in words and "w3" not in words and words.endswith(" 4 hours were not checked for other reasons.")


def test_a_reason_that_is_an_event_not_judged_reads_as_a_sentence():
    from services.campus_island_verdict import not_checked_words

    why = "E2 not checked: the frequency is not steady after 600 s"
    assert not_checked_words([{"why": why, "hours": 1, "first": [2030, 4]}]) == (
        "1 hour was not checked because load step (E2) could not be judged (the frequency is not steady after 600 s), "
        "at hour 4 of 2030.")


@pytest.mark.parametrize("why", ["the energy stored in BESS1 is not known",
                                 "E2 not checked: battery BESS1: its stored energy is not known"])
def test_an_unknown_stored_energy_says_where_it_comes_from(why):
    from services.campus_island_verdict import not_checked_words

    words = not_checked_words([{"why": why, "hours": 1, "first": [2030, 4]}])
    assert words.endswith("The stored energy comes from the solved hub: check that the battery is part of the hub, "
                          "then solve the hub and run the campus study again.")
    assert "Fix the island load flow" not in words


def test_a_next_step_is_named_for_a_reason_that_is_only_counted_too():
    reasons = [{"why": f"w{i}", "hours": 9 - i, "first": [2030, i]} for i in range(3)] + [{**NO_FLOW[0], "hours": 1}]
    words = cit.hours_why({"status": "unchanged", "hours_checked": 1, "hours_total": 26, "not_checked": reasons})
    assert "overload" not in words and words.count("Fix the island load flow first") == 1


def test_the_next_step_knows_gridspines_words():
    from gridspine.static import frequency as F
    from services.campus_island_verdict import NEXT_STEPS

    assert NEXT_STEPS[0][0].fullmatch(F.NOT_VIABLE_CLOSED)


def test_a_search_with_nothing_to_check_says_why():
    assert cit.hours_why({"status": cit.NOTHING_CHECKED, "not_checked": NO_FLOW}) == WHY
    assert cit.hours_why({"status": cit.NOTHING_CHECKED}) == ""


def test_the_apply_card_and_the_workbook_say_which_hours_were_not_checked(hub, monkeypatch):  # noqa: F811
    from services.results_workbook import views_grid

    _db, _user, project = hub
    _frequency_checked(project)
    (_run_dir(project) / ce.cs.GFM_SETTINGS_JSON).write_text(json.dumps(
        {**REC, "status": "recommended", "hours_checked": 96, "hours_total": 168, "not_checked": NO_FLOW}))
    said = "at the 96 of 168 hours that could be checked."
    monkeypatch.setattr(cit, "_plan_apply", lambda p: {      # the changes themselves are tested with the apply
        "rec": cit.get_settings(p)["recommendation"], "rec_path": _run_dir(p) / ce.cs.GFM_SETTINGS_JSON, "changes": []})
    notes = [r["note"] for r in cit.card_rows(project) if r["role"] == "note"]
    assert f"These settings pass {said} {WHY}" in notes

    class Run:
        name = "R"

    view = views_grid._grid_forming(Run, project)
    assert f"R: these settings pass {said}" in view.notes and f"R: {WHY}" in view.notes


def test_the_report_and_the_refusal_say_where_a_pass_holds(hub):  # noqa: F811
    from services.reports import chapters

    _db, _user, project = hub
    _frequency_checked(project)
    (_run_dir(project) / ce.cs.GFM_SETTINGS_JSON).write_text(json.dumps(
        {**REC, "status": "unchanged", "hours_checked": 96, "hours_total": 168}))
    said = "pass with margin at the 96 of 168 hours that could be checked"
    payload = chapters.island_payload({"gfm": cit.get_settings(project)})
    assert any("pass with margin in every event this search covers at the 96 of 168 hours that could be checked" in line
               for line in chapters.island_disclosures(payload))
    with pytest.raises(HTTPException) as refused:
        cit.apply_settings(project)
    assert said in refused.value.detail


LEFT_OUT = [{"event": "E4", "hours": 3, "of": 24, "first": [2030, 0], "why": "transition nadir 49.17 Hz against 49.9 Hz"},
            {"event": "island", "hours": 1, "of": 24, "first": [2030, 9], "why": "the running units cannot form the island"}]


@pytest.mark.parametrize("stored", ["nothing_checked", "unchanged"])
def test_a_search_that_checked_nothing_is_no_pass_anywhere(hub, stored):  # noqa: F811
    """E8-20; "unchanged" without a case is how a run from before reads."""
    from services.reports import chapters

    _db, _user, project = hub
    _frequency_checked(project)
    (_run_dir(project) / ce.cs.GFM_SETTINGS_JSON).write_text(json.dumps(
        {**REC, "status": stored, "achievable": True if stored == "unchanged" else None, "cases": [], "settings": {}, "simulations": 0, "hours_checked": 0, "hours_total": 168,
         "failing_left_out": LEFT_OUT}))
    state = cit.get_settings(project)
    rec = state["recommendation"]
    assert rec["status"] == "nothing_checked" and rec["achievable"] is None and "hours_limit" not in rec
    assert rec["left_out"] == (
        "The start from a dead bus (E4) fails in 3 of 24 hours, first at hour 0 of 2030 (transition nadir 49.17 Hz "
        "against 49.9 Hz). The running units cannot form an island in 1 of 24 hours, first at hour 9 of 2030. "
        "This search does not cover them. Change the site's units or the campus file, then run the campus study again.")
    (line,) = [x for x in chapters.island_disclosures(chapters.island_payload({"gfm": state})) if "nothing was checked" in x]
    assert rec["left_out"] in line and "pass" not in line
    with pytest.raises(HTTPException) as refused:
        cit.apply_settings(project)
    assert refused.value.status_code == 422 and refused.value.detail.startswith("nothing was checked")


def test_a_pass_names_the_failing_events_it_does_not_cover(hub):  # noqa: F811
    _db, _user, project = hub
    _frequency_checked(project)
    path = _run_dir(project) / ce.cs.GFM_SETTINGS_JSON
    path.write_text(json.dumps({**REC, "failing_left_out": LEFT_OUT[:1]}))
    said = cit.get_settings(project)["recommendation"]["left_out"]
    assert "(E4) fails in 3 of 24 hours" in said and "This search does not cover it. Change" in said
    path.write_text(json.dumps({**REC, "failing_left_out": []}))
    assert "left_out" not in cit.get_settings(project)["recommendation"]


@pytest.mark.parametrize("status", ["recommended", "unchanged", "not_achievable", "incomplete"])
def test_an_older_result_says_that_it_does_not_know_what_fails_outside_it(hub, status):  # noqa: F811
    _db, _user, project = hub
    _frequency_checked(project)
    (_run_dir(project) / ce.cs.GFM_SETTINGS_JSON).write_text(json.dumps(
        {k: v for k, v in REC.items() if k != "failing_left_out"} | {"status": status}))
    assert cit.get_settings(project)["recommendation"]["left_out"] == cit.LEFT_OUT_UNKNOWN


def test_an_event_outside_the_search_that_is_not_judged_does_not_read_as_a_failure():
    row = {**LEFT_OUT[0], "why": "no result yet", "judged": False}
    assert cit.left_out({"failing_left_out": [row]}).startswith(
        "The start from a dead bus (E4) is not judged in 3 of 24 hours, first at hour 0 of 2030 (no result yet).")
