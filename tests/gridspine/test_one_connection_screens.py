# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
While a project does not say whether two opposite links are one connection,
the studies after the sizing that read the site's voltage or the network's
impedance give no pass: voltage control, the voltage-stability margin, the
harmonic impedance scan with its filter design, and the sub-synchronous
screens. The studies that read the fault level at the connection point only
are the same either way (integrated design, issue 24).
"""

import json

import pandas as pd
import pytest
import yaml

from gridspine.drivers import campus_study as cs
from gridspine.static import harmonic_filter as hf
from gridspine.static import subsync_scan as ss
from tests.gridspine.test_one_connection import ONE, REASON, import_plant, run
from tests.gridspine.test_voltage_control import MODES, SLOPE, _profile

STATED = [(ONE, ONE), ("a", "b")]


def site(texts, kv=20.0):
    """GK's case (``import_plant``) with an entered fault level, a rectifier, and an idle genset."""
    n = import_plant(texts, kv)
    n.buses.loc["grid", "eh_sk_mva"] = 2000.0
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "rectifier", bus0="poi", bus1="h2", p_nom=20.0)
    n.links_t.p0["rectifier"], n.links_t.p1["rectifier"] = 0.0, 0.0
    n.links["eh_process"] = n.links.index == "rectifier"
    n.links["harmonic_source"] = [
        "6-pulse" if x == "rectifier" else "" for x in n.links.index
    ]
    n.links["rated_mva"] = [
        20.0 if x == "rectifier" else float("nan") for x in n.links.index
    ]
    n.links["flicker_step_mva"] = [
        2.0 if x == "rectifier" else float("nan") for x in n.links.index
    ]
    n.links["flicker_changes_per_min"] = [
        1.0 if x == "rectifier" else float("nan") for x in n.links.index
    ]
    n.add("Generator", "gas", bus="poi", carrier="gas", p_nom=30.0)
    n.generators_t.p["gas"] = 0.0
    return n


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    """``{texts: prepared, ranked and sized run}`` of the case, each way of stating it."""
    d = tmp_path_factory.mktemp("screens")
    return {
        texts: run(d / str(i), site(texts)) for i, texts in enumerate([None, *STATED])
    }


@pytest.fixture(scope="module")
def codes(tmp_path_factory):
    d = tmp_path_factory.mktemp("codes")
    ibr = {"value": 0.33, "clause": "test ibr", "source": "assumed"}
    db = {"value": 1.0, "clause": "test deadband", "source": "assumed"}
    narrow = {"value": 1e-6, "clause": "test clearance", "source": "assumed"}
    # met at most points of the chart, missed at some
    band = {
        "points": [[-1.5, -0.5, 0.5], [1.5, -0.5, 0.5]],
        "clause": "test band",
        "source": "assumed",
    }
    extra = {
        "q_v_slope_pct": SLOPE,
        "voltage_deadband_pct": db,
        "q_range_ibr": ibr,
        "q_capability_pq": band,
        "voltage_control_modes": MODES,
    }
    (d / "droop.yaml").write_text(yaml.safe_dump(_profile(**extra)))
    (d / "narrow.yaml").write_text(
        yaml.safe_dump(_profile(harmonic_resonance_clearance_h=narrow))
    )
    return (d,)


# ── the voltage control ────────────────────────────────────────────────────


def test_no_voltage_control_row_passes_on_two_halves(runs, codes):
    drawn, two = (
        cs.voltage_control_campus(runs[t], "droop", codes) for t in (None, ("a", "b"))
    )
    a, b = drawn["scorecard"].set_index("check"), two["scorecard"].set_index("check")
    assert list(a.index) == list(b.index)
    split = [
        c
        for c in ("q_v_droop", "poc_pq_band")
        if b.at[c, "status_as_is"] in ("pass", "fail")
    ]
    assert "q_v_droop" in split
    for check in split:
        failed = b.at[check, "status_as_is"] == "fail"
        assert a.at[check, "status_as_is"] == ("fail" if failed else "unknown")
        assert a.at[check, "detail"].startswith(
            (cs.SPLIT_FAIL_NOTE if failed else cs.UNJUDGED_NOTE) + REASON
        )
    # a row that reads the grid code only stays, and no point of the chart passes
    assert a.loc["voltage_control_modes"].equals(b.loc["voltage_control_modes"])
    chart = pd.read_csv(runs[None] / cs.POC_PQ_CSV)
    assert {"pass", "fail"} <= set(two["chart"]["status"])
    assert "pass" not in set(chart["status"]) and len(chart) == len(two["chart"])
    assert (
        chart.loc[(two["chart"]["status"] == "pass").to_numpy(), "detail"]
        .str.contains(REASON)
        .all()
    )


# ── the voltage-stability margin ───────────────────────────────────────────


def test_the_voltage_stability_margin_says_that_it_is_not_judged(runs):
    drawn, two = (
        cs.voltage_stability_campus(runs[None]),
        cs.voltage_stability_campus(runs[("a", "b")]),
    )
    assert REASON in drawn[cs.UNSTATED]["reason"] and drawn[cs.UNSTATED]["links"] == [
        "grid_export",
        "grid_import",
    ]
    assert drawn["notes"][0].startswith(f"{cs.UNJUDGED_NOTE}{REASON}")
    assert cs.UNSTATED not in two and REASON not in str(two)
    json.dumps(drawn)


# ── the harmonic impedance scan and the filter ─────────────────────────────


def _bank(out):
    """Add a capacitor bank at the site to a run's campus file, so that its network resonates."""
    path = out / cs.CAMPUS_YAML
    spec = yaml.safe_load(path.read_text())
    bus = next(
        b for b, e in spec["campus"]["buses"].items() if e.get("pypsa_name") == "poi"
    )
    spec["campus"]["compensation"] = [
        {
            "name": "CAP1",
            "bus": bus,
            "kind": "capacitor_bank",
            "q_mvar": {"value": 10.0, "source": "assumed"},
            "steps": 2,
        }
    ]
    path.write_text(yaml.safe_dump(spec, sort_keys=False))


@pytest.fixture(scope="module")
def banked(tmp_path_factory):
    d = tmp_path_factory.mktemp("banked")
    out = {t: run(d / str(i), site(t)) for i, t in enumerate([None, *STATED])}
    for r in out.values():
        _bank(r)
    return out


@pytest.mark.parametrize("profile", ["generic_assumed", "narrow"])
def test_no_resonance_is_clear_on_two_halves(banked, codes, profile):
    drawn, two = (
        cs.harmonic_scan_campus(banked[t], profile, codes) for t in (None, ("a", "b"))
    )
    a, b = pd.read_csv(banked[None] / cs.HARMONIC_RESONANCE_CSV), two.resonance
    assert len(a) == len(b) > 0 and a["h_r"].tolist() == pytest.approx(
        b["h_r"].tolist()
    )  # shown, as drawn
    assert (
        a["verdict"].tolist() == b["verdict"].replace("clear", "not evaluated").tolist()
    )
    assert set(b["verdict"]) & ({"clear"} if profile == "narrow" else {"clear", "flag"})
    want = [
        cs.SCREEN_SPLIT_NOTE if v == "flag" else cs.SCREEN_UNJUDGED_NOTE
        for v in a["verdict"]
    ]
    assert all(n.startswith(w) for n, w in zip(a["note"], want))
    assert drawn.notes[0].startswith(f"{cs.UNJUDGED_NOTE}{REASON}") and not drawn.notes[
        0
    ].endswith(".")
    assert REASON not in str(two.notes)


@pytest.mark.parametrize("texts", [None, *STATED])
def test_no_filter_is_designed_on_two_halves(banked, texts):
    design = cs.harmonic_filter_campus(banked[texts])
    if texts is None:
        (row,) = design.rows.to_dict("records")
        assert row["verdict"] == hf.NOT_EVALUATED and REASON in row["note"]
        assert design.chosen is None and design.branches.empty
    else:
        assert hf.NOT_EVALUATED not in set(
            design.rows["verdict"]
        ) and REASON not in str(design.rows["note"].tolist())


# ── the sub-synchronous screens ────────────────────────────────────────────


@pytest.fixture(scope="module")
def shafts(tmp_path_factory):
    """The case with a series capacitor on the import link's transformer or cable and a genset with torsional modes."""
    d = tmp_path_factory.mktemp("shafts")
    out = {}
    for i, t in enumerate([None, *STATED]):
        out[t] = r = run(d / str(i), site(t))
        spec = yaml.safe_load((r / cs.CAMPUS_YAML).read_text())
        c = spec["campus"]
        gas = next(u for u in c["units"].values() if u.get("pypsa_name") == "gas")
        gas["torsional_modes_hz"] = [{"value": 21.0, "source": "datasheet"}]
        (r / cs.CAMPUS_YAML).write_text(yaml.safe_dump(spec, sort_keys=False))
    return out


def test_neither_sub_synchronous_screen_is_clear_on_two_halves(shafts, monkeypatch):
    real = ss.subsync_scan

    def judged(*args, **kw):
        """The scan with one resonance far from the mode and one near it: this network has no series capacitor."""
        study = real(*args, **kw)
        row = dict.fromkeys(ss.RESONANCE_COLUMNS) | {
            "case": "max",
            "kind": ss.SERIES,
            "machine": "GAS",
            "mode_hz": 21.0,
        }
        study.resonance = pd.DataFrame(
            [
                row
                | {
                    "f_er_hz": 40.0,
                    "f_comp_hz": 10.0,
                    "margin_hz": 11.0,
                    "verdict": "clear",
                },
                row
                | {
                    "f_er_hz": 28.8,
                    "f_comp_hz": 21.2,
                    "margin_hz": 0.2,
                    "verdict": "flag",
                },
            ][:kept]
        )
        return study

    monkeypatch.setattr(ss, "subsync_scan", judged)
    for kept in (1, 2):
        drawn, two = (cs.ssti_screens_campus(shafts[t]) for t in (None, ("a", "b")))
        worst = {1: ("not evaluated", "clear"), 2: ("flag", "flag")}[kept]
        assert (drawn.subsync_verdict, two.subsync_verdict) == worst
        a, b = (
            pd.read_csv(shafts[None] / cs.SUBSYNC_RESONANCE_CSV),
            two.subsync.resonance,
        )
        assert a["verdict"].tolist() == ["not evaluated", "flag"][:kept] and len(
            a
        ) == len(b)
        assert (
            a["f_er_hz"].tolist() == b["f_er_hz"].tolist()
            and a["margin_hz"].isna().tolist() == [True, False][:kept]
        )
        assert a.at[0, "note"].startswith(cs.SCREEN_UNJUDGED_NOTE)
        assert kept == 1 or a.at[1, "note"].startswith(cs.SCREEN_SPLIT_NOTE)
        # the interaction factor: the figure stays, a clear does not
        uif, other = pd.read_csv(shafts[None] / cs.SSTI_UIF_CSV), two.uif.rows
        assert (
            "clear"
            not in {*uif["verdict"], drawn.uif.verdict, drawn.uif.island_verdict}
            and len(uif) == len(other) > 0
        )
        assert (uif["verdict"] == "flag").tolist() == (
            other["verdict"] == "flag"
        ).tolist() and uif["uif"].notna().any()
        # the load's torsional band gets no limit from it, and says why
        assert drawn.bands and all(
            x["limit_mw"] is None and REASON in x["not_judged"] for x in drawn.bands
        )
        assert not any("not_judged" in x for x in two.bands)
        assert REASON in drawn.unstated[cs.UNSTATED]["reason"] and two.unstated == {}


def test_a_flag_of_the_interaction_factor_stays_with_the_note(shafts, codes, tmp_path):
    low = {"value": 1e-9, "clause": "test threshold", "source": "assumed"}
    (tmp_path / "low.yaml").write_text(yaml.safe_dump(_profile(ssti_uif_threshold=low)))
    drawn = cs.ssti_screens_campus(shafts[None], "low", (tmp_path,))
    assert drawn.uif.verdict == "flag"
    rows = drawn.uif.rows
    assert (
        rows.loc[rows["verdict"] == "flag", "note"]
        .str.startswith(cs.SCREEN_SPLIT_NOTE)
        .all()
    )
    assert all(b["limit_mw"] is None for b in drawn.bands)


# ── the studies of the connection point only ───────────────────────────────


@pytest.mark.parametrize(
    "study", [cs.harmonics_campus, cs.tdd_campus, cs.flicker_campus, cs.restart_campus]
)
def test_a_study_of_the_connection_point_alone_gives_the_same_either_way(runs, study):
    """They read the fault level at the connection point, and a filter, dip or restart needs no more."""

    def result(texts):
        out = study(runs[texts])
        return list(out) if isinstance(out, tuple) else [out]

    drawn = result(None)
    assert len(drawn[0])
    for texts in STATED:
        for a, b in zip(drawn, result(texts), strict=True):
            pd.testing.assert_frame_equal(a, b)
