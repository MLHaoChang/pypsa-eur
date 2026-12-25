# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The harmonic filter rows of the equipment schedule (DC review 08 PR2, GK A W1 and W3).

Only a chosen set builds: one row per branch, priced per fundamental Mvar from the pinned defaults-pack
row. An indicative best (IEEE 519 unknown) emits no row; the other states are one row with no rating and
no capex. The designs are the engine's own (``harmonic_filter.design``) on a one-bus site."""

from __future__ import annotations

import math
import hashlib
import json

import pandapower as pp
import pandas as pd
import pytest

from gridspine.static import harmonic_filter as hf
from gridspine.static import harmonics as hm
from services import campus_electrical_service as ce
from gridspine.templates.campus_assets import load_asset_library
from services import equipment_schedule as es
from services.library.defaults_pack.loader import load_defaults_pack
from tests.test_equipment_schedule import _run

PRICE = 18920.0  # EUR per fundamental Mvar, defaults pack 2026-12-18


def _site(source="", spectrum=None, bank_mvar=None, i_l=40.0, sk_max_mva=500.0):
    """The engine tests' one-bus site (``tests/gridspine/test_harmonic_filter.py``)."""
    net = pp.create_empty_network(sn_mva=100.0, f_hz=60.0)
    b = pp.create_bus(net, vn_kv=33.0, name="PoC")
    pp.create_ext_grid(
        net, b, s_sc_max_mva=800.0, s_sc_min_mva=500.0, rx_max=0.1, rx_min=0.1
    )
    if bank_mvar:
        pp.create_shunt(
            net, b, q_mvar=-bank_mvar, p_mw=0.0, step=1, max_step=1, name="C1"
        )
    units = pd.DataFrame(
        [
            {
                "unit": "drive",
                "poc": "PoC",
                "rated_mva": 20.0,
                "harmonic_source": source,
                "harmonic_spectrum": spectrum,
            }
        ]
    )
    return hf.Site(
        units=units,
        poc="PoC",
        sk_mva=500.0,
        i_l_mva=i_l,
        vn_kv=33.0,
        standard="ieee519-2014",
        net=net,
        poc_bus=b,
        cases={"max": (800.0, 0.1), "min": (500.0, 0.1)},
        buses=[("PoC", b, 33.0, None)],
        sk_max_mva=sk_max_mva,
        limits=hm.Limits(thd_pct=50.0),
    )


CHOSEN = dict(
    spectrum="5: 20, 6: 0.5, 7: 14"
)  # a single-tuned set is chosen; C-type sets are rejected
INDICATIVE = dict(
    bank_mvar=21.0, i_l=60.0, sk_max_mva=None
)  # no unit input: IEEE 519 unknown, a resonance near the 5th
NONE_NEEDED = dict(spectrum="5: 8, 7: 6")
NO_PASS = dict(source="6-pulse")


def _seal(run, state, **extra):
    """The record over the four tables as they are now (state, label, each table's sha256), as the stage
    leaves it."""
    files = {
        name: hashlib.sha256((run / name).read_bytes()).hexdigest()
        for name in ce.HARMONIC_FILTER_FILES
    }
    (run / ce.HARMONIC_FILTER_META).write_text(
        json.dumps({"state": state, "label": hf.LABEL, "files": files, **extra})
    )


def _write(run, design, state=None):
    """The four tables and the record, as the stage leaves them."""
    for name, df in zip(
        ce.HARMONIC_FILTER_FILES,
        (design.rows, design.branches, design.scan, design.envelope),
    ):
        df.to_csv(run / name, index=False)
    _seal(run, state or ce.filter_state(design.rows))


def _filters(tmp_path, design):
    run = _run(tmp_path)
    _write(run, design)
    out = es.build(run)
    return [r for r in out["rows"] if r["kind"] == "filter"], out["assumptions"]


def test_a_chosen_set_is_one_row_per_branch_priced_per_mvar(tmp_path):
    d = hf.design(_site(**CHOSEN))
    rows, assumptions = _filters(tmp_path, d)
    chosen = d.rows[d.rows["verdict"] == "chosen"].iloc[0]
    branches = d.branches[d.branches["candidate"] == chosen["candidate"]]
    assert len(rows) == len(branches) >= 1
    for r, b in zip(rows, branches.itertuples(index=False)):
        assert (r["asset"], r["location"], r["unit"], r["quantity"], r["source"]) == (
            f"{b.kind} filter, h {b.target_order:g}",
            "PoC",
            "Mvar",
            1,
            "computed",
        )
        assert r["rating"] == pytest.approx(b.q_mvar)
        assert r["capex_eur"] == pytest.approx(b.q_mvar * PRICE)
        assert r["library_id"] == "harmonic_filter.investment.overnight@2026-12-18"
        assert r["governing"].startswith(
            f"{chosen['trigger']}: tuned to h {b.h_n:.2f}, Q {b.quality:g}"
        )
        assert hf.C2_SPEC not in r["governing"]
        assert r["governing"].endswith(hf.NO_BACKGROUND)
    assert assumptions[-1] == {
        "applies_to": "filter",
        "name": "filter_price",
        "value": PRICE,
        "unit": "EUR/Mvar",
        "source": "assumed",
        "money_year": 2025,
        "pack": "2026-12-18",
        "label": "Harmonic filter price per Mvar",
    }


def test_the_price_is_the_pinned_pack_row():
    row = load_defaults_pack("2026-12-18").value(es.FILTER_PRICE_KEY)
    assert es._filter_price() == (row.value, row.money_year) == (PRICE, 2025)


def test_a_c_type_branch_shows_c2_volts_and_mvar_with_the_spec_verbatim(tmp_path):
    """W3. No fixture site chooses a C-type set, so a C-type candidate's own rows are marked chosen."""
    d = hf.design(_site(**CHOSEN))
    ct = d.branches.loc[d.branches["kind"] == "c-type", "candidate"].iloc[0]
    rows = d.rows.copy()
    rows["verdict"] = rows["candidate"].map(lambda c: "chosen" if c == ct else "reject")
    out, _ = _filters(tmp_path, type(d)(rows, d.branches, d.scan, d.envelope, None))
    b = d.branches[
        (d.branches["candidate"] == ct) & (d.branches["kind"] == "c-type")
    ].iloc[0]
    (r,) = [r for r in out if r["asset"].startswith("c-type")]
    assert r["governing"].endswith(
        f"; C2 {b['c2_v_rated_kv']:.2f} kV, {b['c2_q_rated_mvar']:.3f} Mvar: {hf.C2_SPEC}"
    )


def test_an_indicative_best_builds_nothing_and_names_the_missing_source(tmp_path):
    """W1: a run whose best is unknown (indicative, fundamental only) never builds; E6-03: it says why."""
    d = hf.design(_site(**INDICATIVE))
    assert "unknown" in set(d.rows["verdict"]) and d.chosen is None
    rows, assumptions = _filters(tmp_path, d)
    (r,) = rows
    assert (r["quantity"], r["rating"], r["capex_eur"]) == (0, None, None)
    assert (
        r["source"] == "not sized"
        and r["governing"] == f"not sized: {hf.NONE_KNOWN}drive. {hf.NO_SK_MAX}"
    )
    assert not [a for a in assumptions if a["applies_to"] == "filter"]


@pytest.mark.parametrize("generation", [True, False])
def test_a_filter_bought_only_for_the_strict_reading_says_so(tmp_path, generation):
    """E6-03: Isc/IL 25. Order 5 at 6 % passes the ordinary row (7 %) and fails the generation row (4 %)."""
    from gridspine.static.current_tdd import READING_ONLY

    site = _site(spectrum="5: 6", i_l=20.0)
    site.units["generation"] = generation
    d = hf.design(site)
    rows, _ = _filters(tmp_path, d)
    if not generation:
        assert d.chosen is None and rows[0]["governing"].startswith("none needed")
        return
    assert d.chosen is not None and rows and all(r["capex_eur"] for r in rows)
    assert all(f"order 5 {READING_ONLY}" in r["governing"] for r in rows)


def test_a_filter_for_the_known_sources_only_is_one_row_without_a_price(tmp_path):
    """E6-03: a harmonic source without inputs: nothing is sized for the total, and the row names it."""
    site = _site(**CHOSEN)
    blank = dict.fromkeys(site.units.columns) | {"unit": "offices", "poc": site.poc}
    site.units = pd.DataFrame([*site.units.to_dict("records"), blank])
    d = hf.design(site)
    assert d.chosen is None
    (r,), assumptions = _filters(tmp_path, d)
    assert (
        r["source"] == "not sized"
        and r["governing"] == f"not sized: {hf.KNOWN_ONLY}offices"
    )
    assert not [a for a in assumptions if a["applies_to"] == "filter"]


@pytest.mark.parametrize(
    "site, source, governing",
    [
        (
            NONE_NEEDED,
            "computed",
            "none needed: IEEE 519, the harmonic voltage limits and the resonance scan",
        ),
        (NO_PASS, "not sized", "not sized: no candidate passes at every fault level"),
        (
            dict(source="", spectrum=None),
            "not sized",
            "not evaluated: IEEE 519 is unknown (",
        ),
    ],
)
def test_a_design_with_nothing_chosen_is_one_row_with_no_rating_or_capex(
    tmp_path, site, source, governing
):
    d = hf.design(_site(**site))
    (r,), _ = _filters(tmp_path, d)
    assert (r["quantity"], r["rating"], r["capex_eur"], r["source"]) == (
        0,
        None,
        None,
        source,
    )
    assert r["governing"].startswith(governing)


def test_a_design_that_could_not_run_says_why(tmp_path):
    run = _run(tmp_path)
    (run / ce.HARMONIC_FILTER_ERROR).write_text(
        json.dumps({"error": ce.FILTER_NO_SCAN})
    )
    (r,) = [r for r in es.build(run)["rows"] if r["kind"] == "filter"]
    assert (
        r["governing"]
        == f"not sized: the filter design could not run ({ce.FILTER_NO_SCAN})"
    )
    assert (r["quantity"], r["capex_eur"]) == (0, None)


def test_a_run_from_before_the_design_says_to_run_again(tmp_path):
    (r,) = [r for r in es.build(_run(tmp_path))["rows"] if r["kind"] == "filter"]
    assert (r["governing"], r["source"], r["quantity"]) == (
        es.FILTER_NOT_RUN,
        "not sized",
        0,
    )


def test_each_filter_branch_has_a_bay_at_its_bus(tmp_path):
    """E6-10: the run's own MV1 board has four feeders; two filter branches make six, at the price of a bay."""

    def board(filters):
        rows = es._switchgear(
            run, {"buses": {}, "pcc": {}}, load_asset_library(), filters
        )
        return next(r for r in rows if r["asset"] == "MV1 switchgear")

    run = _run(tmp_path)
    branch = {
        "kind": "filter",
        "asset": "ST filter, h 5",
        "rating": 5.0,
        "location": "MV1",
    }
    before = board([])
    after = board(
        [branch, branch, {**branch, "location": "PCC"}, {**branch, "rating": None}]
    )
    assert (before["quantity"], after["quantity"]) == (4, 6)
    assert after["capex_eur"] == pytest.approx(before["capex_eur"] * 6 / 4)
    assert (
        "2 of the bays are for the harmonic filter in this schedule."
        in after["governing"]
    )


@pytest.mark.parametrize(
    "amps, total_ka, bays",
    [(874.0, None, 1), (875.0, None, 2), (874.0, 1.251, 2)],
)
def test_a_filter_branch_has_bays_for_its_highest_continuous_current(
    tmp_path, amps, total_ka, bays
):
    """1.43 times its rated current, or its calculated total current with the harmonics when that is higher."""
    run = _run(tmp_path)
    sg = pd.read_csv(run / ce.cs.SWITCHGEAR_RATING_CSV, dtype={"bus": str})
    kv = float(sg.loc[sg["bus"] == "MV1", "vn_kv"].iloc[0])
    branch = {
        "kind": "filter",
        "asset": "ST filter, h 5",
        "location": "MV1",
        "rating": amps / 1e3 * math.sqrt(3) * kv,
        "_i_ka": total_ka,
    }

    def board(filters):
        rows = es._switchgear(
            run, {"buses": {}, "pcc": {}}, load_asset_library(), filters
        )
        return next(r for r in rows if r["asset"] == "MV1 switchgear")["quantity"]

    assert board([branch]) - board([]) == bays


def test_a_branchs_total_current_is_the_designs_ratio_on_its_rated_current():
    b = {"i_rms_ratio": 1.2, "q_rated_mvar": 10.0, "v_rated_kv": 20.0}
    assert es._branch_current(b) == pytest.approx(1.2 * 10.0 / (math.sqrt(3) * 20.0))
    assert es._branch_current({**b, "v_rated_kv": None}) is None


def test_the_capacitor_factor_is_listed_as_an_assumption_only_when_it_counts(tmp_path):
    run = _run(tmp_path)

    def listed():
        return [
            (a["label"], a["value"], a["source"])
            for a in es.build(run)["assumptions"]
            if a["name"] == "capacitor_overcurrent"
        ]

    row = ("Highest continuous current of a capacitor bank or filter", 1.43, "assumed")
    assert listed() == [row]  # the run recommends compensation
    comp = pd.read_csv(run / ce.cs.SIZING_COMP_CSV)
    comp.assign(recommended_mvar=0.0).to_csv(run / ce.cs.SIZING_COMP_CSV, index=False)
    assert listed() == []


@pytest.mark.parametrize(
    "asset, bays",
    [
        ("capacitive compensation", 2),
        ("inductive compensation", 1),
        ("dynamic compensation", 1),
    ],
)
def test_only_a_capacitive_compensation_carries_more_than_its_rating(asset, bays):
    q = 1.0 * math.sqrt(3) * 20.0  # 1000 A: 1430 A for a capacitor bank
    row = {"kind": "reactive", "asset": asset, "rating": q}
    assert es._bank_bays(row, 20.0, {"i_rated_ka": {"value": 1.25}}) == bays


def test_a_set_with_no_stated_maximum_is_no_purchase_and_says_what_to_enter(tmp_path):
    """E6-02: the same site buys a filter only once someone states the highest fault level."""
    (r,), assumptions = _filters(tmp_path, hf.design(_site(**CHOSEN, sk_max_mva=None)))
    assert (r["source"], r["quantity"], r["capex_eur"]) == ("not sized", 0, None)
    assert r["governing"] == f"not sized. {hf.NO_SK_MAX}"
    assert not [a for a in assumptions if a["applies_to"] == "filter"]


def test_the_screen_asks_for_the_missing_maximum_in_the_same_words():
    from pathlib import Path

    words = Path(__file__).parents[2] / "frontend/src/pages/harmonicFilterWords.ts"
    for text in (
        hf.NO_SK_MAX,
        hf.NO_SK_MIN,
        hf.NO_SK_BOTH,
        hf.NO_U_LIMITS,
        hf.NO_BACKGROUND,
    ):
        assert f'"{text}"' in words.read_text(encoding="utf-8")
