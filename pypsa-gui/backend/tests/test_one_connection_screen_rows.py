# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The scorecard and the report pack on a run whose project does not say whether
two opposite links are one connection (integrated design, issue 24): the
voltage-stability margin and the sub-synchronous screens read unknown where
they would pass, and what is flagged stays, with the reason.
"""

import json

import pandas as pd
import pytest

from services import campus_electrical_service as ce
from services.adequacy import grid_readiness as G
from services.grid_compliance import ssti_source
from services.solver import load_smoothing
from tests import test_grid_readiness_ssti as S
from tests import test_grid_readiness_voltage_stability as V

REASON = "the project does not say whether the links “grid_export” and “grid_import” are one connection."
SAID = {
    "unstated_connections": {"reason": REASON, "links": ["grid_export", "grid_import"]}
}


def _say(d, meta_file):
    """Add what the run recorded to a screen's hand-written record."""
    path = d / "campus_electrical" / "run" / meta_file
    path.write_text(json.dumps(json.loads(path.read_text()) | SAID))


def _open(row):
    assert row["verdict"] == "unknown" and row["project_value"] is None
    assert row["note"].startswith(f"Not judged: {REASON}")
    assert (row["target"]["entity"], row["target"]["field"]) == (
        "grid_export",
        "physical_connection",
    )


def _kept(row, value):
    assert row["verdict"] == "warn" and row["project_value"] == pytest.approx(value)
    assert (
        row["note"].startswith(f"{G.SPLIT_SCREEN_NOTE}{REASON} ")
        and row["target"]["field"] == "physical_connection"
    )


def test_a_voltage_stability_margin_does_not_pass_and_a_low_one_stays(tmp_path):
    V._write(tmp_path, [V._period(margin_pct=1.0)])
    pv, qv, _ = V._vs(tmp_path)
    assert (pv["verdict"], qv["verdict"]) == ("warn", "pass")
    _say(tmp_path, ce.VOLTAGE_STABILITY_META)
    pv, qv, _ = V._vs(tmp_path)
    _kept(pv, 1.0)
    _open(qv)
    assert "project_value_is_lower_bound" not in qv


def _uif(grid, island):
    """(record, table) as ``ssti_screens_campus`` writes them on such a run: a UIF over 0.1 flags, a lower one is
    not evaluated."""
    rows = S._uif_table(grid)[:2]
    rows += [
        {**r, "role": G.UIF_ROLE_ISLAND, "case": f"island {r['case']}"}
        for r in S._uif_table(island)[:2]
    ]
    for r in rows:
        r["verdict"] = "flag" if r["uif"] > 0.1 else "not evaluated"
    said = ["flag" if v > 0.1 else "not evaluated" for v in (grid, island)]
    return S._uif_meta(said[0], grid) | {
        "island_verdict": said[1],
        "island_worst_uif": island,
    }, rows


@pytest.mark.parametrize(
    ("grid", "island"), [(0.05, 0.02), (0.25, 0.02), (0.05, 0.4), (0.25, 0.4)]
)
def test_a_flag_of_either_state_is_kept_and_no_interaction_factor_clears(
    tmp_path, monkeypatch, grid, island
):
    record, rows = _uif(grid, island)
    S._write(tmp_path, uif=record, uif_rows=rows)
    _say(tmp_path, ce.SSTI_SCREENS_META)
    card, _ = S._card(tmp_path)
    flagged = [r["uif"] for r in rows if r["verdict"] == "flag"]
    if not flagged:
        _open(card[G.SSTI_UIF])
    else:
        _kept(card[G.SSTI_UIF], max(flagged))
    # the report pack judges no other row a pass
    read = G._ssti_read(tmp_path)
    table = ssti_source._uif_table(card[G.SSTI_UIF], read["uif"], "grid", "x")
    verdicts = [r[ssti_source.UIF_COLUMNS.index("Verdict")] for r in table.rows]
    assert len(verdicts) == len(rows) and verdicts.count("warn") == len(flagged)
    assert set(verdicts) <= {"warn", ssti_source.NOT_JUDGED}


@pytest.mark.parametrize("flagged", [False, True])
def test_a_series_resonance_flag_is_kept_and_none_clears(tmp_path, flagged):
    rows = S._resonance(margins=(0.4, 3.0) if flagged else (3.0,))
    for r in rows[:-1]:
        if r["margin_hz"] > 1.0:
            r.update(
                verdict="not evaluated",
                margin_hz=float("nan"),
                note=ce.cs.SCREEN_UNJUDGED_NOTE,
            )
    S._write(
        tmp_path,
        subsync=S._sub_meta("flag" if flagged else "not evaluated"),
        resonance=rows,
    )
    _say(tmp_path, ce.SSTI_SCREENS_META)
    row = S._card(tmp_path)[0][G.SUBSYNC_SR]
    if flagged:
        _kept(row, 0.4)
    else:
        _open(row)


def test_a_run_from_before_the_question_was_asked_passes_no_screen(
    tmp_path, monkeypatch
):
    V._write(tmp_path)
    S._write(
        tmp_path,
        uif=S._uif_meta("clear", 0.05),
        uif_rows=S._uif_table(0.05),
        subsync=S._sub_meta("clear"),
        resonance=S._resonance((3.0,), "clear"),
    )
    rows = S._card(tmp_path)[0]
    ids = (*V.IDS, G.SSTI_UIF, G.SUBSYNC_SR)
    assert {rows[i]["verdict"] for i in ids} == {"pass"}
    monkeypatch.setattr(ce, "unstated_not_recorded", lambda run: True)
    rows = S._card(tmp_path)[0]
    for i in ids:
        assert (
            rows[i]["verdict"] == "unknown"
            and ce.UNSTATED_NOT_RECORDED in rows[i]["note"]
        )


def test_a_run_from_before_the_question_was_asked_keeps_its_low_margins(
    tmp_path, monkeypatch
):
    V._write(tmp_path, [V._period(margin_pct=1.0, q=-1.0)])
    monkeypatch.setattr(ce, "unstated_not_recorded", lambda run: False)
    before = V._vs(tmp_path)[:2]
    monkeypatch.setattr(ce, "unstated_not_recorded", lambda run: True)
    assert "pass" not in {row["verdict"] for row in before}
    assert V._vs(tmp_path)[:2] == before


@pytest.mark.parametrize("lost", ["record", "table", "column"])
def test_a_defect_in_the_interaction_factor_blanks_its_own_row_only(tmp_path, lost):
    record, rows = _uif(0.05, 0.02)
    if lost == "column":
        rows = [{k: v for k, v in r.items() if k != "uif"} for r in rows]
    S._write(
        tmp_path,
        uif="lost" if lost == "record" else record,
        uif_rows=None if lost == "table" else rows,
        subsync=S._sub_meta("clear"),
        resonance=S._resonance((3.0,), "clear"),
    )
    _say(tmp_path, ce.SSTI_SCREENS_META)
    card = S._card(tmp_path)[0]
    assert card[G.SSTI_UIF]["verdict"] == "unknown"
    assert card[G.SSTI_UIF]["project_value"] is None
    _open(card[G.SUBSYNC_SR])


def test_a_torsional_band_that_is_not_judged_is_not_evaluated_and_says_why():
    band = {
        "emt": False,
        "not_judged": f"Not judged: {REASON}",
        "basis": "no_row",
        "resonance_unread": True,
    }
    assert load_smoothing.band_gate(band, []) == ("not_evaluated", band["not_judged"])
    assert load_smoothing.band_gate(band | {"emt": True}, [])[0] == "emt"


def test_the_stage_records_the_open_question(tmp_path, monkeypatch):
    """The stage's record carries the reason the scorecard reads."""
    from gridspine.static.ssti_uif import UifStudy

    study = UifStudy(
        rows=pd.DataFrame(), verdict="not evaluated", worst_uif=0.05, notes=[]
    )
    out = ce.cs.SstiScreens(
        uif=study,
        subsync=ce.cs.SstiScreens,
        subsync_verdict="not evaluated",
        threshold=0.1,
        uif_threshold=[],
        clearance_hz=1.0,
        subsync_clearance=[],
        unstated=SAID,
    )
    out.subsync.notes = []
    monkeypatch.setattr(ce.cs, "ssti_screens_campus", lambda *a: out)
    ce._ssti_screens(tmp_path, "generic_assumed", ())
    assert (
        json.loads((tmp_path / ce.SSTI_SCREENS_META).read_text())[
            "unstated_connections"
        ]
        == SAID["unstated_connections"]
    )


def test_a_resonance_row_does_not_repeat_that_no_normal_case_was_given():
    from gridspine.static.harmonic_scan import NO_NORMAL

    said = ce.cs.SCREEN_UNJUDGED_NOTE
    assert ce._no_repeat({"note": f"{said}; {NO_NORMAL}"}) == {"note": said}
    assert ce._no_repeat({"note": NO_NORMAL}) == {"note": None}
    assert [ce._no_repeat({"note": x}) for x in ("other", None)] == [
        {"note": "other"},
        {"note": None},
    ]


def test_the_scan_shows_every_resonance_without_the_repeated_note(tmp_path):
    from gridspine.drivers import campus_study as cs
    from gridspine.static.harmonic_scan import NO_NORMAL

    pd.DataFrame(
        {"case": ["intact", "TR1 out"], "note": [f"high; {NO_NORMAL}", NO_NORMAL]}
    ).to_csv(tmp_path / cs.HARMONIC_RESONANCE_CSV, index=False)
    envelope = {c: [1.0] for c in ("h", "z_max_ohm", "x_min_ohm", "x_max_ohm")}
    pd.DataFrame(envelope).to_csv(tmp_path / cs.HARMONIC_ENVELOPE_CSV, index=False)
    (tmp_path / ce.HARMONIC_SCAN_META).write_text(json.dumps({"notes": [NO_NORMAL]}))
    scan = ce._harmonic_scan_results(tmp_path)
    assert scan["resonance"] == [
        {"case": "intact", "note": "high"},
        {"case": "TR1 out", "note": None},
    ]
    assert len(scan["notes"]) == 1


@pytest.mark.parametrize("judged", [False, True])
def test_the_filter_design_names_its_pairs_only_where_it_is_not_judged(
    tmp_path, judged
):
    pair = ["grid_export", "grid_import"]
    manifest = {ce.cs.UNSTATED: {"a": pair, "b": pair}}
    (tmp_path / ce.cs.CAMPUS_MANIFEST).write_text(json.dumps(manifest))
    note = "designed for order 5" if judged else f"{ce.cs.UNJUDGED_NOTE}{REASON}"
    results = {"harmonic_filter": {"rows": [{"note": note}]}}
    design = ce._links_reason(tmp_path, results)["harmonic_filter"]
    assert design.get("open_links") == (None if judged else [pair])


def test_a_run_without_an_investment_or_a_filter_design_only_gets_the_reason(tmp_path):
    manifest = {ce.cs.UNSTATED: {"a": ["grid_export", "grid_import"]}}
    (tmp_path / ce.cs.CAMPUS_MANIFEST).write_text(json.dumps(manifest))
    bare = {"investment": None, "harmonic_filter": None}
    out = ce._links_reason(tmp_path, dict(bare))
    assert out.pop("links_reason") and out == bare
