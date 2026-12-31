# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The harmonic impedance scan on a campus with switches: a closed switch makes
its two buses one node, an open one leaves them apart, and what the PoC does
not reach is named and never read as a pass.
"""

import copy

import numpy as np

from gridspine.ingest.campus import build_campus
from gridspine.static import harmonic_scan as hs
from gridspine.static.switches import with_position
from tests.gridspine.test_campus import t
from tests.gridspine.test_switches_campus import READER, two_bars

BANK = {"name": "CAP3", "bus": "MV3", "kind": "capacitor_bank", "q_mvar": t(6.0), "steps": 2}


def with_bank(spec):
    spec["campus"]["compensation"] = [dict(BANK)]
    return spec


def one_bar(spec):
    """``spec`` with MV3 drawn as part of MV1 and no switch: what a closed coupler is."""
    spec = copy.deepcopy(spec)
    c = spec["campus"]
    del c["switches"], c["buses"]["MV3"]
    for block in (c["transformers"], c["units"]):
        for row in block.values():
            for key in ("lv_bus", "bus"):
                if row.get(key) == "MV3":
                    row[key] = "MV1"
    for row in c.get("compensation", []):
        row["bus"] = "MV1" if row["bus"] == "MV3" else row["bus"]
    return spec


def without_second_bar(spec):
    """``spec`` without MV3 and everything on it: what an open coupler leaves of the scan."""
    spec = copy.deepcopy(spec)
    c = spec["campus"]
    del c["switches"], c["buses"]["MV3"], c["transformers"]["TR2"], c["units"]["DC_2"]
    c["compensation"] = [x for x in c.get("compensation", []) if x["bus"] != "MV3"]
    if not c["compensation"]:
        del c["compensation"]
    return spec


def z_all_in(campus):
    """Z at the PoC over the orders, max case, every capacitor step in."""
    net = campus.net
    bus = int(net.ext_grid["bus"].iloc[0])
    shunts = hs.switched_shunts(net)
    state = {i: int(shunts.at[i, "max_step"]) for i in shunts.index}
    return hs.z_poc(net, bus, 3000.0, 0.1, state, shunts, hs.orders())


def test_a_closed_coupler_makes_one_node_of_its_two_buses():
    spec = with_bank(two_bars(normal_position="closed"))
    joined, drawn = build_campus(spec, READER), build_campus(one_bar(spec))
    z, want = z_all_in(joined), z_all_in(drawn)
    assert np.abs(want).max() > 10 * np.abs(want).min()  # the bank's resonance is in the range
    np.testing.assert_allclose(z, want, rtol=1e-9, atol=0)


def test_an_open_coupler_leaves_the_second_bar_out():
    spec = with_bank(two_bars())
    # TR2 still feeds MV3 from the PCC, so take it out: MV3 then hangs on the coupler alone
    campus = build_campus(spec, READER)
    campus.net.trafo.loc[campus.net.trafo["name"] == "TR2", "in_service"] = False
    want = z_all_in(build_campus(without_second_bar(spec)))
    np.testing.assert_allclose(z_all_in(campus), want, rtol=1e-9, atol=0)
    closed = with_position(campus, {"BC-20": "closed"})
    assert not np.allclose(z_all_in(closed), want, rtol=1e-3)


def test_what_the_poc_does_not_reach_is_named():
    campus = build_campus(with_bank(two_bars()), READER)
    campus.net.trafo.loc[campus.net.trafo["name"] == "TR2", "in_service"] = False
    bus, cases, notes = hs.campus_cases(campus)
    study = hs.impedance_scan(campus.net, bus, cases, notes=notes)
    said = [n for n in study.notes if "CAP3" in n]
    assert said == ["capacitor bank CAP3 at bus MV3 has no connection to the PoC in this switch position "
                    "and is not in the scan"]
    assert set(study.scan["cap_state"]) == {"none"}  # a bank without a path is no state


# --------------------------------------------------------------------------
# every switch position

CASES = {"max": (3000.0, 0.1), "min": (2000.0, 0.12)}
CLOSED = "with “BC-20” closed"


def why(scans, named="switch position with “BC-20” closed"):
    return (f"Not scanned: {named}, because the scan stops at {scans} scans (switch positions x capacitor states x "
            "grid cases), so a resonance there is not known. Have it covered by a harmonic study, or forbid it with "
            "an interlock")


def scanned(spec, **kw):
    campus = build_campus(spec, READER)
    return hs.campus_scan(campus, int(campus.net.ext_grid["bus"].iloc[0]), CASES, **kw)


def test_without_switches_the_scan_has_no_position():
    spec = without_second_bar(with_bank(two_bars()))
    campus = build_campus(spec)
    bus = int(campus.net.ext_grid["bus"].iloc[0])
    study, plain = hs.campus_scan(campus, bus, CASES), hs.impedance_scan(campus.net, bus, CASES)
    assert list(study.scan.columns) == list(hs.SCAN_COLUMNS)
    assert list(study.resonance.columns) == list(hs.RESONANCE_COLUMNS)
    assert study.scan.equals(plain.scan) and study.resonance.equals(plain.resonance)
    assert study.envelope.equals(plain.envelope) and study.notes == plain.notes


def test_every_allowed_position_is_scanned_and_named():
    spec = with_bank(two_bars())
    study = scanned(spec)
    assert list(study.scan.columns) == [hs.POSITION, *hs.SCAN_COLUMNS]
    assert list(study.resonance.columns) == [hs.POSITION, *hs.RESONANCE_COLUMNS]
    assert set(study.scan[hs.POSITION]) == {hs.NORMAL, CLOSED}
    drawn = build_campus(one_bar(spec))
    want = hs.impedance_scan(drawn.net, int(drawn.net.ext_grid["bus"].iloc[0]), CASES)
    got = study.scan[study.scan[hs.POSITION] == CLOSED].drop(columns=[hs.POSITION]).reset_index(drop=True)
    np.testing.assert_allclose(got["z_ohm"], want.scan["z_ohm"], rtol=1e-9)
    assert list(got["cap_state"]) == list(want.scan["cap_state"])
    # the envelope is the worst over both positions
    top = study.scan.groupby(study.scan["h"].round().astype(int))["z_ohm"].max()
    assert study.envelope["z_max_ohm"].max() >= top.max() * (1 - 1e-12)
    assert study.envelope["points"].sum() >= len(study.scan)


def test_above_the_limit_nothing_reads_clear(monkeypatch):
    spec = with_bank(two_bars())
    full = scanned(spec)
    assert "clear" in set(full.resonance["verdict"])
    per_position = len(full.scan[full.scan[hs.POSITION] == hs.NORMAL].groupby(["case", "cap_state"]))
    monkeypatch.setattr(hs, "MAX_SCANS", per_position)          # just enough for the normal position
    cut = scanned(spec)
    assert set(cut.scan[hs.POSITION]) == {hs.NORMAL}
    assert "clear" not in set(cut.resonance["verdict"])
    held = cut.resonance[cut.resonance["verdict"] == hs.NOT_SCANNED]
    assert list(held[hs.POSITION])[-1] == hs.UNSCANNED and len(held) > 1
    assert held["note"].iloc[:-1].str.endswith(hs.HELD_BACK).all()   # each row that would read clear
    assert held["note"].iloc[-1] == why(per_position)                 # and one row that says it in full
    assert why(per_position) in cut.notes
    monkeypatch.setattr(hs, "MAX_SCANS", 2 * per_position)      # just enough for both
    assert scanned(spec).resonance.equals(full.resonance)


def test_a_flag_stays_whatever_is_left_out(monkeypatch):
    spec = with_bank(two_bars())
    full = scanned(spec, limit_h=5.0)                           # a clearance no resonance keeps
    flagged = full.resonance[(full.resonance[hs.POSITION] == hs.NORMAL)]
    assert set(flagged["verdict"]) == {"flag"}
    monkeypatch.setattr(hs, "MAX_SCANS", len(full.scan[full.scan[hs.POSITION] == hs.NORMAL]
                                             .groupby(["case", "cap_state"])))
    cut = scanned(spec, limit_h=5.0)
    found = cut.resonance[cut.resonance[hs.POSITION] == hs.NORMAL]
    for column in ("case", "cap_state", "h_r", "verdict"):
        assert list(found[column]) == list(flagged[column])
    rest = cut.resonance[cut.resonance[hs.POSITION] != hs.NORMAL]    # the open question has its own row
    assert list(rest[hs.POSITION]) == [hs.UNSCANNED] and list(rest["verdict"]) == [hs.NOT_SCANNED]


def test_a_position_that_only_an_outage_allows_is_scanned_with_the_element_out():
    spec = with_bank(two_bars())
    # two feeders and a coupler, two of three closed: the coupler closes only while a transformer is out
    spec["campus"]["interlocks"] = {"IL": {"members": ["TR1", "TR2", "BC-20"], "max_closed": 2}}
    study = scanned(spec)
    assert set(study.scan[hs.POSITION]) == {hs.NORMAL, "with “BC-20” closed and “TR1” out",
                                            "with “BC-20” closed and “TR2” out"}


def test_an_open_question_is_a_row_even_when_no_resonance_was_found(monkeypatch):
    spec = two_bars()                                            # no bank: nothing resonates below the top order
    monkeypatch.setattr(hs, "MAX_SCANS", len(CASES))
    cut = scanned(spec)
    assert list(cut.resonance[hs.POSITION]) == [hs.UNSCANNED]
    assert list(cut.resonance["verdict"]) == [hs.NOT_SCANNED]
    assert list(cut.resonance["note"]) == [why(2, "1 switch position")]  # too few even to list it
    monkeypatch.setattr(hs, "MAX_SCANS", 2 * len(CASES))
    assert scanned(spec).resonance.empty


def test_a_position_with_nothing_connected_is_named_and_holds_nothing_back():
    spec = with_bank(two_bars())
    c = spec["campus"]
    c["buses"]["HV"] = {"vn_kv": 110.0}
    for tr in c["transformers"].values():
        tr["hv_bus"] = "HV"
    c["switches"] = {"Q0": {"kind": "tie", "from_bus": "PCC", "to_bus": "HV", "normal_position": "closed"}}
    c["compensation"][0]["bus"] = "MV1"
    c["transformers"]["TR2"]["lv_bus"] = "MV1"
    del c["buses"]["MV3"], c["units"]["DC_2"]
    study = scanned(spec)
    assert set(study.scan[hs.POSITION]) == {hs.NORMAL}
    assert ("with “Q0” open: nothing of the site is connected to the PoC, so there is nothing to scan"
            in study.notes)
    assert "clear" in set(study.resonance["verdict"])            # the open position holds no verdict back
    assert hs.NOT_SCANNED not in set(study.resonance["verdict"])


def test_a_switch_closed_across_a_series_capacitor_leaves_that_position_unjudged():
    from tests.gridspine.test_campus_series_capacitors import cap_spec

    spec = cap_spec()
    c = spec["campus"]
    c["compensation"] = [{**BANK, "bus": "MV2"}]
    c["switches"] = {"BYP": {"kind": "tie", "from_bus": "MV1", "to_bus": "MV1C", "normal_position": "open"}}
    study = scanned(spec)
    assert set(study.scan[hs.POSITION]) == {hs.NORMAL}
    said = [n for n in study.notes if n.startswith("with “BYP” closed: not scanned: ")]
    assert len(said) == 1 and "['SC1'] have a closed bus-bus switch across them" in said[0]
    assert ("Not scanned: switch position with “BYP” closed, because the scan could not be made there (the notes "
            "say why), so a resonance there is not known. Have it covered by a harmonic study, or forbid it "
            "with an interlock") in study.notes
    assert "clear" not in set(study.resonance["verdict"])
    assert hs.NOT_SCANNED in set(study.resonance["verdict"])


# --------------------------------------------------------------------------
# the driver of a run


def test_the_scan_of_a_run_with_switches_writes_every_position(tmp_path, monkeypatch):
    import pandas as pd
    import pypsa

    from gridspine.drivers import campus_study as cs
    from tests.gridspine.test_switches_study import run_dir

    run = run_dir(tmp_path, with_bank(two_bars()), {0: {}})
    # the project network is asked for the harmonic sources only
    monkeypatch.setattr(cs, "_unchanged_project", lambda run_dir: pypsa.Network())
    study = cs.harmonic_scan_campus(run)
    for name, frame in ((cs.HARMONIC_SCAN_CSV, study.scan), (cs.HARMONIC_RESONANCE_CSV, study.resonance)):
        stored = pd.read_csv(run / name)
        assert list(stored.columns)[0] == hs.POSITION and len(stored) == len(frame)
        assert set(stored[hs.POSITION]) == {hs.NORMAL, CLOSED}
    assert hs.POSITION not in pd.read_csv(run / cs.HARMONIC_ENVELOPE_CSV)


def test_positions_that_are_not_scanned_are_named_up_to_five():
    labels = [f"with “S{k}” closed" for k in range(7)]
    text = hs._not_scanned(labels, 3, True)
    assert text.startswith("Not scanned: switch positions " + "; ".join(labels[:5]) + "; and 5 more, because the scan stops")
    assert "Have them covered" in text and "forbid them" in text
    assert hs._not_scanned([], None, False).startswith("Not scanned: switch positions and more than can be listed, because the scan stops")
    assert hs._not_scanned([], 0, False) == ""
    assert hs._not_scanned([], 1, False).startswith("Not scanned: 1 switch position, because the scan stops")
    assert hs._not_scanned([], 4, False).startswith("Not scanned: 4 switch positions, because")


def test_a_cable_beside_a_closed_switch_is_named_and_keeps_its_capacitance():
    spec = with_bank(two_bars())
    c = spec["campus"]
    c["switches"]["T12"] = {"kind": "tie", "from_bus": "MV1", "to_bus": "MV2", "normal_position": "closed"}
    campus = build_campus(spec, READER)
    net = campus.net
    bus = int(net.ext_grid["bus"].iloc[0])
    study = hs.impedance_scan(net, bus, CASES)
    assert ("a closed switch joins the two ends of CB1: its impedance is left out, a cable's capacitance stays"
            in study.notes)
    # the same net without the cable, and its capacitance as a shunt at the joined node
    bare = copy.deepcopy(net)
    bare.line["in_service"] = False
    farad = 330e-9 * 2.0
    mv1 = int(net.bus.index[net.bus["name"] == "MV1"][0])
    shunts = hs.switched_shunts(net)
    state = {i: 0 for i in shunts.index}
    orders = hs.orders()
    want = hs.z_poc(bare, bus, 3000.0, 0.1, state, shunts, orders,
                    filters=[(mv1, lambda h: 1.0 / (2j * np.pi * 50.0 * np.asarray(h) * farad))])
    got = hs.z_poc(net, bus, 3000.0, 0.1, state, shunts, orders)
    np.testing.assert_allclose(got, want, rtol=1e-9)
    without = hs.z_poc(bare, bus, 3000.0, 0.1, state, shunts, orders)
    assert not np.allclose(got, without, rtol=1e-6)               # the capacitance counts
