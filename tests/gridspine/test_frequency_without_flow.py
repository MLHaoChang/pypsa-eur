"""
An event that starts from the island load flow never passes where that flow does not hold.

With the tie closed and no viable island flow, E1, the energy a battery gives
after it and E6 run on the lossless import. That run can show a failure, never
a pass. Oracle: the same hour with its flow.
"""

import dataclasses
import json

import pandas as pd
import pytest
import yaml

from gridspine.drivers import campus_study as D
from gridspine.ingest.campus import build_campus
from gridspine.schema.island import ISLAND_HOURLY_CSV
from gridspine.static import frequency as F
from tests.gridspine.test_every_hour_judged import GOOD, closed_run, rows_
from tests.gridspine.test_frequency_events import ups_campus_spec, ups_rows

REASON = "did not settle"
SAID = f"{F.NOT_CHECKED}: {F.NOT_VIABLE_CLOSED}: {REASON}"
OTHER = rows_(load=10.5, pv=5.0, gen=5.0, bess=0.5)


def without_flow(monkeypatch):
    """The flow of the hour with a load of 10.5 MW does not hold."""
    real = F._island_start

    def start(campus, rows, *a, **k):
        i4, units = real(campus, rows, *a, **k)
        if rows["p_mw"].min() != -10.5:
            return i4, units
        return dataclasses.replace(i4, viable=False, reason=REASON), []

    monkeypatch.setattr(F, "_island_start", start)


def studied(run, table=D.FREQ_EVENTS_CSV):
    df = pd.read_csv(run / table)
    if "i_max_pu" in df:
        df = df[df["i_max_pu"].isna()]
    return df.set_index("hour")


def test_a_pass_on_the_lossless_import_is_not_a_pass(tmp_path, monkeypatch):
    run = closed_run(tmp_path / "run", [GOOD, OTHER, GOOD])
    D.island_frequency_campus(run)
    held = studied(run).loc[1]
    held = held[held["event"] == "E1"].iloc[0]
    assert F.passed(held["ok"])  # the oracle: with its flow the hour holds

    without_flow(monkeypatch)
    s = D.island_frequency_campus(run)
    e1 = studied(run).loc[1]
    assert e1["event"] == "E1" and pd.isna(e1["ok"]) and e1["binding"] == SAID
    assert pd.notna(e1["nadir_hz"])  # its figures stay to be read
    stored = studied(run, D.FREQ_BRIDGE_CSV)
    assert stored.loc[1, "note"] == SAID and pd.isna(stored.loc[0, "note"])
    stored = stored["ok"]
    assert F.passed(stored.loc[0]) and pd.isna(stored.loc[1])
    assert s["failing_hours"] == [] and s["bridge_failing_hours"] == []
    assert s["not_judged_hours"] == [[2030, 1, f"{F.NOT_VIABLE_CLOSED}: {REASON}"]]


def test_a_failure_on_the_lossless_import_keeps_its_figure_and_limit(tmp_path):
    beyond = rows_(load=60.0, pv=0.0, gen=0.0, bess=0.0)  # beyond every former
    run = closed_run(tmp_path / "run", [GOOD, beyond, GOOD])
    s = D.island_frequency_campus(run)
    assert list(pd.read_csv(run / D.FREQ_LOSSES_CSV)["i4_viable"]) == [
        True,
        False,
        True,
    ]
    e1 = studied(run).loc[1]
    assert e1["event"] == "E1" and F.failed(e1["ok"])
    assert F.NOT_CHECKED not in e1["binding"] and e1["worst"] > 0
    assert F.NOT_VIABLE_CLOSED in e1["note"]
    assert s["failing_hours"] == [[2030, 1]] and s["not_judged_hours"] == []


def test_a_planned_islanding_without_a_flow_is_not_a_pass(tmp_path, monkeypatch):
    run = closed_run(tmp_path / "run", [GOOD, OTHER, GOOD])
    spec = yaml.safe_load((run / D.CAMPUS_YAML).read_text())
    spec["campus"]["island"]["scenarios"] = ["planned"]
    (run / D.CAMPUS_YAML).write_text(yaml.safe_dump(spec, sort_keys=False))
    D.island_frequency_campus(run)
    assert studied(run)["ok"].map(F.passed).tolist() == [True] * 3

    without_flow(monkeypatch)
    s = D.island_frequency_campus(run)
    events = studied(run)
    assert set(events["event"]) == {"E6"}
    assert F.passed(events.loc[0, "ok"]) and pd.isna(events.loc[1, "ok"])
    assert events.loc[1, "binding"] == SAID
    planned = studied(run, D.FREQ_PLANNED_CSV)
    assert F.passed(planned.loc[0, "feasible"]) and pd.isna(planned.loc[1, "feasible"])
    assert planned.loc[1, "note"] == SAID
    assert s["failing_hours"] == s["planned_infeasible_hours"] == []
    assert s["not_judged_hours"] == [[2030, 1, f"{F.NOT_VIABLE_CLOSED}: {REASON}"]]


def test_with_the_tie_open_the_hour_still_fails(tmp_path, monkeypatch):
    run = closed_run(tmp_path / "run", [GOOD, OTHER, GOOD])
    pcc = pd.read_csv(run / D.PCC_CSV)
    pcc["tie_open"] = pcc["hour"] == 1
    pcc.to_csv(run / D.PCC_CSV, index=False)
    without_flow(monkeypatch)
    s = D.island_frequency_campus(run)
    rows = studied(run).loc[1].set_index("event")
    assert rows.loc["E1", "binding"] == F.TIE_OPEN_NA
    assert rows.loc[["E2", "E3"], "ok"].map(F.failed).all()
    assert s["failing_hours"] == [[2030, 1]] and s["not_judged_hours"] == []


def test_a_row_that_is_not_checked_already_keeps_its_own_reason():
    row = {"ok": None, "binding": f"{F.NOT_CHECKED}: x", "note": ""}
    assert F._without_flow(dict(row), REASON) == row


def test_a_failure_keeps_the_note_it_has():
    row = {"ok": False, "binding": "RoCoF", "note": "first"}
    out = F._without_flow(dict(row), REASON)
    assert (out["ok"], out["binding"]) == (False, "RoCoF")
    assert out["note"].startswith("first; ") and out["note"].endswith(REASON)


def test_a_study_that_let_such_an_hour_pass_is_out_of_date(tmp_path):
    s = D.island_frequency_campus(closed_run(tmp_path / "run", [GOOD] * 3))
    assert not F.out_of_date(s)
    key = next(k for k, v in s.items() if v == F.EVENT_RULE)
    assert F.out_of_date({**s, key: "settled-event-with-ups-and-battery-energy-4"})


def test_the_settings_search_gives_the_reason_of_an_hour_it_did_not_check(
    tmp_path, monkeypatch
):
    without_flow(monkeypatch)
    run = closed_run(tmp_path / "run", [GOOD, OTHER, GOOD])
    s = D.island_frequency_campus(run)
    out = D.gfm_settings_campus(run)
    assert (out["hours_checked"], out["hours_total"]) == (2, 3)
    ((period, hour, why),) = s["not_judged_hours"]  # the one source of the reason
    assert out["not_checked"] == [{"why": why, "hours": 1, "first": [period, hour]}]
    assert f"1 of 3 hours: not checked, {why}" in out["excluded"]
    assert not any(D.NO_START_EVENTS in x for x in out["excluded"])


def test_the_hours_by_reason_most_hours_first():
    hours = {(2030, h) for h in range(5)}
    why = {(2030, 1): "a", (2030, 2): "b", (2030, 3): "b", (2030, 9): "c"}
    assert D._by_reason(hours, why) == [
        {"why": D.NO_START_EVENTS, "hours": 2, "first": [2030, 0]},
        {"why": "b", "hours": 2, "first": [2030, 2]},
        {"why": "a", "hours": 1, "first": [2030, 1]},
    ]
    assert D._by_reason((), why) == []


def test_an_hour_that_fails_keeps_the_reason_of_what_was_not_judged(
    tmp_path, monkeypatch
):
    """It fails by its load step; what its opening does is not known."""
    real, why = F.campus_frequency_study, "the energy stored in BESS1 is not known"

    def study(*a, **k):
        s = real(*a, **k)
        at = s.events["hour"] == 0
        s.events.loc[at & (s.events["event"] == "E2"), "ok"] = False
        first = at & (s.events["event"] == "E1")
        s.events["ok"] = s.events["ok"].astype(object)
        s.events.loc[first, ["ok", "binding"]] = [None, f"{F.NOT_CHECKED}: {why}"]
        return s

    monkeypatch.setattr(F, "campus_frequency_study", study)
    run = closed_run(tmp_path / "run", [GOOD, GOOD, GOOD])
    s = D.island_frequency_campus(run)
    assert s["failing_hours"] == [[2030, 0]] and s["not_judged_hours"] == []
    assert s["partly_judged_hours"] == [[2030, 0, f"E1 {F.NOT_CHECKED}: {why}"]]
    D.cuts_campus(run)
    summary = json.loads((run / D.FREQ_CUTS_SUMMARY_JSON).read_text())
    assert summary["hours_complete"] == 2
    assert summary["not_checked"] == [
        {"why": f"E1 {F.NOT_CHECKED}: {why}", "hours": 1, "first": [2030, 0]}
    ]


@pytest.mark.parametrize("e_mwh, held", [(2.0, None), (1e-6, False)])
def test_a_ups_in_the_opening_without_a_flow_is_not_judged(monkeypatch, e_mwh, held):
    """It runs empty or not on the import without losses: only the failure is one."""
    campus = build_campus(ups_campus_spec(scenarios=("seamless",)))
    campus.units.loc["UPS1", "e_mwh"] = e_mwh
    hourly = ups_rows().assign(period=2030, hour=0)

    def ups():
        table = F.campus_frequency_study(campus, hourly, [(2030, 0)]).ups
        return table[table["event"] == "E1"].iloc[0]

    before = ups()
    assert F.passed(before["autonomy_ok"]) == (held is None)
    real = F._island_start
    monkeypatch.setattr(
        F,
        "_island_start",
        lambda *a, **k: (
            dataclasses.replace(real(*a, **k)[0], viable=False, reason=REASON),
            [],
        ),
    )
    after = ups()
    if held is None:
        assert pd.isna(after["autonomy_ok"]) and after["note"] == SAID
    else:
        assert F.failed(after["autonomy_ok"]) and after["note"].startswith(
            "on the import without losses"
        )
    assert after["e_mwh"] == before["e_mwh"]


def test_a_failing_hour_without_a_flow_is_named_too(tmp_path):
    """It counts as judged, as it fails; its load step, unit trip and PV loss never ran."""
    beyond = rows_(load=60.0, pv=0.0, gen=0.0, bess=0.0)
    run = closed_run(tmp_path / "run", [GOOD, beyond, GOOD])
    s = D.island_frequency_campus(run)
    assert s["failing_hours"] == [[2030, 1]] and s["not_judged_hours"] == []
    assert [h[:2] for h in s["partly_judged_hours"]] == [[2030, 1]]
    reason = pd.read_csv(run / D.FREQ_LOSSES_CSV)["i4_reason"][1]
    named = [
        {
            "why": f"{F.NOT_VIABLE_CLOSED}: {reason}",
            "hours": 1,
            "first": [2030, 1],
        }
    ]
    D.cuts_campus(run)
    summary = json.loads((run / D.FREQ_CUTS_SUMMARY_JSON).read_text())
    assert summary == {"hours_total": 3, "hours_complete": 2, "not_checked": named}
    assert D.gfm_settings_campus(run)["not_checked"] == named


def test_the_cuts_name_the_hours_they_do_not_come_from(tmp_path, monkeypatch):
    run = closed_run(tmp_path / "run", [GOOD, OTHER, GOOD])
    D.island_frequency_campus(run)
    D.cuts_campus(run)
    path = run / D.FREQ_CUTS_SUMMARY_JSON
    assert json.loads(path.read_text()) == {
        "hours_total": 3,
        "hours_complete": 3,
        "not_checked": [],
    }

    without_flow(monkeypatch)
    s = D.island_frequency_campus(run)
    assert D.cuts_campus(run).empty
    ((period, hour, why),) = s["not_judged_hours"]
    assert json.loads(path.read_text()) == {
        "hours_total": 3,
        "hours_complete": 2,
        "not_checked": [{"why": why, "hours": 1, "first": [period, hour]}],
    }


def test_equal_hours_share_the_answer_and_another_hour_keeps_its_own(
    tmp_path, monkeypatch
):
    """The flow is part of the hour's own check, on the rows that say which hours are alike."""
    without_flow(monkeypatch)
    shared, real = [], F.judge_hours
    monkeypatch.setattr(
        F,
        "judge_hours",
        lambda hours, *a, alike=None, **k: (
            shared.append(dict(alike)) or real(hours, *a, alike=alike, **k)
        ),
    )
    run = closed_run(tmp_path / "run", [GOOD, OTHER, OTHER])
    # The island's own table is part of what makes hours alike, and the fixture gives its last hour another
    # step: here hour 2 has the step of hour 1.
    path = run / ISLAND_HOURLY_CSV
    island = pd.read_csv(path)
    island.assign(dp_up_mw=island["dp_up_mw"].iloc[1]).to_csv(path, index=False)
    s = D.island_frequency_campus(run)
    # the first pass over the hours (a second one runs the worst hours again): hour 2 is hour 1 again
    assert shared[0] == {
        (2030, 0): (2030, 0),
        (2030, 1): (2030, 1),
        (2030, 2): (2030, 1),
    }
    e1 = studied(run)
    e1 = e1[e1["event"] == "E1"]
    assert e1["ok"].map(F.passed).tolist() == [True, False, False]
    assert e1.loc[[1, 2], "binding"].tolist() == [SAID, SAID]
    assert [h for _, h, _ in s["not_judged_hours"]] == [1, 2]


def test_the_stored_energy_and_the_planned_islanding_say_why_in_their_note():
    said = f"on the import without losses, as {F.NOT_VIABLE_CLOSED}: {REASON}"
    assert F._without_flow({"ok": True}, REASON) == {"ok": None, "note": SAID}
    assert F._without_flow({"ok": False}, REASON) == {"ok": False, "note": said}
    row = {"feasible": False, "shortfall_mw": 2.0}
    assert F._without_flow(dict(row), REASON, "feasible") == {**row, "note": said}


def test_a_planned_islanding_with_the_tie_open_is_left_as_it_was(tmp_path, monkeypatch):
    run = closed_run(tmp_path / "run", [GOOD, OTHER, GOOD])
    spec = yaml.safe_load((run / D.CAMPUS_YAML).read_text())
    spec["campus"]["island"]["scenarios"] = ["planned"]
    (run / D.CAMPUS_YAML).write_text(yaml.safe_dump(spec, sort_keys=False))
    pcc = pd.read_csv(run / D.PCC_CSV)
    pcc["tie_open"] = pcc["hour"] == 1
    pcc.to_csv(run / D.PCC_CSV, index=False)
    without_flow(monkeypatch)
    s = D.island_frequency_campus(run)
    row = studied(run).loc[1]
    assert row["event"] == "E6" and F.passed(row["ok"]) and pd.isna(row["binding"])
    # the site is that island: the hour fails, whatever its events say
    assert s["failing_hours"] == [[2030, 1]] and s["not_judged_hours"] == []
