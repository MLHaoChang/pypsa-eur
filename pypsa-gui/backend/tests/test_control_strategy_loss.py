# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
# ruff: noqa: F811
"""E8-41: the control strategy says what the island check found for the loss that separates the site,
and keeps the values from before an apply (``services/control_strategy_loss.py``)."""

import json

import pandas as pd
import pytest
from fastapi import HTTPException

from gridspine.static.separation import Separation
from services import campus_electrical_service as ce
from services import campus_island_verdict as civ
from services import control_strategy as cst
from services import control_strategy_loss as csl
from services.solver import held_reserves
from tests.test_campus_island_cuts_e2e import user_and_db  # noqa: F401
from tests.test_control_strategy_service import (  # noqa: F401 - fixtures
    _campus,
    _installed,
    _manifest,
    _no_campus_run,
    _run_rows,
    _uid,
    gfl_hub,
    hub,
)

T = "GRID-MV-1"


def _found(fails=(), gaps=(), unjudged=(), results=3):
    return civ.Judgement(set(fails), [], list(gaps), list(unjudged), [], results, [])


FAIL, PASS = {(1, 0, "seamless", "E1")}, _found()


@pytest.fixture
def check(tmp_path, monkeypatch):
    """``check(...)``: the verdict on a run folder with the given island check."""

    def of(
        found=PASS,
        scenarios=("seamless",),
        lost=(Separation((), ()),),
        tie=(False, False),
    ):
        run = tmp_path
        (run / ce.cs.FREQ_SUMMARY_JSON).write_text(
            json.dumps({"scenarios": list(scenarios), "island_hours": [[1, 0]]})
        )
        (run / held_reserves.RUN_FILE).write_text(
            json.dumps({"state": held_reserves.HELD})
        )
        rows = [
            {"period": 1, "hour": h, "tie_open": t} for h, t in enumerate(tie or [0])
        ]
        table = pd.DataFrame(rows)
        if tie is None:  # a run from before the column
            table = table.drop(columns="tie_open")
        table.to_csv(run / ce.cs.PCC_CSV, index=False)
        asked = {}

        def judge(r, only=None):
            asked["only"] = only
            return found

        parts = iter(lost or ())
        monkeypatch.setattr(civ, "judge", judge)
        monkeypatch.setattr(civ, "old_rule", lambda r: False)
        monkeypatch.setattr(ce.cs, "load_run_campus", lambda r: None)
        if lost is not None:
            monkeypatch.setattr(
                csl, "separations", lambda campus, o, periods: [next(parts)]
            )
        out = csl.judge_loss(run, [f"T{i}" for i, _ in enumerate(lost or [T])])
        assert asked["only"] == (
            "seamless",
            "ups_bridged",
        )  # a planned separation is not a loss
        assert out["verdict"] == csl.WORDS[out["cause"]][0]
        return out

    return of


PART, EARTH = Separation(("L",), ()), Separation((), ("MV",))


@pytest.mark.parametrize(
    ("kw", "cause"),
    [
        ({}, "passes"),
        ({"found": _found(fails=FAIL)}, "fails"),
        ({"found": _found(gaps=["x"])}, "gaps"),
        ({"found": _found(unjudged=["x"])}, "gaps"),
        ({"found": _found(gaps=[civ.NO_FREQUENCY_CHECK], results=0)}, "no_check"),
        ({"scenarios": ("planned",)}, "planned_only"),
        ({"lost": [PART]}, "part"),
        ({"lost": [EARTH]}, "earthing"),
        ({"lost": [Separation((), ()), EARTH]}, "earthing"),
        ({"lost": [EARTH, PART]}, "part"),
        # a fail stays a fail
        ({"found": _found(fails=FAIL), "lost": [PART]}, "fails_part"),
        ({"found": _found(fails=FAIL), "lost": [PART, PART]}, "fails_part"),
        ({"found": _found(fails=FAIL), "lost": [PART, Separation((), ())]}, "fails"),
        ({"found": _found(fails=FAIL), "lost": [EARTH]}, "fails"),
        # the connection closed in any hour of the plan, also one that is not critical ("island_hours")
        ({"tie": (True, True)}, "always_open"),
        ({"tie": (True, False)}, "passes"),
        ({"tie": (False, True)}, "passes"),
        ({"tie": None}, "passes"),
    ],
)
def test_the_verdict_on_the_loss(check, kw, cause):
    assert check(**kw)["cause"] == cause


def test_with_several_outages_the_reason_names_the_one_it_is_about(check):
    assert check(lost=[Separation((), ()), PART])["reason"].startswith(
        "The loss of T1 is not judged. It cuts off only"
    )
    assert check(lost=[EARTH, EARTH])["reason"].startswith(
        "The loss of T0 or T1 is not judged. It also takes"
    )
    assert check(lost=[PART])["reason"].startswith(
        "This loss is not judged. It cuts off only"
    )


def test_the_sentences_that_ask_for_a_run_end_as_guided_rewords_them():
    """``guidedAction`` (controlStrategyWords.ts) names the button of Guided in this ending."""
    asks = [w for _, w in csl.WORDS.values() if "campus study again" in w]
    assert len(asks) == 3 and all(
        w.endswith("run the campus study again.") for w in asks
    )


@pytest.mark.parametrize(
    ("scenarios", "words"),
    [
        (("seamless",), "keeps running without the grid (seamless)"),
        (("ups_bridged",), "It checks a restart"),
        (("seamless", "ups_bridged", "planned"), "It checks two cases"),
    ],
)
def test_a_pass_names_its_case_and_what_it_leaves_out(check, scenarios, words):
    said = check(scenarios=scenarios)["reason"]
    assert said.startswith(
        "The island screening of the last campus study passes for this loss."
    )
    assert words in said and said.endswith("the voltage dip and riding through it.")
    assert "validated" not in said and "N-1" not in said


@pytest.mark.parametrize(("fails", "cause"), [(FAIL, "fails"), ((), "gaps")])
def test_a_campus_that_cannot_be_read_keeps_a_fail_and_never_passes(
    check, monkeypatch, fails, cause
):
    def refused(campus, outage, periods):
        raise ce.ContractError("not this campus")

    check()  # writes the run
    monkeypatch.setattr(csl, "separations", refused)
    assert check(found=_found(fails=fails), lost=None)["cause"] == cause


@pytest.mark.parametrize(
    ("each", "found", "cause"),
    [
        ([Separation((), ()), PART], PASS, "part"),
        ([Separation((), ()), EARTH], PASS, "earthing"),
        ([Separation((), ()), PART], _found(fails=FAIL), "fails"),
        ([PART, PART], _found(fails=FAIL), "fails_part"),
    ],
)
def test_a_loss_that_differs_between_the_periods_takes_the_wider_reason(
    check, monkeypatch, each, found, cause
):
    asked = []
    check()  # writes the run
    monkeypatch.setattr(
        csl, "separations", lambda campus, o, periods: asked.append(periods) or each
    )
    assert check(found=found, lost=None)["cause"] == cause
    assert asked == [[1]]


def test_a_check_of_an_older_rule_gives_no_verdict(tmp_path, monkeypatch):
    monkeypatch.setattr(
        civ, "judge", lambda r, only=None: _found(gaps=[civ.OLD_RULE], results=0)
    )
    monkeypatch.setattr(civ, "old_rule", lambda r: True)
    assert csl.judge_loss(tmp_path, [T])["cause"] == "out_of_date"


def _islands(project, events, **tables):
    from tests.test_campus_island_cuts import _propose

    _propose(project, [], events=events, **tables)
    return ce.campus_dir(project) / "run"


@pytest.mark.parametrize("failing", ["seamless", "ups_bridged"])
def test_a_run_with_both_scenarios_never_takes_the_better_one(
    hub, monkeypatch, failing
):
    from tests.test_campus_island_cuts import _event

    monkeypatch.setattr(ce.cs, "load_run_campus", lambda r: None)
    monkeypatch.setattr(
        csl, "separations", lambda campus, o, periods: [Separation((), ())]
    )

    def events(*fail):
        return [
            _event(e, scenario=s, ok=s not in fail)
            for e, s in (("E1", "seamless"), ("E4", "ups_bridged"))
        ]

    run = _islands(hub, events())
    assert csl.judge_loss(run, [T])["cause"] == "passes"
    run = _islands(hub, events(failing))
    assert csl.judge_loss(run, [T])["cause"] == "fails"
    # each scenario alone keeps its own result
    assert {s: bool(civ.judge(run, only=(s,)).fails) for s in csl.SUDDEN} == {
        s: s == failing for s in csl.SUDDEN
    }


def test_a_planned_separation_that_fails_is_not_this_loss(hub, monkeypatch):
    from tests.test_campus_island_cuts import _event

    monkeypatch.setattr(ce.cs, "load_run_campus", lambda r: None)
    monkeypatch.setattr(
        csl, "separations", lambda campus, o, periods: [Separation((), ())]
    )
    run = _islands(
        hub, [_event("E1", ok=True)], planned=[{"hour": 0, "feasible": False}]
    )
    assert civ.judge(run).fails and csl.judge_loss(run, [T])["cause"] == "passes"


def test_the_count_of_judged_hours_is_left_out_with_the_scenario_it_may_be_about(hub):
    """The summary counts an hour as open when any scenario is; the rows say which one."""
    from tests.test_campus_island_cuts import _event

    events = [_event("E1", ok=True)]
    run = _islands(hub, events, planned=[{"hour": 0, "feasible": True}], left_out=1)
    assert not civ.judge(run).passes and civ.judge(run, only=csl.SUDDEN).passes
    # nothing is left out: the count is of these scenarios alone
    run = _islands(hub, events, left_out=1)
    found = civ.judge(run, only=csl.SUDDEN)
    assert found == civ.judge(run) and not found.passes


def test_an_hour_without_a_result_stays_open_when_another_scenario_is_left_out(hub):
    from tests.test_campus_island_cuts import _event

    planned = [{"hour": h, "feasible": True} for h in (0, 1)]
    losses = [{"hour": h, "i4_viable": True} for h in (0, 1)]
    run = _islands(
        hub, [_event("E1", ok=True)], planned=planned, losses=losses, fill=False
    )
    found = civ.judge(run, only=csl.SUDDEN)
    assert not found.fails and not found.passes
    assert any("seamless scenario has no result" in g for g in found.gaps)


# ── in the proposal, the card and the apply ──────────────────────────────────


def _cut(project):
    _run_rows(project, (2.5 * _installed(project), None, [T]))


def _verdict(monkeypatch, cause):
    monkeypatch.setattr(csl, "judge_loss", lambda run, outages: csl.answer(cause))


def _notes(project):
    return [r["note"] for r in cst.card_rows(project) if r["role"] == "note"]


@pytest.mark.parametrize("cause", ["passes", "fails", "fails_part", "gaps"])
def test_changed_settings_are_not_judged_and_the_ones_in_use_are(
    gfl_hub, monkeypatch, cause
):
    _cut(gfl_hub)
    _verdict(monkeypatch, cause)
    prop = cst.proposal(gfl_hub)
    loss = prop["loss"]
    assert (
        prop["state"] == "ready"
    )  # APPLY-LOSS-1: the verdict does not block the apply
    assert (loss["verdict"], loss["cause"], loss["outages"]) == (
        "not_judged",
        "settings",
        [T],
    )
    assert loss["current"] == csl.answer(cause)
    notes = _notes(gfl_hub)
    assert (
        notes[0]
        == f"The loss of {T} cuts converters off from the grid. {loss['reason']}"
    )
    said = {
        "passes": "passes for this loss.",
        "fails": "fails for this loss.",
        "fails_part": "fails. It checks the whole site; this loss cuts off only a part of it.",
        "gaps": "is not judged for this loss.",
    }[cause]
    assert notes[1].startswith(
        f"With the settings in use now, the island screening {said}"
    )
    assert (loss["current"]["reason"] in notes[1]) == (cause == "gaps")
    assert notes[1].count("this loss") == 1 or cause == "gaps"
    warned = [r["note"] for r in cst.card_rows(gfl_hub) if r.get("tone") == "warn"]
    assert warned == ([notes[1]] if cause.startswith("fails") else [])
    assert notes[2] == csl.NO_UNDO


def test_the_card_s_pass_says_what_it_covers_as_the_page_s_does():
    now = csl.answer("passes", csl._COVERS[csl.SUDDEN], csl._NOT_COVERED)
    found = {**csl.answer("settings"), "outages": ["A", "B", "C"], "current": now}
    notes = [n["note"] for n in csl.card_notes(found, [])]
    assert notes[0].startswith(
        "The loss of A, B or C cuts converters off from the grid. "
    )
    for said in ("It checks two cases", csl._NOT_COVERED):
        assert said in notes[1]


def test_the_card_names_a_unit_whose_old_state_cannot_be_entered_again():
    def change(unit, field, old):
        return {"unit": unit, "field": field, "from": old, "to": "x"}

    held = [change("A", "control", "gfl_qu"), change("A", "tau_f_s", None)]
    assert csl.card_notes(None, held) == [{"note": csl.NO_UNDO}]
    one, two = change("B", "control", None), change("C", "control", None)
    assert csl.card_notes(None, [*held, one])[0]["note"].endswith(
        "enter them again. B has no control mode now, and that can't be entered again."
    )
    assert (
        "B, C have no control mode now" in csl.card_notes(None, [one, two])[0]["note"]
    )


@pytest.mark.parametrize("cause", ["no_check", "part", "earthing", "planned_only"])
def test_a_reason_that_an_apply_does_not_change_comes_first(
    gfl_hub, monkeypatch, cause
):
    _cut(gfl_hub)
    _verdict(monkeypatch, cause)
    assert cst.proposal(gfl_hub)["loss"]["reason"] == csl.answer(cause)["reason"]
    assert _notes(gfl_hub)[1] == csl.NO_UNDO


def test_settings_that_stay_take_the_verdict_of_the_run(gfl_hub, monkeypatch):
    _cut(gfl_hub)
    cst.apply(gfl_hub)
    _cut(gfl_hub)
    _verdict(monkeypatch, "passes")
    loss = cst.proposal(gfl_hub)["loss"]
    assert (loss["verdict"], loss["reason"]) == (
        "passes",
        csl.answer("passes")["reason"],
    )


def test_without_a_separating_outage_nothing_is_said_of_a_loss(gfl_hub):
    mva = _installed(gfl_hub)
    _run_rows(gfl_hub, (3 * mva, 2.5 * mva, []))
    prop = cst.proposal(gfl_hub)
    assert (prop["cut_off"], prop["loss"], prop["applied"]) == ([], None, None)
    notes = _notes(gfl_hub)
    assert csl.NO_UNDO in notes and not any("loss of" in n for n in notes)


def test_a_proposal_that_is_not_ready_or_out_of_date_carries_no_verdict(hub):
    from tests.test_control_strategy_service import _edit_campus

    _run_rows(hub, (None, None, [T]))
    prop = cst.proposal(hub)
    assert prop["state"] == "incomplete"
    assert (prop["cut_off"], prop["loss"], prop["applied"]) == ([], None, None)
    _cut(hub)
    _edit_campus(hub, lambda c: c.update(name="changed"))
    prop = cst.proposal(hub)
    assert (prop["state"], prop["loss"]) == ("stale", None)


def _kept(project):
    return json.loads((ce.campus_dir(project) / csl.KEPT_FILE).read_text())


def _new_run(project):
    """The study run again on the campus file as it is now."""
    _cut(project)
    manifest = ce.campus_dir(project) / "run" / ce.cs.CAMPUS_MANIFEST
    manifest.write_text(json.dumps({**json.loads(manifest.read_text()), "at": "later"}))


def test_a_study_that_fails_after_the_apply_shows_the_old_values(gfl_hub, monkeypatch):
    _cut(gfl_hub)
    _verdict(monkeypatch, "passes")
    bess = _uid(gfl_hub, "bess")
    assert cst.proposal(gfl_hub)["applied"] is None
    cst.apply(gfl_hub)
    _new_run(gfl_hub)
    assert cst.proposal(gfl_hub)["applied"] is None  # it passes: nothing to go back to
    _verdict(monkeypatch, "fails")
    applied = cst.proposal(gfl_hub)["applied"]
    assert (
        applied["before"] == {"verdict": "passes", "cause": "passes"}
        and applied["at"] > 0
    )
    assert ("control", "gfl_qu", "gfm_droop") in [
        (r["field"], r["old"], r["new"]) for r in applied["rows"] if r["name"] == bess
    ]


def test_the_study_from_before_the_apply_does_not_judge_the_applied_values(
    gfl_hub, monkeypatch
):
    """The record belongs to the run it was made on; only a later one says how the new values did."""
    _cut(gfl_hub)
    _verdict(monkeypatch, "fails")
    cst.apply(gfl_hub)
    run, units = ce.campus_dir(gfl_hub) / "run", _campus(gfl_hub)["units"]
    found = {"current": csl.answer("fails")}
    assert csl.old_values(gfl_hub, run, units, found, cst._value) is None
    _new_run(gfl_hub)
    assert csl.old_values(gfl_hub, run, units, found, cst._value)["changes"]


def test_a_unit_that_is_gone_or_has_no_island_data_now_is_not_offered(
    gfl_hub, monkeypatch
):
    _cut(gfl_hub)
    _verdict(monkeypatch, "fails")
    cst.apply(gfl_hub)
    _new_run(gfl_hub)
    run, found = ce.campus_dir(gfl_hub) / "run", {"current": csl.answer("fails")}
    names = {c["unit"] for c in _kept(gfl_hub)["changes"]}
    for units in ({}, {n: {"kind": "bess"} for n in names}):
        assert csl.old_values(gfl_hub, run, units, found, cst._value) is None


@pytest.mark.parametrize("since", ["passes", "fails", "gaps"])
def test_a_second_apply_keeps_the_values_from_before_the_first_unless_they_passed(
    gfl_hub, monkeypatch, since
):
    """The first apply's own values are proposed ones; only a study that passes makes them ones to go back to."""
    _cut(gfl_hub)
    _verdict(monkeypatch, "fails")
    cst.apply(gfl_hub)
    first = _kept(gfl_hub)
    bess = _uid(gfl_hub, "bess")
    units, run = _campus(gfl_hub)["units"], ce.campus_dir(gfl_hub) / "run"
    change = {"unit": bess, "field": "control", "from": "gfm_droop", "to": "gfm_vsm"}
    _new_run(gfl_hub)
    csl.keep_old(gfl_hub, run, [change], units, csl.answer(since), cst._value)
    second = _kept(gfl_hub)
    if since == "passes":
        assert second["changes"] == [change]
        assert second["run"] == csl._run_id(run) != first["run"]
        assert second["before"] == {"verdict": "passes", "cause": "passes"}
        return
    (control,) = [
        c for c in second["changes"] if (c["unit"], c["field"]) == (bess, "control")
    ]
    assert (control["from"], control["to"]) == ("gfl_qu", "gfm_vsm")
    assert (second["run"], second["before"]) == (first["run"], first["before"])
    assert len(second["changes"]) == len(first["changes"])


def test_two_applies_on_one_passing_run_keep_the_values_of_that_run(
    gfl_hub, monkeypatch
):
    """No study judged the first apply: the run that passed is the one from before it."""
    _cut(gfl_hub)
    _verdict(monkeypatch, "passes")
    cst.apply(gfl_hub)
    first = _kept(gfl_hub)
    bess = _uid(gfl_hub, "bess")
    change = {"unit": bess, "field": "control", "from": "gfm_droop", "to": "gfm_vsm"}
    units, run = _campus(gfl_hub)["units"], ce.campus_dir(gfl_hub) / "run"
    csl.keep_old(gfl_hub, run, [change], units, csl.answer("passes"), cst._value)
    assert _kept(gfl_hub)["run"] == first["run"]
    assert ("gfl_qu", "gfm_vsm") in [
        (c["from"], c["to"]) for c in _kept(gfl_hub)["changes"]
    ]


def test_values_changed_by_hand_since_are_not_offered_and_start_a_new_record(
    gfl_hub, monkeypatch
):
    from tests.test_control_strategy_service import _edit_campus

    _cut(gfl_hub)
    _verdict(monkeypatch, "fails")
    cst.apply(gfl_hub)
    first = _kept(gfl_hub)

    def by_hand(campus):
        for c in first["changes"]:
            campus["units"][c["unit"]]["island"] = {"control": "gfl_qu"}

    _edit_campus(gfl_hub, by_hand)
    _new_run(gfl_hub)
    run, units = ce.campus_dir(gfl_hub) / "run", _campus(gfl_hub)["units"]
    found = {"current": csl.answer("fails")}
    assert csl.old_values(gfl_hub, run, units, found, cst._value) is None
    csl.keep_old(gfl_hub, run, first["changes"], units, None, cst._value)
    assert _kept(gfl_hub)["run"] != first["run"] and _kept(gfl_hub)["before"] is None


@pytest.mark.parametrize("earlier", [None, '{"changes": []}'])
def test_a_write_that_fails_leaves_the_record_as_it_was(gfl_hub, monkeypatch, earlier):
    _cut(gfl_hub)
    path = ce.campus_dir(gfl_hub) / csl.KEPT_FILE
    if earlier:
        path.write_text(earlier)

    def full(*a):
        assert json.loads(path.read_text())["changes"]  # recorded before the write
        raise OSError("disk full")

    monkeypatch.setattr(cst.cit, "write_island_files", full)
    with pytest.raises(OSError):
        cst.apply(gfl_hub)
    assert (path.read_text() if path.is_file() else None) == earlier


@pytest.mark.parametrize(
    "text", ["{", "[]", "{}", '{"run": null, "changes": 3}', '{"changes": []}']
)
def test_a_damaged_record_shows_nothing(gfl_hub, monkeypatch, text):
    _cut(gfl_hub)
    _verdict(monkeypatch, "fails")
    (ce.campus_dir(gfl_hub) / csl.KEPT_FILE).write_text(text)
    assert cst.proposal(gfl_hub)["applied"] is None


def test_an_island_check_that_cannot_be_read_is_a_named_refusal(gfl_hub, monkeypatch):
    def broken(run, outages):
        raise KeyError("island_hours")

    _cut(gfl_hub)
    monkeypatch.setattr(csl, "judge_loss", broken)
    with pytest.raises(HTTPException) as exc:
        cst.proposal(gfl_hub)
    assert exc.value.status_code == 422
    assert exc.value.detail["error_kind"] == "control_strategy_input_unreadable"


def test_settings_whose_apply_would_be_refused_are_not_judged(gfl_hub, monkeypatch):
    """The island data and the campus file disagree on a unit: which control the check saw is not known."""

    def disagree(*a):
        raise HTTPException(status_code=422, detail="they disagree")

    _cut(gfl_hub)
    _verdict(monkeypatch, "passes")
    monkeypatch.setattr(cst, "_pending", disagree)
    assert cst.proposal(gfl_hub)["loss"]["cause"] == "settings"


def test_a_loss_that_passes_says_that_the_time_after_it_is_open(hub, monkeypatch):
    from tests.test_campus_island_cuts import _event

    monkeypatch.setattr(ce.cs, "load_run_campus", lambda r: None)
    monkeypatch.setattr(
        csl, "separations", lambda campus, o, periods: [Separation((), ())]
    )
    run = _islands(hub, [_event("E1", ok=True)])
    assert "is not checked." not in csl.judge_loss(run, [T])["reason"]
    (run / held_reserves.RUN_FILE).write_text("null")
    assert not civ.judge(run).passes
    out = csl.judge_loss(run, [T])
    assert out["cause"] == "passes"
    assert out["reason"].endswith(
        " Whether the site can run without the grid for the time asked is not checked."
    )
