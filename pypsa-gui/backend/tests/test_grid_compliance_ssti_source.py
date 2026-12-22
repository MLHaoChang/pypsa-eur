# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""GC-08's tables in the grid-compliance report pack (``SOURCES["GC-08"]``, GK A2 S1-S5).

The provider reads the run through the scorecard's own read, so each test sets the run's files as
``test_grid_readiness_ssti`` does and compares the pack against the scorecard row and against tables
written out by hand here (S3), never built from the module's constants.
"""

from __future__ import annotations

import logging
import re

import pytest

from services.adequacy import grid_readiness as G
from services.grid_compliance import sources
from services.grid_compliance import ssti_source as S
from tests.test_grid_compliance import hub  # noqa: F401 - the registered-project fixture
from tests.test_grid_readiness import PROFILE
from tests.test_grid_readiness_motor_start import _site
from tests.test_grid_readiness_off_grid import _open_tie
from tests.test_grid_readiness_ssti import (
    _unchecked,
    _card,
    _profile_dir,
    _band_clear_row,
    _check_row,
    _resonance,
    _sub_meta,
    _two_genset_run,
    _uif_meta,
    _uif_table,
    _write,
)
from tests.test_grid_readiness_voltage_stability import _template

UIF_CSV = "campus_electrical/run/campus_ssti_uif.csv"
RES_CSV = "campus_electrical/run/campus_subsync_resonance.csv"
UIF_HEAD = ["Bus", "Case", "Machine", "UIF", "Threshold", "Verdict", "Note"]
#: GC-08c item 11: each GC-08 caption ends by saying the pack read the saved project
SAVED = S.SAVED_READ
RES_HEAD = [
    "Case",
    "Machine",
    "Resonance (Hz)",
    "Complement (Hz)",
    "Mode (Hz)",
    "Margin (Hz)",
    "Verdict",
    "Note",
]


def _project(monkeypatch, d, n=None, profile=PROFILE, dirs=()):
    """A stand-in project whose directory is ``d``: only the registry lookup is replaced."""
    codes = dirs[0] if dirs else d / "codes"
    net = _site() if n is None else n
    monkeypatch.setattr(
        G,
        "_project_inputs",
        lambda project, p, source: (d, net, profile, codes, "saved"),
    )
    # The files under ``d`` are set by hand: whether they are current is test_out_of_date_readers' subject.
    monkeypatch.setattr(S, "judged_against_run", lambda project, tables: tables)
    return object()


def _saved(note: str) -> str:
    """A GC-08 caption: the scorecard row's note, then the line saying the pack read the saved project."""
    return f"{note} {SAVED}"


def _shared_plant_note(table, note: str) -> None:
    """A real run's UIF table (GC-08c item 6, GK A2 C1): the caption is exactly the card's note, then the
    plant note and the assumed-threshold note every row carries, each once, then the saved-project line;
    no row repeats them."""
    from gridspine.static.ssti_uif import NO_THRESHOLD, PLANT_NOTE

    assert table.caption == (
        f"{note} Every row: {PLANT_NOTE}. "
        f"Every row: {NO_THRESHOLD[0].upper()}{NO_THRESHOLD[1:]}. {SAVED}"
    )
    assert all(PLANT_NOTE not in c for r in table.rows for c in r)


def _pack(project):
    state, tables = sources.read(project, "GC-08")
    return state, {t.table_id: t for t in tables or ()}


def _no_repr(tables):
    # S4: plain values only
    for t in tables.values():
        for text in [t.caption, *(c for r in t.rows for c in r)]:
            assert not re.search(
                r"np\.|\bnan\b|\bNone\b|Timestamp\(|array\(|\{'", text
            ), text


# ── present: whole tables against hand-written ones (S3, S4) ──────────────────


def test_a_judged_run_gives_both_tables_cell_for_cell(tmp_path, monkeypatch):
    uif = _uif_table()
    uif[0] = {**uif[0], "threshold": " "}  # a blank number
    uif[1] = {
        **uif[1],
        "machine": None,
        "threshold": float("inf"),
    }  # a blank and a non-finite cell
    res = _resonance((0.4, 3.0), "flag")
    res[1] = {**res[1], "note": 5}  # a note that is not text
    _write(tmp_path, subsync=_sub_meta("flag"), uif_rows=uif, resonance=res)
    rows, _ = _card(tmp_path)
    state, t = _pack(_project(monkeypatch, tmp_path))

    assert state == "present" and list(t) == ["ssti_uif", "subsync_series_resonance"]
    assert t["ssti_uif"].columns == UIF_HEAD
    # GC-08c item 10: the threshold the run judged on (the meta's); a row whose own differs says so
    assert t["ssti_uif"].rows == [
        [
            "MV",
            "max",
            "GAS",
            "0.25",
            "0.1",
            "warn",
            "the run's table gives no threshold",
        ],
        [
            "MV",
            "min",
            "",
            "0.125",
            "0.1",
            "warn",
            "the run's table gives a threshold that is not a finite number",
        ],
    ]
    assert t["ssti_uif"].caption == _saved(rows["ssti_uif"]["note"])
    assert t["ssti_uif"].caption.startswith(
        "Worst UIF 0.25 · bus MV · max fault level · machine GAS. This is above the assumed "
        "screening threshold 0.1, so an EMT SSTI study is warranted for the grid-connected state only."
    )
    assert t["ssti_uif"].source_path == UIF_CSV
    assert t["subsync_series_resonance"].columns == RES_HEAD
    assert t["subsync_series_resonance"].rows == [
        ["max", "GAS", "30", "20.4", "20", "0.4", "warn", ""],
        ["max", "GAS", "30", "23", "20", "3", "pass", "an unreadable note"],
    ]
    assert t["subsync_series_resonance"].caption == _saved(
        rows["subsync_series_resonance"]["note"]
    )
    assert t["subsync_series_resonance"].source_path == RES_CSV
    _no_repr(t)


def test_a_clear_uif_at_the_threshold_passes_each_bus(tmp_path, monkeypatch):
    # the scorecard's rule: equal to the threshold clears
    _write(tmp_path, uif=_uif_meta("clear", worst=0.1), uif_rows=_uif_table(0.1))
    _, t = _pack(_project(monkeypatch, tmp_path))
    assert [r[5] for r in t["ssti_uif"].rows] == ["pass", "pass"]


def test_a_margin_at_the_clearance_passes(tmp_path, monkeypatch):
    # the scorecard's rule: a margin equal to the clearance clears
    _write(
        tmp_path, subsync=_sub_meta("clear"), resonance=_resonance((1.0, 3.0), "clear")
    )
    _, t = _pack(_project(monkeypatch, tmp_path))
    assert [r[6] for r in t["subsync_series_resonance"].rows] == ["pass", "pass"]


def test_a_row_the_card_skips_is_not_judged_in_the_pack(tmp_path, monkeypatch):
    # GK A2 H1 (ruling (b)): a band row with no resonance and a row turned check carry no judged margin
    _write(
        tmp_path,
        subsync=_sub_meta("clear"),
        resonance=[*_resonance((3.0,), "clear"), _band_clear_row()],
    )
    _, t = _pack(_project(monkeypatch, tmp_path))
    assert [r[6] for r in t["subsync_series_resonance"].rows] == ["pass", "not judged"]
    _write(
        tmp_path,
        subsync=_sub_meta("flag"),
        resonance=[*_resonance((0.4,)), _check_row()],
    )
    _, t = _pack(_project(monkeypatch, tmp_path))
    assert [r[6] for r in t["subsync_series_resonance"].rows] == ["warn", "not judged"]


@pytest.mark.parametrize(
    "bad", ["bogus", float("nan"), 7], ids=["bogus", "blank", "seven"]
)
def test_an_unknown_row_verdict_judges_nothing_in_the_pack(tmp_path, monkeypatch, bad):
    other = {**_resonance((3.0,), "clear")[0], "verdict": bad}
    _write(
        tmp_path,
        subsync=_sub_meta("clear"),
        resonance=[*_resonance((3.0,), "clear"), other],
    )
    _, t = _pack(_project(monkeypatch, tmp_path))
    assert [r[6] for r in t["subsync_series_resonance"].rows] == [
        "not judged",
        "not judged",
    ]
    _no_repr(t)


@pytest.mark.parametrize("damage", ["missing", "no_column"])
def test_a_missing_or_malformed_table_gives_empty_tables_with_the_reason(
    tmp_path, monkeypatch, damage
):
    from tests.test_grid_readiness_ssti import _run_dir

    _write(tmp_path, subsync=_sub_meta("flag"))
    for name in ("campus_ssti_uif.csv", "campus_subsync_resonance.csv"):
        path = _run_dir(tmp_path) / name
        if damage == "missing":
            path.unlink()
        else:
            path.write_text("other\n1\n")
    rows, _ = _card(tmp_path)
    _, t = _pack(_project(monkeypatch, tmp_path))
    for rid in ("ssti_uif", "subsync_series_resonance"):
        assert t[rid].rows == [] and t[rid].caption == _saved(rows[rid]["note"])


def test_numeric_ids_print_whole_as_the_caption_prints_them(tmp_path, monkeypatch):
    # GK A2 B2: the CSV reads a numeric id as a number (a float, with the PCC row's blank bus); it is a
    # name, never "1.1e+05"
    uif = _uif_table(bus=110012, machine=123456)
    uif[1] = {**uif[1], "machine": float("inf")}  # a non-finite name
    uif[2] = {**uif[2], "bus": None}
    _write(tmp_path, uif_rows=uif)
    rows, _ = _card(tmp_path)
    _, t = _pack(_project(monkeypatch, tmp_path))
    assert "bus 110012" in t["ssti_uif"].caption
    assert t["ssti_uif"].caption == _saved(rows["ssti_uif"]["note"])
    assert t["ssti_uif"].rows == [
        ["110012", "max", "123456", "0.25", "0.1", "warn"],
        ["110012", "min", "—", "0.125", "0.1", "warn"],
    ]


def test_a_uif_just_over_its_threshold_never_prints_equal_to_it(tmp_path, monkeypatch):
    # GK A2 B3: four figures would print 0.10004 against 0.1 as "0.1 | 0.1 | warn"
    _write(
        tmp_path,
        uif=_uif_meta("flag", worst=0.10004),
        uif_rows=_uif_table(0.10004, machine=" GAS "),  # a padded name
        subsync=_sub_meta("flag"),
        resonance=_resonance((0.99996, 3.0), "flag"),
    )
    rows, _ = _card(tmp_path)
    assert rows["ssti_uif"]["verdict"] == "warn"
    _, t = _pack(_project(monkeypatch, tmp_path))
    assert t["ssti_uif"].rows == [
        ["MV", "max", "GAS", "0.10004", "0.1", "warn"],
        ["MV", "min", "GAS", "0.05002", "0.1", "pass"],
    ]
    # the least margin against the run's 1 Hz clearance, which the caption states
    assert [r[5:7] for r in t["subsync_series_resonance"].rows] == [
        ["0.99996", "warn"],
        ["3", "pass"],
    ]


@pytest.mark.parametrize(
    "value, limit, shown",
    [
        (0.1, 0.1, ("0.1", "0.1")),  # equal values print alike, never as 17 figures
        (0.100039, 0.10004, ("0.100039", "0.10004")),  # the limit gains figures too
        ("x", 0.1, ("—", "0.1")),
        (None, " ", ("", "")),
    ],
)
def test_a_value_and_its_limit_print_apart_only_when_they_differ(value, limit, shown):
    assert S._apart(value, limit) == shown


# ── S1: what the scorecard refused, the pack does not judge ───────────────────


def test_a_damaged_uif_table_states_the_scorecards_reason_and_judges_nothing(
    tmp_path, monkeypatch, caplog
):
    caplog.set_level(logging.WARNING, logger="services.adequacy.grid_readiness")
    uif = _uif_table()
    uif[0] = {**uif[0], "uif": "x"}
    _write(tmp_path, uif_rows=uif)
    rows, _ = _card(tmp_path)
    assert rows["ssti_uif"]["verdict"] == "unknown"
    _, t = _pack(_project(monkeypatch, tmp_path))
    assert t["ssti_uif"].caption == _saved(rows["ssti_uif"]["note"])
    assert rows["ssti_uif"]["note"] == _unchecked("UIF")
    assert (
        "SSTI UIF: the result could not be checked: the run's UIF table has a UIF "
        "that is not a finite number (x)" in caplog.text
    )
    assert t["ssti_uif"].rows == [
        ["MV", "max", "GAS", "—", "0.1", "not judged"],
        ["MV", "min", "GAS", "0.125", "0.1", "not judged"],
    ]


def test_a_profile_moved_since_the_run_states_the_reason_and_judges_nothing(
    tmp_path, monkeypatch
):
    dirs = _profile_dir(
        tmp_path, ssti_uif_threshold={"value": 0.2, "clause": "c", "source": "code"}
    )
    _write(tmp_path, uif=_uif_meta("flag", threshold=0.1, source="code", clause="c"))
    rows, _ = _card(tmp_path, "gc08_card", dirs)
    assert rows["ssti_uif"]["verdict"] == "unknown"
    _, t = _pack(_project(monkeypatch, tmp_path, profile="gc08_card", dirs=dirs))
    assert t["ssti_uif"].caption == _saved(rows["ssti_uif"]["note"])
    assert "changed since the run" in t["ssti_uif"].caption
    assert {r[5] for r in t["ssti_uif"].rows} == {"not judged"}


def test_an_undecided_scan_lists_its_rows_unjudged_with_the_engines_reason(
    tmp_path, monkeypatch
):
    _write(tmp_path)  # the scan's verdict: not evaluated
    rows, _ = _card(tmp_path)
    _, t = _pack(_project(monkeypatch, tmp_path))
    table = t["subsync_series_resonance"]
    assert table.caption == _saved(rows["subsync_series_resonance"]["note"])
    assert {r[6] for r in table.rows} == {"not judged"}


# ── S2: one off-grid rule ─────────────────────────────────────────────────────


def test_off_grid_with_an_open_tie_marks_each_bus_islanded_and_drops_the_scan(
    tmp_path, monkeypatch
):
    _template(tmp_path, "off_grid")
    _write(tmp_path, uif=_uif_meta("clear", worst=0.05), uif_rows=_uif_table(0.05))
    n = _open_tie(_site())
    rows, _ = _card(tmp_path, n=n)
    _, t = _pack(_project(monkeypatch, tmp_path, n=n))
    assert list(t) == ["ssti_uif"]
    assert t["ssti_uif"].caption == _saved(
        "The screen counts the grid's infeed. The islanded case is not evaluated. "
        "This is a screening. The EMT study gives the binding answer."
    )
    assert t["ssti_uif"].caption == _saved(rows["ssti_uif"]["note"])
    # islanded, the grid-counted UIF is no answer: its cell reads "—" (GK A2 Q2)
    assert t["ssti_uif"].rows == [
        ["MV", "max", "GAS", "—", "0.1", "not evaluated (islanded)"],
        ["MV", "min", "GAS", "—", "0.1", "not evaluated (islanded)"],
    ]


def test_an_islanded_project_with_a_damaged_table_gives_the_damage_and_judges_nothing(
    tmp_path, monkeypatch, caplog
):
    caplog.set_level(logging.WARNING, logger="services.adequacy.grid_readiness")
    # the scorecard refuses the table before the island rule: its caption is the damage, never a verdict
    _template(tmp_path, "off_grid")
    uif = _uif_table()
    uif[0] = {**uif[0], "uif": "x"}
    _write(tmp_path, uif_rows=uif)
    n = _open_tie(_site())
    rows, _ = _card(tmp_path, n=n)
    _, t = _pack(_project(monkeypatch, tmp_path, n=n))
    assert t["ssti_uif"].caption == _saved(rows["ssti_uif"]["note"])
    assert rows["ssti_uif"]["note"] == _unchecked("UIF")
    assert (
        "SSTI UIF: the result could not be checked: the run's UIF table has a UIF "
        "that is not a finite number (x)" in caplog.text
    )
    assert [r[3:6] for r in t["ssti_uif"].rows] == [
        ["—", "0.1", "not evaluated (islanded)"]
    ] * 2


def test_a_grid_project_with_an_open_tie_stays_judged_and_unmarked(
    tmp_path, monkeypatch
):
    _template(tmp_path, "strong_grid")
    _write(tmp_path)
    _, t = _pack(_project(monkeypatch, tmp_path, n=_open_tie(_site())))
    assert list(t) == ["ssti_uif", "subsync_series_resonance"]
    assert [r[5] for r in t["ssti_uif"].rows] == ["warn", "warn"]
    assert "islanded" not in t["ssti_uif"].caption


def test_off_grid_by_label_only_stays_judged_and_drops_the_scan(tmp_path, monkeypatch):
    _template(tmp_path, "off_grid")
    _write(tmp_path)
    _, t = _pack(_project(monkeypatch, tmp_path))
    assert list(t) == ["ssti_uif"]
    assert [r[5] for r in t["ssti_uif"].rows] == ["warn", "warn"]
    assert "for the grid-connected state only" in t["ssti_uif"].caption


@pytest.mark.parametrize(
    "case, tables, verdicts, scorecard_uif",
    [
        ("islanded", ["ssti_uif"], ["not evaluated (islanded)"] * 2, "unknown"),
        ("off_grid", ["ssti_uif"], ["warn", "warn"], "warn"),
    ],
)
def test_the_scorecard_and_the_pack_follow_the_one_rule(
    tmp_path, monkeypatch, case, tables, verdicts, scorecard_uif
):
    # S2: a grid project the rule calls off-grid; both readers follow the helper, not their own test
    _template(tmp_path, "strong_grid")
    _write(tmp_path)
    monkeypatch.setattr(G, "grid_case", lambda inp: case)
    rows, out = _card(tmp_path)
    assert rows["ssti_uif"]["verdict"] == scorecard_uif
    assert {e["id"] for e in out["excluded"]} >= set(G.SUBSYNC_PCC_ROWS)
    _, t = _pack(_project(monkeypatch, tmp_path))
    assert list(t) == tables
    assert [r[5] for r in t["ssti_uif"].rows] == verdicts


@pytest.mark.parametrize(
    "template, n, case",
    [
        ("strong_grid", _site, "grid"),
        ("strong_grid", lambda: _open_tie(_site()), "grid"),
        ("off_grid", _site, "off_grid"),
        ("off_grid", lambda: _open_tie(_site()), "islanded"),
    ],
    ids=["grid", "grid_open_tie", "off_grid_label_only", "off_grid_open_tie"],
)
def test_the_grid_case_reads_the_site_type_and_the_tie(tmp_path, template, n, case):
    _template(tmp_path, template)
    inp = G._Inputs(tmp_path, n(), None, None, None, None)
    assert G.grid_case(inp) == case


# ── pending and unavailable (S5, GK A2 (a)) ───────────────────────────────────


def test_a_real_two_genset_stage_is_present_with_the_scorecards_worst_uif(
    tmp_path, monkeypatch
):
    _two_genset_run(tmp_path)
    rows, _ = _card(tmp_path)
    state, t = _pack(_project(monkeypatch, tmp_path))
    assert state == "present"
    worst = rows["ssti_uif"]["project_value"]
    assert worst is not None
    # the worst bus's UIF cell is the scorecard's project_value, as the pack prints numbers
    assert (
        max((r for r in t["ssti_uif"].rows), key=lambda r: float(r[3]))[3]
        == f"{worst:.4g}"
    )
    # GC-08c item 6: the engine's plant note sits on every row, so it prints once, in the caption
    _shared_plant_note(t["ssti_uif"], rows["ssti_uif"]["note"])
    _no_repr(t)


def test_a_registered_project_before_the_stage_is_pending(hub):  # noqa: F811
    assert sources.read(hub, "GC-08") == ("pending", None)


def test_a_project_with_no_run_is_pending(tmp_path, monkeypatch):
    assert _pack(_project(monkeypatch, tmp_path)) == ("pending", {})


@pytest.mark.parametrize(
    "files, reason",
    [
        (
            {"error": "the PCC has no fault level"},
            "The SSTI screens could not run: the PCC has no fault level",
        ),
        (
            {"raw_meta": "["},
            "The SSTI screens' record is unreadable: rerun the grid study",
        ),
    ],
    ids=["failed_stage", "unreadable_meta"],
)
def test_a_failed_stage_or_unreadable_record_is_unavailable(
    tmp_path, monkeypatch, files, reason
):
    _write(tmp_path, **files)
    project = _project(monkeypatch, tmp_path)
    assert sources.read(project, "GC-08") == ("unavailable", None)
    with pytest.raises(S.SstiSourceUnavailable) as caught:
        S.gc08_tables(project)
    assert str(caught.value) == reason


# ── GC-08c: the pack's note texts and its unreadable inputs ───────────────────

PLANT = "S_plant is the sum at the bus (conservative)"


def test_a_note_every_uif_row_shares_prints_once_in_the_caption(tmp_path, monkeypatch):
    # GC-08c item 6 (GK A2 on #1879, Q1 (A)): the shared clause leaves the Note column for the caption
    uif = [{**r, "note": PLANT} for r in _uif_table()]
    _write(tmp_path, uif_rows=uif)
    rows, _ = _card(tmp_path)
    _, t = _pack(_project(monkeypatch, tmp_path))
    assert t["ssti_uif"].columns == UIF_HEAD[:-1]
    assert t["ssti_uif"].rows == [
        ["MV", "max", "GAS", "0.25", "0.1", "warn"],
        ["MV", "min", "GAS", "0.125", "0.1", "warn"],
    ]
    assert t["ssti_uif"].caption == (
        f"{rows['ssti_uif']['note']} Every row: {PLANT}. {SAVED}"
    )


def test_a_note_only_some_uif_rows_carry_stays_in_the_note_column(
    tmp_path, monkeypatch
):
    # GC-08c item 6: the shared clause goes to the caption once; a row's own clause stays on its row
    uif = [{**r, "note": PLANT} for r in _uif_table()]
    uif[1] = {**uif[1], "note": f"{PLANT}; SC_i above SC_tot: taken as SC_tot"}
    _write(tmp_path, uif_rows=uif)
    _, t = _pack(_project(monkeypatch, tmp_path))
    assert t["ssti_uif"].columns == UIF_HEAD
    assert [r[-1] for r in t["ssti_uif"].rows] == [
        "",
        "SC_i above SC_tot: taken as SC_tot",
    ]
    assert t["ssti_uif"].caption.count(PLANT) == 1


def test_the_threshold_column_shows_the_limit_the_run_judged_on(tmp_path, monkeypatch):
    # GC-08c item 10 (GK A2 N4): the meta's limit, with the row whose own threshold differs flagged
    uif = _uif_table()
    uif[1] = {**uif[1], "threshold": 0.2}
    _write(tmp_path, uif_rows=uif)
    _, t = _pack(_project(monkeypatch, tmp_path))
    assert [r[4] for r in t["ssti_uif"].rows] == ["0.1", "0.1"]
    # GK A2 C4: the verdict follows the shown limit: 0.125 is over 0.1, though under the table's 0.2
    assert [r[5] for r in t["ssti_uif"].rows] == ["warn", "warn"]
    assert [r[-1] for r in t["ssti_uif"].rows] == [
        "",
        "the run's table gives threshold 0.2",
    ]


@pytest.mark.parametrize("own", [0.1, 0.2, " "])
def test_with_no_limit_read_a_row_adds_no_threshold_clause(own):
    # GC-08c item 10: no limit to compare against, so nothing to flag
    assert S._own_threshold(own, None) == ""


@pytest.mark.parametrize("on", [(0, 1), (1,)], ids=["every_row", "some_rows"])
def test_the_assumed_threshold_shows_on_every_row_that_uses_it(
    tmp_path, monkeypatch, on
):
    # GC-08c item 2 (UX): "assumed screening value" stays visible: once in the caption when every row
    # uses it, else on each row that does, never folded into the caption
    from gridspine.static.ssti_uif import NO_THRESHOLD

    uif = _uif_table()
    for i in on:
        uif[i] = {**uif[i], "note": NO_THRESHOLD}
    _write(tmp_path, uif_rows=uif)
    _, t = _pack(_project(monkeypatch, tmp_path))
    table = t["ssti_uif"]
    if on == (0, 1):
        assert (
            f"Every row: {NO_THRESHOLD[0].upper()}{NO_THRESHOLD[1:]}." in table.caption
        )
        assert table.columns == UIF_HEAD[:-1]
    else:
        assert NO_THRESHOLD not in table.caption
        assert [r[-1] for r in table.rows] == ["", NO_THRESHOLD]


def test_the_saved_project_line_reads_as_two_sentences():
    # GC-08c item 11 (UX): two sentences, no "; " chain. The pack builder renders a table from its
    # caption alone, so the line is the caption's last sentence (GK A2 C1, fallback path)
    assert S.SAVED_READ == (
        "Read from the saved project. The scorecard also shows unsaved edits."
    )


def test_each_gc08_caption_says_it_read_the_saved_project(tmp_path, monkeypatch):
    # GC-08c item 11 (GK A2 N5): the pack reads the saved project and says so
    _write(tmp_path, subsync=_sub_meta("flag"))
    _, t = _pack(_project(monkeypatch, tmp_path))
    rows, _ = _card(tmp_path)
    assert [x.caption for x in t.values()] == [
        f"{rows['ssti_uif']['note']} {SAVED}",
        f"{rows['subsync_series_resonance']['note']} {SAVED}",
    ]


UNREADABLE = "The SSTI screens' record is unreadable: rerun the grid study"


@pytest.mark.parametrize(
    "bad, good, ids",
    [
        ("uif", "subsync", ("ssti_uif", "subsync_series_resonance")),
        ("subsync", "uif", ("subsync_series_resonance", "ssti_uif")),
    ],
    ids=["uif_bad", "subsync_bad"],
)
@pytest.mark.parametrize("raw", [[1], "x"], ids=["list", "text"])
def test_one_screen_record_that_is_not_a_record_blanks_that_table_alone(
    tmp_path, monkeypatch, bad, good, ids, raw
):
    # GC-08c item 9 (GK A2 N3, ruling (7)): the card and the pack read one predicate
    # (``grid_readiness.ssti_record``); the bad screen's table is empty with the card's reason, never rows
    # all "not judged", and the other screen stays judged in both
    _write(tmp_path, **{"subsync": _sub_meta("flag"), bad: raw})
    rows, _ = _card(tmp_path)
    state, t = _pack(_project(monkeypatch, tmp_path))
    bad_id, good_id = ids
    assert rows[bad_id]["verdict"] == "unknown"
    assert rows[bad_id]["note"].startswith(UNREADABLE)
    assert rows[good_id]["verdict"] == "warn"
    assert state == "present"
    assert t[bad_id].rows == [] and t[bad_id].caption == _saved(rows[bad_id]["note"])
    assert t[good_id].rows and t[good_id].caption.startswith(rows[good_id]["note"])
    verdicts = {r[5 if good_id == "ssti_uif" else 6] for r in t[good_id].rows}
    assert "warn" in verdicts and "not judged" not in verdicts


def test_both_screen_records_unreadable_is_unavailable(tmp_path, monkeypatch):
    # GC-08c item 9: nothing readable at all reads unavailable
    _write(tmp_path, uif=[1], subsync=[1])
    project = _project(monkeypatch, tmp_path)
    assert sources.read(project, "GC-08") == ("unavailable", None)
    with pytest.raises(S.SstiSourceUnavailable) as caught:
        S.gc08_tables(project)
    assert str(caught.value) == UNREADABLE


def test_a_record_path_that_is_a_directory_is_unavailable(tmp_path, monkeypatch):
    # GC-08c item 8 (GK A2 N2)
    from services import campus_electrical_service as ce

    _write(tmp_path)
    meta = tmp_path / "campus_electrical" / "run" / ce.SSTI_SCREENS_META
    meta.unlink()
    meta.mkdir()
    project = _project(monkeypatch, tmp_path)
    assert sources.read(project, "GC-08") == ("unavailable", None)


def _damage(hub, damage):  # noqa: F811
    import json

    from services import campus_electrical_service as ce
    from services import project_registry

    d = project_registry.project_dir(hub)
    (d / ce.SUBDIR).mkdir(exist_ok=True)
    if damage in ("settings_list", "unknown_profile"):
        # damage to the last run's settings matters only with no grid code set (GRID-04): the shared hub
        # fixture sets one so the TRGC chain applies, and reads of the pack stay open without it
        from services import grid_code_setting

        (d / ce.SUBDIR / grid_code_setting.GRID_CODE_FILE).unlink(missing_ok=True)
    if damage == "settings_list":
        (d / ce.SUBDIR / ce.SETTINGS_FILE).write_text("[1]")
    elif damage == "unknown_profile":
        (d / ce.SUBDIR / ce.SETTINGS_FILE).write_text(
            json.dumps({"profile": "no-such-code"})
        )
    else:
        (d / ce.NETWORK_FILE).write_bytes(b"not a netcdf file")
    return d


DAMAGE = ["settings_list", "unknown_profile", "corrupt_network"]


@pytest.mark.parametrize("damage", DAMAGE)
def test_unreadable_inputs_before_the_stage_read_pending(hub, damage):  # noqa: F811
    # GC-08c item 7 (GK A2 N1): no stage has run, so GC-08 is pending, never unavailable with a traceback
    _damage(hub, damage)
    assert sources.read(hub, "GC-08") == ("pending", None)
    # the pending reason still names what could not be read (GK A2 C3)
    reason = G.ssti_screens_for(hub)["read"]["reason"]
    assert reason.startswith(
        "No grid study with the SSTI screens yet: run the grid study. "
    )
    assert (
        "Unknown grid-code profile 'no-such-code'" in reason
        if damage == "unknown_profile"
        else "The saved project's settings or network could not be read (" in reason
    )
    assert "Traceback" not in reason and "/" not in reason


@pytest.mark.parametrize(
    "damage, reason",
    [
        (
            "settings_list",
            "the saved project's settings or network could not be read (AttributeError)",
        ),
        ("unknown_profile", "unknown grid-code profile 'no-such-code'; known "),
        (
            "corrupt_network",
            "the saved project's settings or network could not be read (",
        ),
    ],
    ids=DAMAGE,
)
def test_unreadable_inputs_after_the_stage_give_a_plain_reason(hub, damage, reason):  # noqa: F811
    # GC-08c item 7: after a run, the pack names what it could not read
    _write(_damage(hub, damage))
    assert sources.read(hub, "GC-08") == ("unavailable", None)
    with pytest.raises(S.SstiSourceUnavailable) as caught:
        S.gc08_tables(hub)
    said = str(caught.value)
    assert said.startswith(f"The SSTI screens cannot be judged: {reason}")
    assert "Traceback" not in said and "/" not in said


def test_a_blank_http_message_falls_back_to_the_plain_reason():
    # mutants.py survivor grid_readiness.py:3000: a blank message is no reason
    from fastapi import HTTPException

    exc = HTTPException(status_code=422, detail={"message": "  "})
    assert G._inputs_reason(exc) == (
        "the saved project's settings or network could not be read (HTTPException)"
    )


def test_the_resonance_note_column_names_no_engine_field_key(tmp_path, monkeypatch):
    # GC-08c (UX): the pack says the missing normal case in words, as the scorecard does; the clause every
    # row shares and the caption already says is not repeated
    from gridspine.static.harmonic_scan import NO_NORMAL

    res = _undecided_rows(f"{NO_NORMAL}; the TSP's data") + _undecided_rows(
        "the TSP's data"
    )
    _write(tmp_path, subsync=_sub_meta("not evaluated"), resonance=res)
    rows, _ = _card(tmp_path)
    _, t = _pack(_project(monkeypatch, tmp_path))
    table = t["subsync_series_resonance"]
    assert table.columns == RES_HEAD
    assert [r[-1] for r in table.rows] == [
        "no normal short-circuit level is entered, so the normal case is not scanned",
        "",
    ]
    assert table.caption == _saved(rows["subsync_series_resonance"]["note"])
    assert "pcc." not in table.caption


def test_a_resonance_note_every_row_shares_prints_once(tmp_path, monkeypatch):
    # GC-08c (UX 39): the resonance table follows the UIF table's shared-clause rule
    res = _undecided_rows("the TSP's data") * 2
    res[1] = {**res[1], "case": "min"}
    _write(tmp_path, subsync=_sub_meta("not evaluated"), resonance=res)
    rows, _ = _card(tmp_path)
    _, t = _pack(_project(monkeypatch, tmp_path))
    table = t["subsync_series_resonance"]
    # the caption (the card's note) already says it, so no "Every row:" line repeats it, and no Note column
    assert table.columns == RES_HEAD[:-1]
    assert table.caption == _saved(rows["subsync_series_resonance"]["note"])
    assert "Every row" not in table.caption


def test_no_gc08_caption_chains_clauses_with_semicolons(tmp_path, monkeypatch):
    # GC-08c (UX 39): captions are short sentences
    from gridspine.static.harmonic_scan import NO_NORMAL

    res = _undecided_rows(f"{NO_NORMAL}; the TSP's data; a third reason")
    _write(tmp_path, subsync=_sub_meta("not evaluated"), resonance=res)
    _, t = _pack(_project(monkeypatch, tmp_path))
    assert all("; " not in x.caption for x in t.values())


def _undecided_rows(note):
    return [
        {
            "case": "max",
            "kind": "series resonance",
            "verdict": "not evaluated",
            "note": note,
            "margin_hz": float("nan"),
        }
    ]


def test_a_band_only_pass_shows_its_band_rows_not_judged(tmp_path, monkeypatch):
    """GC-08d2 (GK A2 H4): a run whose only series rows are far-side band rows passes on the card, its value
    saying no series resonance lies in the band; the pack shows those rows not judged under that pass, its caption the card's own note."""
    _write(tmp_path, subsync=_sub_meta("clear"), resonance=[_band_clear_row()])
    row = _card(tmp_path)[0]["subsync_series_resonance"]
    assert (row["verdict"], row["project_value"]) == ("pass", G.SUBSYNC_NO_RESONANCE)
    _, t = _pack(_project(monkeypatch, tmp_path))
    table = t["subsync_series_resonance"]
    assert [r[6] for r in table.rows] == ["not judged"]
    assert table.caption.startswith(row["note"].removesuffix(f" {G.SSTI_SCREENING}"))
    assert "no torsional margin" not in table.caption
    _no_repr(t)
