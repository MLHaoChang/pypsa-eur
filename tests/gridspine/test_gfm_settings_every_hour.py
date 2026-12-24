"""
The recommended settings hold at every hour, not only in the search's cases
(E3-09). Oracle: the events of the hours run by hand with the settings found.
"""

import dataclasses

import pandas as pd
import pytest

from gridspine.drivers import campus_study as D
from gridspine.static import frequency as F
from gridspine.static import gfm_tuning as T
from tests.gridspine.test_every_hour_judged import GOOD, UNSEEN, closed_run, run_of
from tests.gridspine.test_open_tie_running import rows_


@pytest.fixture
def run(tmp_path):
    out = run_of(tmp_path / "run", [GOOD, UNSEEN["E2"], GOOD, UNSEEN["E5"]])
    D.island_frequency_campus(out)
    return out


def only_the_first_cases(monkeypatch, n=1):
    """The search starts from fewer events, so that the check on every hour has something to find."""
    real = F.worst_events
    monkeypatch.setattr(F, "worst_events", lambda events: real(events).iloc[:n])


def searches(monkeypatch, change=None):
    """The cases of each search; ``change`` edits what it recommends."""
    seen, real = [], T.recommend_gfm_settings

    def search(cases, *a, **k):
        seen.append([c.key for c in cases])
        rec = real(cases, *a, **k)
        return change(rec) if change else rec

    monkeypatch.setattr(T, "recommend_gfm_settings", search)
    return seen


def test_an_event_outside_the_cases_that_fails_joins_them(run, monkeypatch):
    only_the_first_cases(monkeypatch)
    seen = searches(monkeypatch)
    out = D.gfm_settings_campus(run, max_sims=1500)
    assert len(seen) > 1 and set(seen[0]) < set(seen[1])
    assert out["events_checked"] > 0
    assert out["status"] == "not_achievable"  # one hour here no setting repairs


def test_an_answer_covers_every_event_as_a_case_or_in_the_last_check(run, monkeypatch):
    only_the_first_cases(monkeypatch)
    seen = searches(
        monkeypatch,
        lambda rec: dataclasses.replace(rec, achievable=True, status="recommended"),
    )
    real, checks = D._settings_hold, []

    def hold(c, item):
        checks.append((len(seen), real(c, item)[0]))
        return real(c, item)

    monkeypatch.setattr(D, "_settings_hold", hold)
    out = D.gfm_settings_campus(run, max_sims=1500)
    last = [ok for search, ok in checks if search == len(seen)]
    assert len(seen) > 1 and all(last)
    assert len(last) + len(seen[-1]) == out["events"]
    assert out["events_checked"] == len(checks)
    assert (out["achievable"], out["status"]) == (True, "recommended")
    assert len(seen) == len(
        {search for search, _ok in checks}
    )  # no search after the one that holds


@pytest.mark.parametrize("cap", ["max_checks", "max_sims"])
def test_a_spent_budget_is_incomplete_never_an_answer(run, monkeypatch, cap):
    only_the_first_cases(monkeypatch)
    searches(
        monkeypatch,
        lambda rec: dataclasses.replace(
            rec, achievable=True, status="unchanged", simulations=3
        ),
    )
    out = D.gfm_settings_campus(run, **{cap: 1 if cap == "max_checks" else 4})
    assert out["achievable"] is None and out["status"] == "incomplete"
    assert any("incomplete" in note and "cap" in note for note in out["notes"])


def test_the_check_gives_the_same_answer_with_workers(run, monkeypatch):
    one = D.gfm_settings_campus(run, max_sims=300)
    two = D.gfm_settings_campus(run, max_sims=300, workers=2)
    assert one == two


def test_a_stop_during_the_check_writes_nothing(run, monkeypatch):
    only_the_first_cases(monkeypatch)
    searches(
        monkeypatch,
        lambda rec: dataclasses.replace(rec, achievable=True, status="unchanged"),
    )
    asked = []
    from gridspine.static import parallel

    real = parallel.ordered_map
    monkeypatch.setattr(
        parallel,
        "ordered_map",
        lambda *a, **k: real(
            *a, **{**k, "should_stop": lambda: asked.append(1) or True}
        ),
    )
    with pytest.raises(T.SearchStopped):
        D.gfm_settings_campus(run, max_sims=300)
    assert asked and not (run / D.GFM_SETTINGS_JSON).exists()


def test_the_check_reads_the_settings_the_search_chose(run):
    """One event by hand: the check's word is the engine's own on units with those settings."""
    events = pd.read_csv(run / D.FREQ_EVENTS_CSV)
    row = events[(events["event"] == "E2") & events["i_max_pu"].isna()].iloc[0]
    campus = D.load_run_campus(run)
    hourly, _ = D.campus_tables(run)
    iu = D._island_tables(run)[0]
    limits, req = F._limits(campus)
    limits = T.shrunk(
        limits, 0.95, 50.0
    )  # so tight that every event exceeds one, by how much shows the settings
    eq, window = F.equipment(campus, 50.0), req["values"]["rocof_window_ms"]
    tie_open = {(2030, h) for h in range(4)}
    c = D._settings_context(
        campus, hourly, iu, tie_open, 50.0, limits, eq, window, T.GFM_BOUNDS
    )
    units, go, (_, t_end) = F._event_run(
        campus, hourly, iu, row, {}, (1e-3, 20.0), (5e-3, 10.0), tie_open=tie_open
    )
    found = []
    for chosen in (None, {"d": 1.0, "h": 9.0, "i_max_pu": None}):
        us = units if chosen is None else T.apply(units, 1.0, 9.0)
        by_hand = F.judge(F.metrics(go(us, t_end), window), limits, 50.0, eq)
        assert D._settings_hold(c, (row, chosen)) == (by_hand.ok, by_hand.worst)
        found.append(by_hand.worst)
    assert found[0] != found[1]  # else the check could leave the settings out unseen


def test_an_event_whose_island_does_not_form_is_no_fault_of_the_settings(monkeypatch):
    monkeypatch.setattr(F, "_event_run", lambda *a, **k: None)
    c = D._settings_context(*[None] * 9)
    assert D._settings_hold(c, (None, None)) == (True, 0.0)


@pytest.mark.parametrize("ok", [True, False, None])
def test_an_event_not_judged_to_its_end_speaks_against_the_settings(monkeypatch, ok):
    keys = "campus hourly iu ctx f0 tie_open window limits eq bounds".split()
    monkeypatch.setattr(
        F, "_event_run", lambda *a, **k: ([], lambda *a: None, (0.0, 1.0))
    )
    monkeypatch.setattr(F, "metrics", lambda *a: None)
    monkeypatch.setattr(F, "_judged", lambda *a: (ok, "", 0.4))
    held = D._settings_hold(dict.fromkeys(keys), (None, None))
    assert held == (ok is True, 0.4)


def test_settings_that_cannot_work_for_the_worst_events_are_not_checked_further(
    run, monkeypatch
):
    only_the_first_cases(monkeypatch)
    searches(
        monkeypatch,
        lambda rec: dataclasses.replace(rec, achievable=False, status="not_achievable"),
    )
    out = D.gfm_settings_campus(run, max_sims=300)
    assert out["status"] == "not_achievable" and out["events_checked"] == 0


@pytest.fixture
def three_hours(tmp_path):
    out = run_of(tmp_path / "run", [GOOD, GOOD, GOOD])
    D.island_frequency_campus(out)
    return out


def test_hours_without_an_island_flow_are_not_counted_as_checked(tmp_path, monkeypatch):
    out = closed_run(
        tmp_path / "run", [GOOD, rows_(load=10.5, pv=5.0, gen=5.0, bess=0.5), GOOD]
    )
    real = F._island_start

    def start(campus, rows, *a, **k):
        i4, units = real(campus, rows, *a, **k)
        if rows["p_mw"].min() != -10.5:
            return i4, units
        return dataclasses.replace(i4, viable=False, reason="did not settle"), []

    monkeypatch.setattr(F, "_island_start", start)
    D.island_frequency_campus(out)
    rec = D.gfm_settings_campus(out)
    assert (rec["hours_checked"], rec["hours_total"]) == (2, 3)
    assert any("1 of 3 hours: not checked" in line for line in rec["excluded"])


def test_every_hour_with_its_events_counts_as_checked(three_hours):
    rec = D.gfm_settings_campus(three_hours)
    assert (rec["hours_checked"], rec["hours_total"]) == (3, 3)


def test_an_hour_whose_units_cannot_form_the_island_is_not_checked(three_hours):
    run = three_hours
    events = pd.read_csv(run / D.FREQ_EVENTS_CSV)
    lost = (events["hour"] == 2) & (events["event"] == "E3")
    assert lost.any()
    events["binding"] = events["binding"].astype(object).where(~lost, F.NOT_VIABLE)
    events.to_csv(run / D.FREQ_EVENTS_CSV, index=False)
    rec = D.gfm_settings_campus(run)
    assert (rec["hours_checked"], rec["hours_total"]) == (2, 3)


def test_events_of_an_hour_without_an_island_are_left_out_of_the_check(
    three_hours, monkeypatch
):
    events = pd.read_csv(three_hours / D.FREQ_EVENTS_CSV)
    lost = (events["hour"] == 2) & (events["event"] == "E3")
    events["binding"] = events["binding"].astype(object).where(~lost, F.NOT_VIABLE)
    events.to_csv(three_hours / D.FREQ_EVENTS_CSV, index=False)
    given, real = [], F.event_keys
    monkeypatch.setattr(
        F, "event_keys", lambda rows, *a: given.extend(rows) or real(rows, *a)
    )
    D.gfm_settings_campus(three_hours)
    assert lost.any() and given
    assert not [r for r in given if (r["hour"], r["event"]) == (2, "E3")]


def test_the_check_on_every_hour_keeps_the_margin(run, monkeypatch):
    only_the_first_cases(monkeypatch)
    real, seen = D._settings_context, []

    def context(*a):
        seen.append(a[5])
        return real(*a)

    monkeypatch.setattr(D, "_settings_context", context)
    D.gfm_settings_campus(run, max_sims=300, margin=0.2)
    limits, _ = F._limits(D.load_run_campus(run))
    assert seen and all(x == T.shrunk(limits, 0.2, 50.0) for x in seen)
    assert T.shrunk(limits, 0.2, 50.0) != limits


def test_the_same_event_at_another_dispatch_is_another_event():
    rows = [
        pd.Series({"period": 2030, "hour": h, "event": "E2", "dp_mw": -1.0})
        for h in range(3)
    ]
    dispatch = pd.DataFrame(
        {"period": 2030, "hour": [0, 1, 2], "unit_id": "GEN1", "p_mw": [5.0, 5.0, 2.0]}
    )
    a, b, c = F.event_keys(rows, [dispatch], frozenset())
    assert a == b != c


def test_an_events_key_holds_the_islands_own_units_table(run, monkeypatch):
    """The UPS and genset rows of an hour stand in a table of their own."""
    units = pd.DataFrame({"period": [2030], "hour": [0], "unit_id": ["UPS1"]})
    monkeypatch.setattr(D, "_island_tables", lambda _: (units, None))

    class Seen(Exception):
        pass

    def keys(rows, tables, *a):
        raise Seen([t is units for t in tables])

    monkeypatch.setattr(F, "event_keys", keys)
    with pytest.raises(Seen) as seen:
        D.gfm_settings_campus(run)
    assert seen.value.args[0] == [False, True]
