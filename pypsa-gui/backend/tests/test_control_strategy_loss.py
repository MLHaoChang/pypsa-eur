# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
# ruff: noqa: F811
"""E8-41: the control strategy says what the island check found for the loss that separates the site,
and keeps the values from before an apply (``services/control_strategy_loss.py``)."""

import json

import pytest

from gridspine.static.separation import Separation
from services import campus_electrical_service as ce
from services import campus_island_verdict as civ
from services import control_strategy as cst
from services import control_strategy_loss as csl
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
HOURS = "Judged at the chosen hours only, 2 of 8760."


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
        every=False,
    ):
        run = tmp_path
        (run / ce.cs.FREQ_SUMMARY_JSON).write_text(
            json.dumps(
                {
                    "scenarios": list(scenarios),
                    "island_hours": [[1, 0]],
                    "every_hour_e1": every,
                    "hours_note": HOURS,
                }
            )
        )
        rows = "".join(f"1,{h},{t}\n" for h, t in enumerate(tie))
        (run / ce.cs.PCC_CSV).write_text("period,hour,tie_open\n" + rows)
        asked = {}

        def judge(r, only=None):
            asked["only"] = only
            return found

        parts = iter(lost)
        monkeypatch.setattr(civ, "judge", judge)
        monkeypatch.setattr(civ, "old_rule", lambda r: None)
        monkeypatch.setattr(ce.cs, "load_run_campus", lambda r: None)
        monkeypatch.setattr(csl, "separation", lambda campus, o: next(parts))
        out = csl.judge_loss(run, [f"T{i}" for i, _ in enumerate(lost)])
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
        ({"found": _found(fails=FAIL), "lost": [PART]}, "fails"),
        ({"found": _found(fails=FAIL), "lost": [EARTH]}, "fails"),
        # the connection closed in a judged hour
        ({"tie": (True, True)}, "always_open"),
        ({"tie": (True, False)}, "always_open"),
        ({"tie": (True, False), "every": True}, "passes"),
        ({"tie": (False, True)}, "passes"),
    ],
)
def test_the_verdict_on_the_loss(check, kw, cause):
    assert check(**kw)["cause"] == cause


@pytest.mark.parametrize(
    ("scenarios", "words"),
    [
        (("seamless",), "keeps running without the grid (seamless)"),
        (("ups_bridged",), "It checks a restart"),
        (("seamless", "ups_bridged", "planned"), "It checks two cases"),
    ],
)
def test_a_pass_names_its_case_what_it_leaves_out_and_its_hours(
    check, scenarios, words
):
    said = check(scenarios=scenarios)["reason"]
    assert said.startswith(
        "The island screening of the last campus study passes for this loss."
    )
    assert (
        words in said
        and "the voltage dip and riding through it" in said
        and said.endswith(HOURS)
    )
    assert "validated" not in said and "N-1" not in said


def test_a_check_of_an_older_rule_gives_no_verdict(tmp_path, monkeypatch):
    monkeypatch.setattr(
        civ, "judge", lambda r, only=None: _found(gaps=["older rule"], results=0)
    )
    monkeypatch.setattr(civ, "old_rule", lambda r: "older rule")
    assert csl.judge_loss(tmp_path, [T])["cause"] == "out_of_date"


# ── in the proposal, the card and the apply ──────────────────────────────────


def _cut(project):
    _run_rows(project, (2.5 * _installed(project), None, [T]))


def _verdict(monkeypatch, cause):
    monkeypatch.setattr(csl, "judge_loss", lambda run, outages: csl.answer(cause))


def _notes(project):
    return [r["note"] for r in cst.card_rows(project) if r["role"] == "note"]


@pytest.mark.parametrize("cause", ["passes", "fails", "gaps"])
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
        == f"The loss of {T} separates a part of the site from the grid. {loss['reason']}"
    )
    said = {"passes": "passes", "fails": "fails", "gaps": "is not judged"}[cause]
    assert notes[1].startswith(
        f"With the settings in use now, the island screening {said} for this loss."
    )
    assert (loss["current"]["reason"] in notes[1]) == (cause == "gaps")
    assert notes[2] == csl.NO_UNDO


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
    assert (prop["cut_off"], prop["loss"]) == ([], None)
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


def test_a_second_apply_keeps_the_values_from_before_the_first(gfl_hub, monkeypatch):
    """The first apply's own values are proposed ones: they are never recorded as the old ones."""
    _cut(gfl_hub)
    _verdict(monkeypatch, "fails")
    cst.apply(gfl_hub)
    first = _kept(gfl_hub)
    bess = _uid(gfl_hub, "bess")
    units, run = _campus(gfl_hub)["units"], ce.campus_dir(gfl_hub) / "run"
    change = {"unit": bess, "field": "control", "from": "gfm_droop", "to": "gfm_vsm"}
    _new_run(gfl_hub)
    csl.keep_old(gfl_hub, run, [change], units, csl.answer("passes"), cst._value)
    second = _kept(gfl_hub)
    (control,) = [
        c for c in second["changes"] if (c["unit"], c["field"]) == (bess, "control")
    ]
    assert (control["from"], control["to"]) == ("gfl_qu", "gfm_vsm")
    assert (second["run"], second["before"]) == (first["run"], first["before"])
    assert len(second["changes"]) == len(first["changes"])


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


@pytest.mark.parametrize("text", ["{", "[]", "{}", '{"run": null, "changes": 3}'])
def test_a_damaged_record_shows_nothing(gfl_hub, monkeypatch, text):
    _cut(gfl_hub)
    _verdict(monkeypatch, "fails")
    (ce.campus_dir(gfl_hub) / csl.KEPT_FILE).write_text(text)
    assert cst.proposal(gfl_hub)["applied"] is None
