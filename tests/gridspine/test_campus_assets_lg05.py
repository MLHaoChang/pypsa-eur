# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
LG-05 PR1: the asset library's electrical fields against public sources.

No electrical field could be admitted (research record:
.scratch/library-gap-implementation/research/lg05-grid-technical-sources.md), so these tests pin
what holds instead. LG-05-02: a 60 Hz switchgear judgement never reuses the library's 50 Hz peak
rating. G05-3: the switchgear ratings are the standard series. LG-05-04: no technical tag was
upgraded. The known cable-resistance gap (GK A B2) is also pinned. LG-05-01 and LG-05-05 stay
planned: no impedance or cable value was admitted, so there is nothing to convert or apply.
"""

import copy
from collections import Counter

from gridspine.static.campus_invest import _switchgear_candidates
from gridspine.static.campus_sc import PEAK_FACTOR, judge
from gridspine.templates.campus_assets import _FIELDS, load_asset_library, value

LIB = load_asset_library()

#: IEC 60059 R10 short-time currents the library uses (kA).
R10_KA = {25.0, 31.5, 40.0}
#: IEC 60228 class-2 aluminium conductors: maximum DC resistance at 20 °C (ohm/km), by mm2.
IEC60228_AL_DC20 = {95: 0.320, 150: 0.206, 240: 0.125, 400: 0.0778}


def _sg(kv, ka):
    (e,) = [
        e
        for e in LIB["switchgear"]
        if value(e["vn_kv"]) == kv and value(e["ik_rated_ka"]) == ka
    ]
    return e


# ── LG-05-02: 50 Hz versus 60 Hz ───────────────────────────────────────────


def test_a_60_hz_peak_judgement_follows_2p6_ik_not_the_stored_50_hz_peak():
    """
    Ip 64 kA lies between 2.5 x 25 = 62.5 kA and 2.6 x 25 = 65 kA, so a 25 kA board fails at 50 Hz
    and passes at 60 Hz. The board's stored ip_rated_ka (62.5, the 50 Hz value) would fail it.
    """
    assert PEAK_FACTOR == {50: 2.5, 60: 2.6}  # IEC 62271-1 §5.7
    rated = value(_sg(33.0, 25.0)["ik_rated_ka"])
    ip = 64.0
    assert 2.5 * rated < ip <= 2.6 * rated
    assert judge(20.0, ip, rated, 60)[0] is True
    assert judge(20.0, ip, rated, 50)[0] is False
    assert ip > value(
        _sg(33.0, 25.0)["ip_rated_ka"]
    )  # the stored 50 Hz peak would refuse it

    ids_60 = [c.items[0][1] for c in _switchgear_candidates(LIB, 33.0, 20.0, ip, 60)]
    ids_50 = [c.items[0][1] for c in _switchgear_candidates(LIB, 33.0, 20.0, ip, 50)]
    assert _sg(33.0, 25.0)["id"] in ids_60
    assert _sg(33.0, 25.0)["id"] not in ids_50


def test_the_stored_peak_rating_does_not_change_a_switchgear_choice():
    """
    Changing every stored ip_rated_ka leaves the candidates byte-equal at 50 and 60 Hz: the engine
    derives the peak from PEAK_FACTOR[f_hz] x ik_rated_ka.
    """
    edited = copy.deepcopy(LIB)
    for e in edited["switchgear"]:
        e["ip_rated_ka"] = {"value": 1.0, "source": "assumed"}
    for f_hz in (50, 60):
        for kv, ik, ip in ((33.0, 20.0, 64.0), (132.0, 30.0, 80.0), (11.0, 35.0, 95.0)):
            got = _switchgear_candidates(LIB, kv, ik, ip, f_hz)
            assert got, (f_hz, kv)  # never vacuous
            assert repr(_switchgear_candidates(edited, kv, ik, ip, f_hz)) == repr(
                got
            ), (f_hz, kv)
    assert "SG_33_25p0" in [
        c.items[0][1] for c in _switchgear_candidates(LIB, 33.0, 20.0, 64.0, 60)
    ]


def test_no_gridspine_or_backend_module_reads_the_stored_peak_rating():
    """A second assert beside the behaviour tests above (GK A B1), not the proof."""
    from pathlib import Path

    import gridspine

    repo = Path(gridspine.__file__).parent.parent
    readers = sorted(
        str(p.relative_to(repo))
        for root in (
            repo / "gridspine",
            repo / "pypsa-gui" / "backend" / "services",
            repo / "pypsa-gui" / "backend" / "routers",
        )
        for p in root.rglob("*.py")
        if "ip_rated_ka" in p.read_text("utf-8")
    )
    assert readers == [
        "gridspine/templates/campus_assets.py"
    ]  # the schema's field list only


# ── G05-3: switchgear ratings ──────────────────────────────────────────────


def test_switchgear_short_time_ratings_are_r10_and_the_peak_is_exactly_2p5_ik():
    for s in LIB["switchgear"]:
        ik, ip = value(s["ik_rated_ka"]), value(s["ip_rated_ka"])
        assert ik in R10_KA, s["id"]
        assert ip == 2.5 * ik, s["id"]


# ── GK A B2: the known cable-resistance gap ────────────────────────────────


def test_cable_r_is_still_the_iec60228_dc20_value_known_gap():
    """
    Known defect (GK A B2, open). Every cable's r_ohm_per_km is the IEC 60228 maximum DC resistance
    at 20 °C, rounded to 3 dp, but load flow and losses use it as the operating AC resistance. For
    aluminium at 90 °C, R is about 1 + 0.00403 x 70 = 1.28 times that, before skin effect, so cable
    losses are about 22 % low. Voltage drop is low by less, depending on X/R and power factor. The
    20 °C value is the right basis for the IEC 60909 maximum short-circuit current, so the follow-up
    PR must not raise R there. This test fails when a value changes, so the record has to move with
    it.
    """
    assert len(LIB["cables"]) == 12
    for c in LIB["cables"]:
        mm2 = int(value(c["cross_section_mm2"]))
        assert value(c["r_ohm_per_km"]) == round(IEC60228_AL_DC20[mm2], 3), c["id"]
        assert c["r_ohm_per_km"]["source"] == "assumed", c["id"]


# ── LG-05-04: only cost provenance improved ────────────────────────────────

#: Electrical fields per kind (entries x fields), every one tagged assumed.
ELECTRICAL_ASSUMED = {
    "transformers": 238,
    "cables": 72,
    "capacitor_banks": 27,
    "shunt_reactors": 18,
    "statcoms": 27,
    "switchgear": 39,
}
#: Every literature-tagged field per kind, as on master 8628de3d.
LITERATURE = {
    "transformers": 97,
    "cables": 35,
    "capacitor_banks": 18,
    "shunt_reactors": 9,
    "statcoms": 0,
    "switchgear": 31,
}


def test_every_electrical_field_stays_assumed_and_the_literature_counts_are_unchanged():
    assumed, literature = Counter(), Counter()
    for kind, fields in _FIELDS.items():
        for e in LIB[kind]:
            for f in fields:
                assert e[f]["source"] == "assumed", (e["id"], f)
                assumed[kind] += 1
            for f, t in e.items():
                if isinstance(t, dict) and t.get("source") == "literature":
                    literature[kind] += 1
    assert dict(assumed) == ELECTRICAL_ASSUMED
    assert {k: literature[k] for k in LITERATURE} == LITERATURE
