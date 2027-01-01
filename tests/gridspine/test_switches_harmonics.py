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
import pytest

from gridspine.ingest.campus import build_campus
from gridspine.static import harmonic_scan as hs
from gridspine.static.switches import with_position
from tests.gridspine.test_campus import t
from tests.gridspine.test_switches_campus import READER, two_bars

BANK = {
    "name": "CAP3",
    "bus": "MV3",
    "kind": "capacitor_bank",
    "q_mvar": t(6.0),
    "steps": 2,
}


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
    assert (
        np.abs(want).max() > 10 * np.abs(want).min()
    )  # the bank's resonance is in the range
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
    assert said == [
        "capacitor bank CAP3 at bus MV3 has no connection to the PoC in this switch position "
        "and is not in the scan"
    ]
    assert set(study.scan["cap_state"]) == {"none"}  # a bank without a path is no state


# --------------------------------------------------------------------------
# every switch position

CASES = {"max": (3000.0, 0.1), "min": (2000.0, 0.12)}
CLOSED = "with “BC-20” closed"


def why(scans, named="switch position with “BC-20” closed"):
    return (
        f"Not scanned: {named}, because the scan stops at {scans} scans (switch positions x capacitor states x "
        "grid cases), so a resonance there is not known. Have it covered by a harmonic study, or forbid it with "
        "an interlock."
    )


def scanned(spec, **kw):
    campus = build_campus(spec, READER)
    return hs.campus_scan(campus, int(campus.net.ext_grid["bus"].iloc[0]), CASES, **kw)


def test_without_switches_the_scan_has_no_position():
    spec = without_second_bar(with_bank(two_bars()))
    campus = build_campus(spec)
    bus = int(campus.net.ext_grid["bus"].iloc[0])
    study, plain = (
        hs.campus_scan(campus, bus, CASES),
        hs.impedance_scan(campus.net, bus, CASES),
    )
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
    got = (
        study.scan[study.scan[hs.POSITION] == CLOSED]
        .drop(columns=[hs.POSITION])
        .reset_index(drop=True)
    )
    np.testing.assert_allclose(got["z_ohm"], want.scan["z_ohm"], rtol=1e-9)
    assert list(got["cap_state"]) == list(want.scan["cap_state"])
    # the envelope is the one over the rows of both positions
    flat = hs.envelope(study.scan.drop(columns=[hs.POSITION]), 50.0)
    for column in flat.columns:
        assert list(study.envelope[column]) == list(flat[column])
    normal = hs.envelope(
        study.scan[study.scan[hs.POSITION] == hs.NORMAL].drop(columns=[hs.POSITION]),
        50.0,
    )
    assert (study.envelope["z_max_ohm"] >= normal["z_max_ohm"]).all()
    assert (study.envelope["z_max_ohm"] > normal["z_max_ohm"]).any()


def test_above_the_limit_nothing_reads_clear(monkeypatch):
    spec = with_bank(two_bars())
    full = scanned(spec)
    assert "clear" in set(full.resonance["verdict"])
    per_position = len(
        full.scan[full.scan[hs.POSITION] == hs.NORMAL].groupby(["case", "cap_state"])
    )
    monkeypatch.setattr(
        hs, "MAX_SCANS", per_position
    )  # just enough for the normal position
    cut = scanned(spec)
    assert set(cut.scan[hs.POSITION]) == {hs.NORMAL}
    assert "clear" not in set(cut.resonance["verdict"])
    held = cut.resonance[cut.resonance["verdict"] == hs.NOT_SCANNED]
    assert list(held[hs.POSITION])[-1] == hs.UNSCANNED and len(held) > 1
    assert (
        held["note"].iloc[:-1].str.endswith(hs.HELD_BACK).all()
    )  # each row that would read clear
    assert held["note"].iloc[-1] == why(
        per_position
    )  # and one row that says it in full
    assert why(per_position) in cut.notes
    monkeypatch.setattr(hs, "MAX_SCANS", 2 * per_position)  # just enough for both
    assert scanned(spec).resonance.equals(full.resonance)


def test_a_flag_stays_whatever_is_left_out(monkeypatch):
    spec = with_bank(two_bars())
    full = scanned(spec, limit_h=5.0)  # a clearance no resonance keeps
    flagged = full.resonance[(full.resonance[hs.POSITION] == hs.NORMAL)]
    assert set(flagged["verdict"]) == {"flag"}
    monkeypatch.setattr(
        hs,
        "MAX_SCANS",
        len(
            full.scan[full.scan[hs.POSITION] == hs.NORMAL].groupby(
                ["case", "cap_state"]
            )
        ),
    )
    cut = scanned(spec, limit_h=5.0)
    found = cut.resonance[cut.resonance[hs.POSITION] == hs.NORMAL]
    for column in ("case", "cap_state", "h_r", "verdict"):
        assert list(found[column]) == list(flagged[column])
    rest = cut.resonance[
        cut.resonance[hs.POSITION] != hs.NORMAL
    ]  # the open question has its own row
    assert list(rest[hs.POSITION]) == [hs.UNSCANNED] and list(rest["verdict"]) == [
        hs.NOT_SCANNED
    ]


def test_a_position_that_only_an_outage_allows_is_scanned_with_the_element_out():
    spec = with_bank(two_bars())
    # two feeders and a coupler, two of three closed: the coupler closes only while a transformer is out
    spec["campus"]["interlocks"] = {
        "IL": {"members": ["TR1", "TR2", "BC-20"], "max_closed": 2}
    }
    study = scanned(spec)
    assert set(study.scan[hs.POSITION]) == {
        hs.NORMAL,
        "with “BC-20” closed and “TR1” out",
        "with “BC-20” closed and “TR2” out",
    }
    # the element is really out: the scan is the one of the campus drawn with one bar and without it
    for out in ("TR1", "TR2"):
        drawn = one_bar(spec)
        del drawn["campus"]["interlocks"], drawn["campus"]["transformers"][out]
        net = build_campus(drawn).net
        want = hs.impedance_scan(net, int(net.ext_grid["bus"].iloc[0]), CASES).scan
        got = study.scan[
            study.scan[hs.POSITION] == f"with “BC-20” closed and “{out}” out"
        ]
        np.testing.assert_allclose(got["z_ohm"], want["z_ohm"], rtol=1e-9)


def test_an_open_question_is_a_row_even_when_no_resonance_was_found(monkeypatch):
    spec = two_bars()  # no bank: nothing resonates below the top order
    monkeypatch.setattr(hs, "MAX_SCANS", len(CASES))
    cut = scanned(spec)
    assert list(cut.resonance[hs.POSITION]) == [hs.UNSCANNED]
    assert list(cut.resonance["verdict"]) == [hs.NOT_SCANNED]
    assert list(cut.resonance["note"]) == [
        why(2, "1 switch position")
    ]  # too few even to list it
    monkeypatch.setattr(hs, "MAX_SCANS", 2 * len(CASES))
    full = scanned(spec)
    assert full.resonance.empty
    # cables and transformers alone are a site to scan: no bank is needed for a position to count
    assert set(full.scan[hs.POSITION]) == {hs.NORMAL, CLOSED}


def test_a_position_with_nothing_connected_is_named_and_holds_nothing_back():
    spec = with_bank(two_bars())
    c = spec["campus"]
    c["buses"]["HV"] = {"vn_kv": 110.0}
    for tr in c["transformers"].values():
        tr["hv_bus"] = "HV"
    c["switches"] = {
        "Q0": {
            "kind": "tie",
            "from_bus": "PCC",
            "to_bus": "HV",
            "normal_position": "closed",
        }
    }
    c["compensation"][0]["bus"] = "MV1"
    c["transformers"]["TR2"]["lv_bus"] = "MV1"
    del c["buses"]["MV3"], c["units"]["DC_2"]
    study = scanned(spec)
    assert set(study.scan[hs.POSITION]) == {hs.NORMAL}
    assert (
        "with “Q0” open: nothing of the site is connected to the PoC, so there is nothing to scan"
        in study.notes
    )
    assert "clear" in set(
        study.resonance["verdict"]
    )  # the open position holds no verdict back
    assert hs.NOT_SCANNED not in set(study.resonance["verdict"])


def test_a_switch_closed_across_a_series_capacitor_leaves_that_position_unjudged():
    from tests.gridspine.test_campus_series_capacitors import cap_spec

    spec = cap_spec()
    c = spec["campus"]
    c["compensation"] = [{**BANK, "bus": "MV2"}]
    c["switches"] = {
        "BYP": {
            "kind": "tie",
            "from_bus": "MV1",
            "to_bus": "MV1C",
            "normal_position": "open",
        }
    }
    study = scanned(spec)
    assert set(study.scan[hs.POSITION]) == {hs.NORMAL}
    assert (
        "With “BYP” closed: not scanned, because a closed switch bypasses the series capacitor “SC1”."
        in study.notes
    )
    assert not any(
        "[" in n or "bus-bus" in n for n in study.notes
    )  # no engine text on the page
    assert (
        "Not scanned: switch position with “BYP” closed, because the scan could not be made there (the notes "
        "say why), so a resonance there is not known. Have it covered by a harmonic study, or forbid it "
        "with an interlock."
    ) in study.notes
    found = study.resonance[study.resonance[hs.POSITION] == hs.NORMAL]
    assert "clear" not in set(study.resonance["verdict"])
    held = found[
        found["verdict"] == hs.NOT_SCANNED
    ]  # each would read clear with all scanned
    assert len(held) and held["note"].str.endswith(hs.HELD_BACK).all()
    assert list(study.resonance[hs.POSITION])[-1] == hs.UNSCANNED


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
    for name, frame in (
        (cs.HARMONIC_SCAN_CSV, study.scan),
        (cs.HARMONIC_RESONANCE_CSV, study.resonance),
    ):
        stored = pd.read_csv(run / name)
        assert list(stored.columns)[0] == hs.POSITION and len(stored) == len(frame)
        assert set(stored[hs.POSITION]) == {hs.NORMAL, CLOSED}
    assert hs.POSITION not in pd.read_csv(run / cs.HARMONIC_ENVELOPE_CSV)


def test_positions_that_are_not_scanned_are_named_up_to_five():
    labels = [f"with “S{k}” closed" for k in range(7)]
    text = hs._not_scanned(labels, 3, True)
    assert text.startswith(
        "Not scanned: switch positions "
        + "; ".join(labels[:5])
        + "; and 5 more, because the scan stops"
    )
    assert "Have them covered" in text and "forbid them" in text
    assert hs._not_scanned([], None, False).startswith(
        "Not scanned: switch positions and more than can be listed, because the scan stops"
    )
    assert hs._not_scanned([], 0, False) == ""
    assert hs._not_scanned([], 1, False).startswith(
        "Not scanned: 1 switch position, because the scan stops"
    )
    assert hs._not_scanned([], 4, False).startswith(
        "Not scanned: 4 switch positions, because"
    )


def test_a_cable_beside_a_closed_switch_is_named_and_keeps_its_capacitance():
    spec = with_bank(two_bars())
    c = spec["campus"]
    c["switches"]["T12"] = {
        "kind": "tie",
        "from_bus": "MV1",
        "to_bus": "MV2",
        "normal_position": "closed",
    }
    campus = build_campus(spec, READER)
    net = campus.net
    bus = int(net.ext_grid["bus"].iloc[0])
    study = hs.impedance_scan(net, bus, CASES)
    assert (
        "a closed switch joins the two ends of CB1: its impedance is left out, a cable's capacitance stays"
        in study.notes
    )
    # the same net without the cable, and its capacitance as a shunt at the joined node
    bare = copy.deepcopy(net)
    bare.line["in_service"] = False
    farad = 330e-9 * 2.0
    mv1 = int(net.bus.index[net.bus["name"] == "MV1"][0])
    shunts = hs.switched_shunts(net)
    state = {i: 0 for i in shunts.index}
    orders = hs.orders()
    want = hs.z_poc(
        bare,
        bus,
        3000.0,
        0.1,
        state,
        shunts,
        orders,
        filters=[(mv1, lambda h: 1.0 / (2j * np.pi * 50.0 * np.asarray(h) * farad))],
    )
    got = hs.z_poc(net, bus, 3000.0, 0.1, state, shunts, orders)
    np.testing.assert_allclose(got, want, rtol=1e-9)
    without = hs.z_poc(bare, bus, 3000.0, 0.1, state, shunts, orders)
    assert not np.allclose(got, without, rtol=1e-6)  # the capacitance counts


def test_with_no_position_scanned_the_result_says_so_and_is_no_empty_table(monkeypatch):
    spec = with_bank(two_bars())
    monkeypatch.setattr(hs, "MAX_SCANS", 1)  # not even the normal position fits
    study = scanned(spec)
    assert study.scan.empty and study.envelope.empty
    assert list(study.scan.columns) == [hs.POSITION, *hs.SCAN_COLUMNS]
    assert list(study.resonance[hs.POSITION]) == [hs.UNSCANNED]
    assert list(study.resonance["verdict"]) == [hs.NOT_SCANNED]
    assert (
        study.resonance["note"]
        .iloc[0]
        .startswith(
            "Not scanned: switch positions normal; and 1 more, because the scan stops at 1 scans"
        )
    )


def test_every_position_failing_is_a_result_and_no_error(monkeypatch):
    from gridspine.schema.contracts import ContractError

    def refuse(net):
        raise ContractError("series capacitor SC1 is out of service")

    monkeypatch.setattr(hs.SC, "series_branches", refuse)
    study = scanned(with_bank(two_bars()))
    assert study.scan.empty and list(study.resonance["verdict"]) == [hs.NOT_SCANNED]
    assert (
        study.resonance["note"]
        .iloc[0]
        .startswith(
            f"Not scanned: switch positions {hs.NORMAL}; {CLOSED}, because the scan could not be made there"
        )
    )
    # any other refusal gets a general sentence, never the engine's text
    assert (
        "With “BC-20” closed: not scanned, because the scan cannot be made in this switch position."
        in study.notes
    )
    assert not any("SC1 is out of service" in n for n in study.notes)


def isolated(bank_bus):
    """Both transformers behind a tie Q0 at the PCC, a bank at ``bank_bus``."""
    spec = with_bank(two_bars())
    c = spec["campus"]
    c["buses"]["HV"] = {"vn_kv": 110.0}
    for tr in c["transformers"].values():
        tr["hv_bus"] = "HV"
    c["switches"] = {
        "Q0": {
            "kind": "tie",
            "from_bus": "PCC",
            "to_bus": "HV",
            "normal_position": "closed",
        }
    }
    c["transformers"]["TR2"]["lv_bus"] = "MV1"
    del c["buses"]["MV3"], c["units"]["DC_2"]
    c["compensation"][0].update(bus=bank_bus)
    return spec


def test_a_bank_at_the_poc_is_part_of_the_site_when_everything_else_is_switched_off():
    study = scanned(isolated("PCC"))
    opened = "with “Q0” open"
    assert set(study.scan[hs.POSITION]) == {
        hs.NORMAL,
        opened,
    }  # grid and bank can resonate: scanned
    assert not [n for n in study.notes if "nothing of the site" in n]
    assert (
        f"{opened}: buses HV, MV1, MV2 have no connection to the PoC in this switch position: what stands there "
        "is not in the scan" in study.notes
    )


def test_a_board_without_a_path_is_named_even_when_it_carries_no_bank():
    campus = build_campus(two_bars(), READER)
    campus.net.trafo.loc[campus.net.trafo["name"] == "TR2", "in_service"] = False
    bus, cases, notes = hs.campus_cases(campus)
    study = hs.impedance_scan(campus.net, bus, cases, notes=notes)
    assert study.notes == [
        hs.NO_NORMAL,
        "bus MV3 has no connection to the PoC in this switch position: what "
        "stands there is not in the scan",
    ]


def test_a_transfer_switch_never_joins_its_two_sources():
    from tests.gridspine.test_switches_campus import transfer_campus

    spec = with_bank(transfer_campus())
    spec["campus"]["compensation"][0].update(
        bus="MV4"
    )  # the bank hangs on the transfer switch
    campus = build_campus(spec, READER)
    bus = int(campus.net.ext_grid["bus"].iloc[0])
    study = hs.campus_scan(campus, bus, CASES)
    name = {int(i): str(n) for i, n in campus.net.bus["name"].items()}
    for position, out in hs.study_positions(campus, 100)[0]:
        net = hs.in_position(campus, position, out).net
        node = hs.joined(net)
        at = {name[b]: node[b] for b in node}
        if position["BC-20"] == "open":
            assert (
                at["MV2"] != at["MV3"]
            )  # joined by the coupler only, never by the transfer switch
        assert (at["MV4"] == at["MV2"]) != (at["MV4"] == at["MV3"]) or position[
            "TS-123456789"
        ] == "open"
    assert len(set(study.scan[hs.POSITION])) >= 2


def test_a_resonance_that_only_the_closed_coupler_brings_is_flagged_with_its_position():
    spec = with_bank(two_bars())
    free = scanned(spec)
    by_position = {
        p: set(rows["h_r"].round(1)) for p, rows in free.resonance.groupby(hs.POSITION)
    }
    only_closed = sorted(by_position[CLOSED] - by_position[hs.NORMAL])
    assert only_closed  # the coupler moves a resonance
    limit = 0.5
    order = round(only_closed[0])
    study = scanned(
        spec,
        spectrum_orders=[order],
        limit_h=max(limit, abs(only_closed[0] - order) + 0.05),
    )
    flagged = study.resonance[
        (study.resonance["verdict"] == "flag")
        & (study.resonance["h_r"].round(1) == only_closed[0])
    ]
    assert len(flagged) and set(flagged[hs.POSITION]) == {CLOSED}
    # an interlock that never lets the coupler close: that resonance is not there
    spec["campus"]["interlocks"] = {
        f"IL{k}": {"members": ["BC-20", tr], "max_closed": 1}
        for k, tr in enumerate(("TR1", "TR2"))
    }
    locked = scanned(
        spec,
        spectrum_orders=[order],
        limit_h=max(limit, abs(only_closed[0] - order) + 0.05),
    )
    assert set(locked.scan[hs.POSITION]) == {hs.NORMAL}
    assert only_closed[0] not in set(locked.resonance["h_r"].round(1))


def test_a_filter_counts_as_part_of_the_site_and_one_without_a_path_is_named():
    def filter_z(h):
        return 5.0 + 1j * (0.2 * np.asarray(h) - 20.0 / np.asarray(h))

    spec = isolated("MV1")
    campus = build_campus(spec, READER)
    bus = {str(n): int(i) for i, n in campus.net.bus["name"].items()}
    at_poc = hs.campus_scan(campus, bus["PCC"], CASES, filters=[(bus["PCC"], filter_z)])
    opened = "with “Q0” open"
    assert set(at_poc.scan[hs.POSITION]) == {
        hs.NORMAL,
        opened,
    }  # grid and filter alone are scanned
    inside = hs.campus_scan(campus, bus["PCC"], CASES, filters=[(bus["MV1"], filter_z)])
    assert set(inside.scan[hs.POSITION]) == {
        hs.NORMAL
    }  # with Q0 open nothing is left at the PoC
    placed = hs.in_position(campus, {"Q0": "open"}).net
    series, _ = hs.branches(placed, 50.0)
    _, notes = hs.unreached(
        placed,
        bus["PCC"],
        series,
        hs.SC.series_branches(placed),
        [(bus["MV1"], filter_z)],
    )
    assert notes[1] == (
        "harmonic filter 1 at bus MV1 has no connection to the PoC in this switch position and is "
        "not in the scan"
    )
    assert not [
        n
        for n in hs.unreached(
            placed,
            bus["PCC"],
            series,
            hs.SC.series_branches(placed),
            [(bus["PCC"], filter_z)],
        )[1]
        if "filter" in n
    ]


def test_a_closed_switch_to_a_bus_that_is_out_of_service_joins_nothing():
    spec = with_bank(two_bars(normal_position="closed"))
    campus = build_campus(spec, READER)
    net = campus.net
    net.bus.loc[net.bus["name"] == "MV3", "in_service"] = False
    net.trafo.loc[net.trafo["name"] == "TR2", "in_service"] = False
    net.shunt["in_service"] = False  # the bank stands on MV3
    want = build_campus(without_second_bar(spec))
    want.net.shunt["in_service"] = False
    np.testing.assert_allclose(z_all_in(campus), z_all_in(want), rtol=1e-9, atol=0)


def test_a_closed_switch_from_a_bus_that_is_out_of_service_joins_nothing_either():
    net = build_campus(with_bank(two_bars(normal_position="closed")), READER).net
    name = {str(n): int(i) for i, n in net.bus["name"].items()}
    net.bus.loc[name["MV1"], "in_service"] = (
        False  # the lower of the two, which stands for the pair
    )
    series, _ = hs.branches(net, 50.0)
    pos, kept, _ = hs.poc_component(
        net, name["PCC"], series, hs.SC.series_branches(net)
    )
    assert set(pos) == {name["PCC"], name["MV3"]} and len(set(pos.values())) == 2
    assert all(name["MV1"] not in (a, b) for a, b, *_ in kept)


def test_a_refusal_is_said_in_words(monkeypatch):
    from tests.gridspine.test_campus_series_capacitors import cap_spec

    net = build_campus(cap_spec()).net
    net.impedance["in_service"] = False
    assert hs._refusal(net) == "the series capacitor “SC1” is out of service"
    monkeypatch.setattr(hs.SC, "out_of_service", lambda net: ["SC1", "SC2"])
    assert hs._refusal(net) == "the series capacitors “SC1”, “SC2” are out of service"
    monkeypatch.setattr(hs.SC, "out_of_service", lambda net: [])
    monkeypatch.setattr(hs.SC, "switched_across", lambda net: ["SC1", "SC2"])
    assert (
        hs._refusal(net)
        == "a closed switch bypasses the series capacitors “SC1”, “SC2”"
    )


# --------------------------------------------------------------------------
# size and time: the limit, a stop, the notes


def test_the_limit_is_512_scans():
    assert hs.MAX_SCANS == 512


def test_a_stop_is_asked_before_each_position_and_ends_the_scan(tmp_path, monkeypatch):
    import pypsa

    from gridspine.drivers import campus_study as cs
    from gridspine.static.parallel import Stopped
    from tests.gridspine.test_switches_study import run_dir

    asked = []

    def after(n):
        def should_stop():
            asked.append(1)
            return len(asked) > n

        return should_stop

    scanned(with_bank(two_bars()), should_stop=after(99))
    assert len(asked) == 4  # two positions, once when read and once before its scan
    for n in range(4):  # a stop at any of the four ends it
        asked.clear()
        with pytest.raises(Stopped):
            scanned(with_bank(two_bars()), should_stop=after(n))
    # the driver hands it on and writes nothing
    run = run_dir(tmp_path, with_bank(two_bars()), {0: {}})
    monkeypatch.setattr(cs, "_unchanged_project", lambda run_dir: pypsa.Network())
    with pytest.raises(Stopped):
        cs.harmonic_scan_campus(run, should_stop=lambda: True)
    assert not (run / cs.HARMONIC_SCAN_CSV).exists()
    assert not (run / cs.HARMONIC_RESONANCE_CSV).exists()


def test_at_most_sixty_notes_are_kept_and_the_rest_is_counted():
    notes = [f"note {i}" for i in range(70)]
    assert hs._capped(notes[:60], "") == notes[:60]
    kept = hs._capped([*notes, "the open question"], "the open question")
    assert len(kept) == hs.MAX_NOTES == 60
    assert kept[:58] == notes[:58] and kept[58] == "the open question"
    assert kept[59] == "12 more notes of this kind are left out"
    kept = hs._capped(notes, "")
    assert (
        kept[:59] == notes[:59]
        and kept[59] == "11 more notes of this kind are left out"
    )


def test_the_scan_caps_its_notes_and_the_envelope_says_them_once(monkeypatch):
    monkeypatch.setattr(hs, "MAX_NOTES", 2)
    study = scanned(with_bank(two_bars()), notes=["one", "two", "three"])
    assert study.notes == ["one", "2 more notes of this kind are left out"]
    assert study.envelope["note"].iloc[0] == "; ".join(study.notes)
    assert set(study.envelope["note"].iloc[1:]) == {""}


# --------------------------------------------------------------------------
# build years beside switches: each state of the network in its own positions


def staged(build=2040):
    """Two bars whose coupler may close only while a transformer is out; TR2 is built in ``build``."""
    spec = with_bank(two_bars())
    spec["campus"]["interlocks"] = {
        "IL": {"members": ["TR1", "TR2", "BC-20"], "max_closed": 2}
    }
    spec["campus"]["transformers"]["TR2"]["build_year"] = t(build)
    return spec


def states_of(spec, periods=(2030, 2040)):
    from gridspine.static import branch_years as BY

    campus = build_campus(spec, READER)
    return campus, BY.states(campus, periods)


def test_a_branch_not_built_yet_counts_as_out_for_the_interlocks():
    from gridspine.schema.switches import positions_with_one_out

    campus, found = states_of(staged())
    (early_text, early), (late_text, late) = found
    assert "TR2" in early_text and late_text.startswith("in 2040")
    first, _ = positions_with_one_out(early, 99, absent=["TR2"])
    closed = [(p["BC-20"], out) for p, out in first if p["BC-20"] == "closed"]
    assert closed == [
        ("closed", None)
    ]  # once, with nothing further out; never "TR2 out" again
    assert ("open", None) in [(p["BC-20"], out) for p, out in first]
    second, _ = positions_with_one_out(late, 99)  # as today
    assert sorted(out for p, out in second if p["BC-20"] == "closed") == ["TR1", "TR2"]
    # without the absent branches the callers that do not pass them stay as they were
    assert positions_with_one_out(early, 99) == positions_with_one_out(late, 99)


def test_each_state_is_scanned_in_its_own_positions():
    campus, found = states_of(staged())
    bus = int(campus.net.ext_grid["bus"].iloc[0])
    study = hs.states_scan(found, bus, CASES)
    early, late = (text for text, _ in found)
    of = {
        state: set(
            study.scan[study.scan["cap_state"].str.startswith(state)][hs.POSITION]
        )
        for state in (early, late)
    }
    assert of[early] == {hs.NORMAL, CLOSED}
    assert of[late] == {hs.NORMAL, f"{CLOSED} and “TR1” out", f"{CLOSED} and “TR2” out"}
    assert list(study.scan.columns) == [hs.POSITION, *hs.SCAN_COLUMNS]
    assert set(study.envelope["note"].iloc[1:]) == {""}
    # the first state with the coupler closed is the campus without TR2 with it closed
    drawn = one_bar(with_bank(two_bars()))
    del drawn["campus"]["transformers"]["TR2"]
    net = build_campus(drawn).net
    want = hs.impedance_scan(net, int(net.ext_grid["bus"].iloc[0]), CASES).scan
    got = study.scan[
        study.scan["cap_state"].str.startswith(early)
        & (study.scan[hs.POSITION] == CLOSED)
    ]
    np.testing.assert_allclose(got["z_ohm"], want["z_ohm"], rtol=1e-9)


def test_a_state_cut_by_the_limit_holds_every_state_back(monkeypatch):
    campus, found = states_of(staged())
    bus = int(campus.net.ext_grid["bus"].iloc[0])
    whole = hs.states_scan(found, bus, CASES)
    assert hs.UNSCANNED not in set(whole.resonance[hs.POSITION])
    early, late = (text for text, _ in found)
    per_position = (
        len(
            whole.scan[whole.scan[hs.POSITION] == hs.NORMAL].drop_duplicates(
                ["case", "cap_state"]
            )
        )
        // 2
    )
    # room for the two positions of the first state, not for the three of the second
    monkeypatch.setattr(hs, "MAX_SCANS", 2 * 2 * per_position)
    cut = hs.states_scan(found, bus, CASES)
    assert "clear" not in set(cut.resonance["verdict"])
    row = cut.resonance[cut.resonance[hs.POSITION] == hs.UNSCANNED]
    assert len(row) == 1 and row["note"].iloc[0].startswith(
        f"{late[0].upper()}{late[1:]}: Not scanned: "
    )
    assert row["note"].iloc[0] in cut.notes
    held = cut.resonance[cut.resonance["cap_state"].astype(str).str.startswith(early)]
    assert len(held) and (held["verdict"] != "clear").all()
    assert (
        whole.resonance["verdict"].eq("clear").any()
    )  # they would read clear with all scanned


def test_more_states_than_scans_reads_as_not_scanned(monkeypatch):
    campus, found = states_of(staged())
    monkeypatch.setattr(hs, "MAX_SCANS", 1)
    study = hs.states_scan(found, int(campus.net.ext_grid["bus"].iloc[0]), CASES)
    assert any(
        n.startswith("Not scanned: 1 of the 2 states of the network")
        for n in study.notes
    )
    assert "clear" not in set(study.resonance["verdict"])


def test_one_state_or_no_switches_is_unchanged(monkeypatch):
    from pandas.testing import assert_frame_equal

    from gridspine.static import branch_years as BY

    spec = with_bank(two_bars())
    campus = build_campus(spec, READER)
    bus = int(campus.net.ext_grid["bus"].iloc[0])
    one = hs.states_scan(BY.states(campus, (2030, 2040)), bus, CASES)
    same = hs.campus_scan(campus, bus, CASES)
    for name in ("scan", "envelope", "resonance"):
        assert_frame_equal(getattr(one, name), getattr(same, name))
    assert one.notes == same.notes
    plain = without_second_bar(with_bank(two_bars()))
    plain["campus"].pop("switches", None)
    plain["campus"]["transformers"]["TR1"]["build_year"] = t(2040)
    campus = build_campus(plain)
    found = BY.states(campus, (2030, 2040))
    got = hs.states_scan(found, bus, CASES)
    want = hs.merge_states(
        [(s, hs.impedance_scan(c.net, bus, CASES)) for s, c in found], 50.0
    )
    for name in ("scan", "envelope", "resonance"):
        assert_frame_equal(getattr(got, name), getattr(want, name))
    assert got.notes == want.notes


def test_the_notes_of_several_states_are_capped_once_and_counted_right(monkeypatch):
    campus, found = states_of(staged())
    bus = int(campus.net.ext_grid["bus"].iloc[0])
    given = [f"note {i}" for i in range(20)]
    full = hs.states_scan(found, bus, CASES, notes=given).notes
    assert len(full) >= 20
    monkeypatch.setattr(hs, "MAX_NOTES", 5)
    kept = hs.states_scan(found, bus, CASES, notes=given).notes
    assert len(kept) == 5 and kept[:4] == full[:4]
    assert kept[-1] == f"{len(full) - 4} more notes of this kind are left out"


def test_a_note_of_one_state_names_that_state():
    campus, found = states_of(staged())
    bus = int(campus.net.ext_grid["bus"].iloc[0])
    study = hs.states_scan(found, bus, CASES, notes=["a note for all"])
    early, late = (f"{text[0].upper()}{text[1:]}: " for text, _ in found)
    assert "a note for all" in study.notes
    own = [n for n in study.notes if n != "a note for all"]
    assert own and all(n.startswith((early, late)) for n in own)
    # the bank behind the open coupler is out of the scan in the first state's normal position only
    away = [n for n in own if "CAP3" in n and "no connection to the PoC" in n]
    assert away and all(n.startswith(early) or "closed" in n for n in away)
    assert not any(n.startswith(f"{late}{hs.NORMAL}: capacitor bank") for n in own)
