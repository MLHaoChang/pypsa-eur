# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""DC 14 S3 readers: DUs in service per phase, the scorecard's ``dc_layout``
key and the report's layout tables, and the no-layout literals taken on
master (ruling #1773 W1, standing ruling 6)."""

from __future__ import annotations

import hashlib
import io
import json
import types

import pandas as pd
import pytest

import project_templates.eh_templates as T
from services import dc_layout as L
from services import equipment_schedule as es
from services.adequacy import grid_readiness as G
from services.reports import chapters as C
from services.reports import evidence as E
from tests.test_equipment_schedule import _run
from tests.test_report_grid_readiness import _collect, _scorecard

# ── DUs in service per phase (owner C5, GK A (54) Q3) ────────────────────────


def test_the_build_out_phase_has_every_unit_and_earlier_phases_fewer():
    assert L.in_service(5, [12.0, 24.0, 36.0]) == [2, 4, 5]


def test_drawn_units_carry_build_out_over_n():
    # du_it_mw 30 at 100 MW gives N = 4 of 25 MW each: a 30 MW phase needs 2.
    assert L.in_service(4, [30.0, 100.0]) == [2, 4]


def test_the_exact_multiple_boundary_uses_the_shared_tolerance():
    # 40 MW over 4 units: 10 MW each. 20 MW is exactly 2 units.
    assert L.in_service(4, [20.0, 40.0]) == [2, 4]
    assert L.in_service(4, [20.0 + L.TOL / 2, 40.0]) == [2, 4]
    assert L.in_service(4, [20.0 + 2 * L.TOL, 40.0]) == [3, 4]
    assert L.TOL == 1e-9


@pytest.mark.parametrize("n", [1, 3, 7, 13, 99])
def test_the_build_out_phase_is_exactly_n_whatever_the_float(n):
    assert L.in_service(n, [0.1, 1.3, 36.7])[-1] == n


# ── the scorecard's key ──────────────────────────────────────────────────────


def _block(tid, body):
    return T.dc_load_meta(tid, T.dc_load_spec(tid, body))


#: The template's default layout, with the critical share it had when ``STAGED`` was taken.
STAGED_BODY = {"layout": {}, "critical_share": 0.75}

STAGED = {
    "du_count": 5,
    "du_count_source": "compute group",
    "rows": [
        {
            "unit": "du",
            "class": "compute",
            "count": 2,
            "mva": 4.0,
            "lv_kv": 0.48,
            "peak_mw": 6.899,
            "loading_pct": 90.8,
            "count_source": "derived",
        },
        {
            "unit": "du",
            "class": "support",
            "count": 1,
            "mva": 2.0,
            "lv_kv": 0.415,
            "peak_mw": 0.207,
            "loading_pct": 10.9,
            "count_source": "derived",
        },
        {
            "unit": "du",
            "class": "chillers",
            "count": 1,
            "mva": 4.0,
            "lv_kv": 4.16,
            "peak_mw": 1.345,
            "loading_pct": 35.4,
            "count_source": "derived",
        },
        {
            "unit": "du",
            "class": "mechanical",
            "count": 1,
            "mva": 1.5,
            "lv_kv": 0.415,
            "peak_mw": 0.517,
            "loading_pct": 36.3,
            "count_source": "derived",
        },
        {
            "unit": "core",
            "class": "support",
            "count": 2,
            "mva": 2.0,
            "lv_kv": 0.415,
            "peak_mw": 2.462,
            "loading_pct": 64.8,
            "count_source": "derived",
        },
        {
            "unit": "core",
            "class": "mechanical",
            "count": 1,
            "mva": 1.5,
            "lv_kv": 0.415,
            "peak_mw": 0.287,
            "loading_pct": 20.2,
            "count_source": "derived",
        },
    ],
    "n1_words": "One DU transformer out of service loses at most 1/5 of the IT load.",
    "in_service": [
        {"period": 2027, "it_mw": 12.0, "du_count": 2},
        {"period": 2030, "it_mw": 24.0, "du_count": 4},
        {"period": 2035, "it_mw": 36.0, "du_count": 5},
    ],
}


def test_the_staged_default_layout_report_whole_dict():
    assert L.report(_block("eh_datacenter_staged", STAGED_BODY)) == STAGED


def test_the_share_that_follows_the_it_load_moves_the_peaks_not_the_counts():
    """E6-04: the compute carries the IT load with its losses, the mechanical class the rest."""
    now = L.report(_block("eh_datacenter_staged", {"layout": {}}))
    assert [(r["unit"], r["class"], r["count"], r["mva"]) for r in now["rows"]] == [
        (r["unit"], r["class"], r["count"], r["mva"]) for r in STAGED["rows"]
    ]
    assert now["du_count"] == STAGED["du_count"]
    assert now["rows"] != STAGED["rows"]


def test_loading_is_peak_over_the_sizing_pf_rating():
    row = STAGED["rows"][0]
    assert L.SIZING_PF == 0.95
    assert row["loading_pct"] == round(
        100 * row["peak_mw"] / (2 * 4.0 * L.SIZING_PF), 1
    )


def test_digest_of_no_layout_is_none_and_of_a_layout_its_canonical_json():
    assert L.digest(None) is None
    assert L.digest({"b": 1, "a": 2}) == hashlib.sha256(b'{"a": 2, "b": 1}').hexdigest()


@pytest.mark.parametrize("block", [None, {}, {"envelope": {}}, {"spec": {}}])
def test_a_block_without_a_layout_spec_reports_nothing(block):
    assert L.report(block) is None


def test_a_single_phase_layout_has_no_per_phase_table():
    assert "in_service" not in L.report(_block("eh_datacenter", {"layout": {}}))


@pytest.mark.parametrize("body", [{}, {"layout": None}])
def test_no_layout_gives_no_key(body):
    assert L.report(_block("eh_datacenter", body)) is None
    inp = types.SimpleNamespace(meta={"dc_load": _block("eh_datacenter", body)})
    assert G._layout_key(inp) == {}
    assert G._layout_key(types.SimpleNamespace(meta={})) == {}


def test_a_layout_marker_gives_the_key():
    inp = types.SimpleNamespace(
        meta={"dc_load": _block("eh_datacenter_staged", STAGED_BODY)}
    )
    assert G._layout_key(inp) == {"dc_layout": STAGED}


def test_an_unreadable_marker_layout_is_said_not_dropped():
    block = _block("eh_datacenter", {"layout": {}})
    del block["layout"]
    assert L.report(block) == {"error": "the marker's layout cannot be read ('layout')"}


# ── the report ───────────────────────────────────────────────────────────────


def test_the_layout_word_maps_whole_dict_with_a_plain_fallback():
    assert C.LAYOUT_CLASS_WORDS == {
        "compute": "Compute",
        "support": "Support",
        "chillers": "Chillers",
        "mechanical": "Mechanical",
    }
    assert C.LAYOUT_UNIT_WORDS == {"du": "Each deployment unit", "core": "Core unit"}
    lay = {**STAGED, "rows": [{**STAGED["rows"][0], "class": "pumps", "unit": "hall"}]}
    ev = _collect(grid_readiness={**_scorecard(), "dc_layout": lay})
    assert ev.tables[C.CAMPUS_LAYOUT].rows[0][:2] == ["hall", "pumps"]


def test_the_chapter_shows_the_layout_tables_and_sentence():
    ev = _collect(grid_readiness={**_scorecard(), "dc_layout": STAGED})
    t = ev.tables[C.CAMPUS_LAYOUT]
    assert t.columns == ["Unit", "Class", "Transformers", "LV", "Peak", "Loading"]
    assert t.rows[0] == [
        "Each deployment unit",
        "Compute",
        "2 × 4 MVA",
        "0.48 kV",
        "6.899 MW",
        "90.8 %",
    ]
    assert t.rows[4][:2] == ["Core unit", "Support"]
    assert t.caption == (
        "Campus layout (deployment units, DU): 5 DUs and a core unit "
        "(loading is peak over count × MVA × 0.95)"
    )
    p = ev.tables[C.CAMPUS_LAYOUT_PHASES]
    assert p.rows == [
        ["2027", "12 MW", "2"],
        ["2030", "24 MW", "4"],
        ["2035", "36 MW", "5"],
    ]
    assert p.caption == "Deployment units in service per phase"
    assert "Grid readiness — " + STAGED["n1_words"] in ev.required_disclosures
    # Both sit in the grid-readiness chapter, by their source path.
    for tid in (C.CAMPUS_LAYOUT, C.CAMPUS_LAYOUT_PHASES):
        assert ev.tables[tid].source_path.startswith(f"/sections/{C.GRID_READINESS}/")


def test_an_unreadable_layout_is_a_disclosure_not_a_table():
    ev = _collect(grid_readiness={**_scorecard(), "dc_layout": {"error": "x"}})
    assert C.CAMPUS_LAYOUT not in ev.tables
    assert (
        "Grid readiness — the campus layout is not shown: x." in ev.required_disclosures
    )


# ── no-layout literals taken on master 7e895388 ──────────────────────────────


def test_a_no_layout_report_keeps_its_evidence_hash():
    ev = _collect(grid_readiness=_scorecard())
    assert E.evidence_hash(ev) == (
        "e1f31964ca30516360ba4ba34fe67198af29dfc891400cf7f9cac78f14d7f179"
    )
    assert C.CAMPUS_LAYOUT not in ev.tables


def _without_the_bay_rule(out):
    """The schedule as it was before E6-10, each difference checked on the way."""
    count = next(
        a for a in out["assumptions"] if str(a["value"]).startswith("one per conn")
    )
    assert count["value"] == (
        "one per connection, more where its current is above the bay's rated current"
    )
    count["value"] = "one per connection at the bus"
    # three prices: 110 kV, and at 20 kV the switchgear for 25 and for 31.5 kA
    new = (
        *["bay_rated_current"] * 2,
        *["bay_price"] * 3,
        "capacitor_overcurrent",
    )
    assert tuple(a["name"] for a in out["assumptions"] if a["name"] in new) == new
    out["assumptions"] = [a for a in out["assumptions"] if a["name"] not in new]

    bus = {
        r["location"].split()[0]: r for r in out["rows"] if r["kind"] == "switchgear"
    }
    assert {b: r["quantity"] for b, r in bus.items()} == {
        "PCC": 3,  # two transformers and the grid connection
        "MV1": 5,  # two transformers, the cable, the battery, the compensation
        "MV2": 4,  # the cable, the genset, two for the load
    }
    assert bus["PCC"]["capex_eur"] == 1_030_800.0
    bus["PCC"] |= {"quantity": 2, "capex_eur": 687_200.0}
    for b, said in {
        "MV1": " 1 of the bays is for the compensation in this schedule.",
        "MV2": " “DC_LOAD” has 2 bays: 1,800 A with the 20 % margin, above the 1,250 A of one bay. Bays side by side "
        "share the current only when each has its own cable.",
    }.items():
        assert bus[b]["governing"].endswith(said)
        bus[b]["governing"] = bus[b]["governing"].removesuffix(said)


def test_a_no_layout_schedule_keeps_its_json_and_workbook(tmp_path):
    out = es.build(_run(tmp_path))
    # DC review 08: a run with no filter design says so (es.FILTER_NOT_RUN); the only change from the
    # placeholder this pin held ("not sized yet: filter sizing is not part of this study").
    # LG-05 PR2 (GK A R3): the one further change is the assumption row naming the cable resistance
    # the voltage drop used (cable_r_basis); every other byte is master 8c8610df's.
    # E2-10: two assumptions are shown in percent, as the study settings take them; nothing else changed.
    then = {"derating": ("Derating", 0.8), "margin": ("Margin", 0.2)}
    shown = {a["name"]: (a["label"], a["value"], a["unit"]) for a in out["assumptions"]}
    assert shown["derating"] == ("Usable cable current", 80.0, "% of rated")
    assert shown["margin"] == ("Design margin", 20.0, "%")
    for a in out["assumptions"]:
        if a["name"] in then:
            a["label"], a["value"] = then[a["name"]]
            a["unit"] = ""
    # E6-10: the bays follow one rule (`gridspine.static.campus_bays`): the grid connection has a bay, the runs of a
    # cable share one, a load above a bay's rated current gets a second. The assumptions behind it are shown,
    # and the reasons; nothing else changed.
    _without_the_bay_rule(out)
    # E9-01: the cables are judged at every hour, so the sentence on their design cases changed; nothing else did.
    now, then = "Every hour of the study, intact", "The study's selected hours, intact"
    text = json.dumps(out, sort_keys=True)
    assert text.count(now) == 1
    assert hashlib.sha256(text.replace(now, then).encode()).hexdigest() == (
        "daf433695dd74c30efc6de9c2f9d90a0ebb62fe296a66f6a24ce728f58f7f183"
    )
    # openpyxl stamps the file's creation time, so the bytes differ run to run:
    # the pin is on every cell of both sheets (LG-05 PR2: plus the cable_r_basis assumption row).
    sheets = pd.read_excel(io.BytesIO(es.to_xlsx(out)), sheet_name=None)
    cells = "".join(k + v.to_csv(index=False) for k, v in sheets.items())
    assert cells.count(now) == 1
    cells = cells.replace(now, then)
    assert hashlib.sha256(cells.encode()).hexdigest() == (
        "4c40d43b9c945456697ff545ab6e9f06c360bc79a4ed393f3df524229a83601d"
    )


@pytest.mark.parametrize(
    "du_it_mw, n",
    [(4.5, 8), (36 / 7, 7)],  # 36 MW of IT at the template's single phase
)
def test_the_one_transformer_out_share_is_the_project_s_own(du_it_mw, n):
    r = L.report(_block("eh_datacenter", {"layout": {"du_it_mw": du_it_mw}}))
    assert r["du_count"] == n
    assert r["n1_words"] == (
        f"One DU transformer out of service loses at most 1/{n} of the IT load."
    )


def test_a_one_du_campus_says_so_not_one_over_one():
    r = L.report(
        _block(
            "eh_datacenter",
            {
                "layout": {
                    "du_count": 1,
                    "classes": {
                        "compute": {"mva": 50.0},
                        "support": {},
                        "chillers": {},
                        "mechanical": {},
                    },
                }
            },
        )
    )
    assert r["du_count"] == 1
    assert r["n1_words"] == (
        "One DU transformer out of service can lose the whole IT load: the campus has one DU."
    )


def test_the_layout_tables_figures_are_right_aligned_and_words_left():
    from services.reports import assemble

    cols = ["Unit", "Class", "Transformers", "LV", "Peak", "Loading"]
    assert assemble._right_columns(C.CAMPUS_LAYOUT, cols) == [2, 3, 4, 5]
    cols = ["Period", "IT", "Deployment units in service"]
    assert assemble._right_columns(C.CAMPUS_LAYOUT_PHASES, cols) == [1, 2]


def _card(tmp_path, body):
    """The scorecard of the DC template with ``body``'s ``dc_load`` marker."""
    tid = "eh_datacenter_staged"
    n = T.BUILDERS[tid]()
    T.write_sidecars(tmp_path, tid)
    meta = json.loads((tmp_path / "eh_template.json").read_text())
    meta["dc_load"] = _block(tid, body)
    (tmp_path / "eh_template.json").write_text(json.dumps(meta))
    return G.grid_readiness(tmp_path, n, "eu_rfg_dcc_ce")


def test_a_no_layout_scorecard_has_no_layout_key(tmp_path):
    assert "dc_layout" not in _card(tmp_path, {})


def test_the_layout_reaches_the_docx_through_the_scorecard(tmp_path):
    import docx

    from services.reports import assemble, docx_writer

    card = _card(tmp_path, STAGED_BODY)
    assert card["dc_layout"] == STAGED
    assert card["envelope"] is True  # the key beside it is as before
    ev = _collect(grid_readiness=card)
    doc = assemble.evidence_only_document(ev, title="t", report_id="r", figure_pngs={})
    sec = next(s for s in doc.sections if s.section_id == C.GRID_READINESS)
    ids = [getattr(b, "table_id", None) for b in sec.blocks]
    assert (
        ids.index(C.GRID_READINESS)
        < ids.index(C.CAMPUS_LAYOUT)
        < ids.index(C.CAMPUS_LAYOUT_PHASES)
    )
    out = docx.Document(
        io.BytesIO(docx_writer.render_document_docx(doc, figure_bytes={}))
    )
    cells = [c.text for t in out.tables for row in t.rows for c in row.cells]
    assert "2 × 4 MVA" in cells and "Each deployment unit" in cells
    text = "\n".join(p.text for p in out.paragraphs)
    assert "Campus layout (deployment units, DU): 5 DUs and a core unit" in text
    assert "One DU transformer out of service loses at most 1/5 of the IT load." in text
