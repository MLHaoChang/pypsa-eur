# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The MATPOWER export holds transformers and shunts: a network exported and read back has the same load flow."""

import json

import numpy as np
import pandas as pd
import pypsa
import pytest
from fastapi import HTTPException

from project_templates._build import build_ieee14
from routers import io as io_router


def _flow(n):
    """Voltages (complex, per unit), by the position of the bus."""
    n.lpf()
    assert n.pf(use_seed=True).converged.all(axis=None)
    v = n.buses_t.v_mag_pu.iloc[0] * np.exp(1j * n.buses_t.v_ang.iloc[0])
    return v.reindex(n.buses.index).to_numpy()


def _back(n):
    """``n`` exported and read back, with what the file does not hold set again: what each generator gives."""
    m = pypsa.Network()
    io_router._parse_matpower(m, io_router._matpower_text(n))
    m.generators["p_set"] = n.generators["p_set"].fillna(0.0).to_numpy()
    m.generators["q_set"] = n.generators["q_set"].fillna(0.0).to_numpy()
    return m


def _pair(**transformer):
    """A 110/20 kV transformer with a line and a load behind it, and a shunt."""
    n = pypsa.Network()
    n.add("Bus", ["grid", "hv"], v_nom=110.0)
    n.add("Bus", ["mv", "end"], v_nom=20.0)
    n.add("Generator", "g", bus="grid", control="Slack", p_nom=100)
    n.add("Line", "ohl", bus0="grid", bus1="hv", r=2.0, x=8.0, b=3e-5, s_nom=100)
    given = {"x": 0.12, "r": 0.005, "s_nom": 40.0, "model": "pi"} | transformer
    n.add("Transformer", "t", bus0="hv", bus1="mv", **given)
    n.add("Line", "cable", bus0="mv", bus1="end", r=0.4, x=0.3, b=1e-4, s_nom=20)
    n.add("Load", "d", bus="end", p_set=12.0, q_set=4.0)
    n.add("ShuntImpedance", "cap", bus="mv", g=1e-4, b=0.01)
    return n


@pytest.mark.parametrize(
    "transformer",
    [
        {},
        {"tap_ratio": 0.95},
        {"tap_ratio": 0.95, "tap_side": 1},
        {"tap_ratio": 1.05, "phase_shift": 30.0},
        {"tap_ratio": 1.05, "phase_shift": 30.0, "tap_side": 1},
        {"g": 0.002, "b": -0.01, "tap_ratio": 0.95},
        {"g": 0.002, "b": -0.01, "tap_ratio": 0.95, "tap_side": 1},
        {"g": 0.002, "b": -0.01, "model": "t"},
        {"type": "40 MVA 110/20 kV", "tap_position": 3},
    ],
)
def test_a_transformer_comes_back_with_the_same_flow(transformer):
    n = _pair(**transformer)
    before = _flow(n)
    m = _back(n)
    assert len(m.transformers) == 1
    np.testing.assert_allclose(_flow(m), before, atol=1e-6)
    # A tap at bus1 is written from that side.
    side = "p1" if transformer.get("tap_side") == 1 else "p0"
    own = m.transformers_t[side].iloc[0, 0]
    # The iron losses sit on the buses in the file, so the branch itself is short of them.
    assert own == pytest.approx(n.transformers_t.p0.iloc[0, 0], abs=0.1)
    if "g" not in transformer and "type" not in transformer:
        assert own == pytest.approx(n.transformers_t.p0.iloc[0, 0], abs=1e-6)


def _voltages():
    """``_pair`` with a second generator, set voltages, and a load and a generator that are off."""
    n = _pair()
    n.buses["v_mag_pu_set"] = [1.05, 1.0, 1.0, 1.03]
    n.add("Generator", "g2", bus="end", control="PV", p_nom=30, p_set=5.0)
    n.add("Generator", "off", bus="hv", control="PV", p_nom=50, active=False)
    n.add("Load", "off", bus="mv", p_set=7.0, q_set=2.0, active=False)
    return n


def test_set_voltages_controls_and_what_is_off_come_back():
    n = _voltages()
    m = _back(n)
    assert m.buses["v_mag_pu_set"].tolist() == [1.05, 1.0, 1.0, 1.03]
    assert m.generators["control"].tolist() == ["Slack", "PV", "PQ"]
    assert m.generators["active"].tolist() == [True, True, False]
    assert m.loads["p_set"].tolist() == [12.0]
    # A generator that is off holds no voltage; PyPSA's flow still lets it, so it is taken out here.
    n.remove("Generator", "off")
    before = _flow(n)
    assert np.abs(before[[0, 3]]) == pytest.approx([1.05, 1.03])
    np.testing.assert_allclose(_flow(m), before, atol=1e-6)


def _types(n):
    from harness.outcomes import _matpower_bus_types

    return _matpower_bus_types(io_router._matpower_text(n))


def test_the_reference_bus_is_there_before_any_flow():
    n = build_ieee14()
    assert set(n.buses["control"]) == {"PQ"}  # as built: PyPSA fills it in a flow
    assert _types(n) == [3, 2, 2, 1, 1, 2, 1, 2, 1, 1, 1, 1, 1, 1]


def test_every_connected_part_with_a_generator_has_one_reference():
    n = _voltages()
    n.generators.loc["g2", "control"] = "Slack"
    assert _types(n) == [3, 1, 1, 2]  # one part: the second Slack holds its voltage
    n.lines.loc["cable", "active"] = False
    assert _types(n) == [3, 1, 1, 3]
    n.generators["control"] = "PQ"
    assert _types(n) == [3, 1, 1, 3]  # none is set: the first one of the part
    n.generators.loc["g", "active"] = False
    assert _types(n) == [1, 1, 1, 3]  # a part with no generator on has none


def test_the_chats_check_sees_a_lost_voltage_control_or_state():
    from harness.outcomes import _matpower_holds

    n = _voltages()
    text = io_router._matpower_text(n)

    def holds(text):
        m = pypsa.Network()
        io_router._parse_matpower(m, text)
        return _matpower_holds(n, m, text)

    assert holds(text) is True
    grid, off = (
        "\t1  50.0  0  Inf  -Inf  1.05  100  1  ",
        "\t2  25.0  0  Inf  -Inf  1.0  100  0  ",
    )
    end = "\t4  1  0.0"
    for old, new in (
        (grid, grid.replace("1.05", "1.0")),
        (off, off.replace("100  0  ", "100  1  ")),
        ("\t1  3  ", "\t1  2  "),
        ("\t4  2  ", end[:6]),
        ("  1  1.0  0  20.0", "  1  1.01  0  20.0"),
    ):
        assert text.count(old) >= 1, old
        assert holds(text.replace(old, new, 1)) is False, new


def _check(n, parsed=None, text=None):
    """The chat's check of ``n`` against its own file, or against another reading of it."""
    from harness.outcomes import _matpower_holds

    if parsed is None:
        parsed = _read(n)
    return _matpower_holds(n, parsed, text or io_router._matpower_text(n))


def _read(n, text=None):
    m = pypsa.Network()
    io_router._parse_matpower(m, text or io_router._matpower_text(n))
    return m


@pytest.mark.parametrize(
    "changes",
    [
        {("lines", "line_1", "s_nom"): 90.0},
        {("lines", "line_1", "bus1"): "bus_3"},
        {("lines", "line_1", "active"): False},
        {("transformers", 0, "active"): False},
        {("shunt_impedances", 0, "b"): 0.011},
        {("shunt_impedances", 0, "g"): 2e-4},
        {("generators", "gen_2", "control"): "PQ"},
        # The same circuit on another base: only the size differs.
        {
            ("transformers", 0, "s_nom"): 80.0,
            ("transformers", 0, "x"): 0.24,
            ("transformers", 0, "r"): 0.01,
        },
    ],
)
def test_the_chats_check_sees_one_changed_value(changes):
    n = _voltages()
    m = _read(n)
    assert _check(n, m) is True
    for (table, row, column), value in changes.items():
        static = getattr(m, table)
        static.loc[static.index[row] if row == 0 else row, column] = value
    assert _check(n, m) is False


def test_the_chats_check_reads_a_tap_on_either_side():
    n = _pair(tap_ratio=0.95, tap_side=1, phase_shift=30.0, g=0.002)
    m = _read(n)
    assert _check(n, m) is True
    m.transformers["phase_shift"] *= -1
    assert _check(n, m) is False


def test_the_chats_check_misses_a_transformer_that_is_gone():
    n = _voltages()
    m = _read(n)
    m.remove("Transformer", m.transformers.index[0])
    assert _check(n, m) is False


def test_the_chats_check_reads_the_bus_type_where_no_generator_is_on():
    n = _voltages()
    text = io_router._matpower_text(n)
    assert text.count("\t2  1  ") == 1
    assert _check(n, _read(n), text.replace("\t2  1  ", "\t2  2  ")) is False


def test_the_chats_check_leaves_out_what_is_off():
    n = _voltages()
    n.add("ShuntImpedance", "off", bus="end", b=0.02, active=False)
    n.add(
        "Transformer",
        "off",
        bus0="hv",
        bus1="mv",
        x=0.1,
        g=0.003,
        s_nom=40,
        active=False,
    )
    assert _check(n) is True


def test_the_chats_check_knows_which_transformer_has_no_size():
    n = _voltages()
    n.add(
        "Transformer", "typed", bus0="hv", bus1="mv", type="40 MVA 110/20 kV", s_nom=0.0
    )
    n.add("Transformer", "no size", bus0="hv", bus1="mv", x=0.1, s_nom=0.0)
    m = _read(n)
    assert len(m.transformers) == 2
    assert _check(n, m) is True


def test_several_generators_at_the_reference_bus_give_one_slack():
    m = pypsa.Network()
    io_router._parse_matpower(
        m,
        """mpc.bus = [
 1 3 0 0 0 0 1 1.0 0 110 1 1.1 0.9;
 2 2 0 0 0 0 1 1.0 0 110 1 1.1 0.9;
];
mpc.gen = [
 1 0 0 9 -9 1.02 100 0 10 0;
 1 0 0 9 -9 1.04 100 1 10 0;
 1 0 0 9 -9 1.04 100 1 10 0;
 2 0 0 9 -9 1.01 100 1 10 0;
];""",
    )
    assert m.generators["control"].tolist() == ["PQ", "Slack", "PV", "PV"]
    assert m.buses["v_mag_pu_set"].tolist() == [1.04, 1.01]


def test_the_14_bus_template_comes_back_in_one_piece():
    n = build_ieee14()
    n.set_snapshots(n.snapshots[:1])
    m = _back(n)
    assert (len(m.lines), len(m.transformers)) == (len(n.lines), len(n.transformers))
    assert len(n.transformers) == 3 and len(m.shunt_impedances) == 1
    p = n.get_switchable_as_dense("Generator", "p_set").iloc[0].fillna(0.0)
    n.generators["p_set"], m.generators["p_set"] = p, p.to_numpy()
    np.testing.assert_allclose(_flow(m), _flow(n), atol=1e-6)
    m.determine_network_topology()
    assert len(m.sub_networks) == 1


def test_a_branch_that_is_off_comes_back_off():
    n = _pair()
    n.add("Line", "spare", bus0="grid", bus1="hv", r=1.0, x=5.0, s_nom=50, active=False)
    n.add(
        "Transformer", "t2", bus0="hv", bus1="mv", x=0.1, g=0.1, s_nom=40, active=False
    )
    n.add("ShuntImpedance", "off", bus="end", b=1.0, active=False)
    m = pypsa.Network()
    io_router._parse_matpower(m, io_router._matpower_text(n))
    assert m.lines["active"].tolist() == [True, True, False]
    assert m.transformers["active"].tolist() == [True, False]
    (shunt,) = m.shunt_impedances.index
    assert m.shunt_impedances.loc[shunt, ["g", "b"]].tolist() == pytest.approx(
        [1e-4, 0.01]
    )


def test_the_export_leaves_the_live_network_alone():
    n = _pair(type="40 MVA 110/20 kV")
    before = {
        c: n.static(c).copy() for c in ("Bus", "Line", "Transformer", "ShuntImpedance")
    }
    io_router._matpower_text(n)
    for c, table in before.items():
        pd.testing.assert_frame_equal(n.static(c), table)


def test_a_type_of_the_users_own_is_read():
    n = _pair()
    n.add(
        "LineType",
        "mine",
        f_nom=50,
        r_per_length=0.1,
        x_per_length=0.3,
        c_per_length=10,
        i_nom=0.5,
    )
    n.lines.loc["ohl", ["type", "length"]] = ["mine", 20.0]
    n.transformer_types.loc["40 MVA 110/20 kV", "vsc"] = (
        20.0  # a standard type, changed
    )
    n.transformers.loc["t", "type"] = "40 MVA 110/20 kV"
    m = pypsa.Network()
    io_router._parse_matpower(m, io_router._matpower_text(n))
    assert m.lines.at["line_1", "x"] == pytest.approx(6.0)
    assert m.transformers.at["transformer_1", "x"] == pytest.approx(0.2, abs=1e-3)


def _hours(periods=False):
    """``_pair`` with 4 snapshots: demand 5, 12, 12 and 3 MW, a solar plant and a unit with a fixed output."""
    n = _pair()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    if periods:
        n.set_investment_periods([2030, 2040])
    k = 2 if periods else 1
    n.loads_t.p_set["d"] = [5.0, 12.0, 12.0, 3.0] * k
    n.loads_t.q_set["d"] = [2.0, 4.0, 5.0, 1.0] * k
    n.add("Generator", "pv", bus="mv", p_nom=10, p_max_pu=[0, 0.4, 0.6, 0.0] * k)
    n.add("Generator", "chp", bus="mv", p_nom=6, p_min_pu=0.5)
    n.generators_t.p_set["chp"] = [3.0, 4.0, 5.0, 6.0] * k
    return n


def _rows(text, section):
    body = text.split(f"mpc.{section} = [\n")[1].split("];")[0]
    return [[float(x) for x in row.strip(" \t;").split()] for row in body.splitlines()]


def test_the_case_is_the_first_snapshot_of_the_highest_demand(client):
    from tests.conftest import install_network_into_backend

    n = _hours()
    install_network_into_backend(n)
    got = client.get("/api/io/export/matpower")
    assert json.loads(got.headers["x-exported-snapshot"]) == {
        "snapshot": "2030-01-01T01:00:00",
        "period": None,
        "demand_mw": 12.0,
        "highest": True,
        "snapshots": 4,
        "assumed_output": 2,
        "loads_without_figure": 0,
        "assumed_ratings": 0,
        "unrated": 0,
        "extendable": False,
        "solved_sizes": False,
        "not_built": 0,
    }
    assert "%% Snapshot: 2030-01-01 01:00:00. Demand, fixed generation" in got.text
    assert _rows(got.text, "bus")[3][2:4] == [12, 4]
    g, pv, chp = _rows(got.text, "gen")
    assert (pv[1], pv[7], pv[8]) == (2, 1, 4)  # half of what it can deliver
    assert (chp[1], chp[8], chp[9]) == (4, 6, 3)  # its fixed output
    assert (g[1], g[8]) == (50, 100)


@pytest.mark.parametrize(
    "asked", ["2030-01-01T02:00:00", "2030-01-01T02:00", "2030-01-01 02:00"]
)
def test_another_snapshot_can_be_asked_for(client, asked):
    from tests.conftest import install_network_into_backend

    install_network_into_backend(_hours())
    got = client.get("/api/io/export/matpower", params={"snapshot": asked})
    hour = json.loads(got.headers["x-exported-snapshot"])
    assert hour["snapshot"] == "2030-01-01T02:00:00" and hour["highest"]
    assert _rows(got.text, "bus")[3][2:4] == [12, 5]
    assert _rows(got.text, "gen")[2][1] == 5
    got = client.get("/api/io/export/matpower", params={"snapshot": asked[:-1] + "9"})
    assert got.status_code == 422
    assert got.json()["detail"] == (
        f"The network has no hour {asked[:-1].replace('T', ' ')}9. It has 4, from 2030-01-01 00:00 to 2030-01-01 03:00."
    )


def test_the_exported_hour_has_the_same_flow():
    n = _hours()
    at = n.snapshots[2]
    n.generators_t.p_set["pv"] = [0.0, 1.0, 2.0, 0.0]
    text = io_router._matpower_text(n, at)
    m = pypsa.Network()
    io_router._parse_matpower(m, text)
    m.generators["p_set"] = [0.0, *(row[1] for row in _rows(text, "gen")[1:])]
    m.generators["control"] = n.generators["control"].to_numpy()
    n.lpf(at)
    assert n.pf(at, use_seed=True).converged.all(axis=None)
    want = n.buses_t.v_mag_pu.loc[at] * np.exp(1j * n.buses_t.v_ang.loc[at])
    np.testing.assert_allclose(_flow(m), want.to_numpy(), atol=1e-6)


def test_what_is_not_in_service_in_the_period_is_off():
    n = _hours(periods=True)
    n.add("Load", "new", bus="end", p_set=[0.0] * 4 + [7.0] * 4)
    n.add("Load", "never", bus="end", p_set=90.0, active=False)
    n.add("Generator", "old", bus="mv", p_nom=5, build_year=2020, lifetime=15)
    n.add("Line", "l2", bus0="mv", bus1="end", r=1, x=1, s_nom=9, build_year=2040)
    n.add("ShuntImpedance", "old cap", bus="end", b=0.01, build_year=2020, lifetime=15)
    n.lines.loc["l2", "lifetime"] = 30
    at, hour = io_router._matpower_hour(n)
    assert (hour["period"], hour["snapshot"]) == (2040, "2030-01-01T01:00:00")
    assert hour["demand_mw"] == 19
    text = io_router._matpower_text(n, at)
    assert _rows(text, "bus")[3][2] == 19 and _rows(text, "bus")[3][5] == 0
    assert _rows(text, "gen")[3][7] == 0
    m = pypsa.Network()
    io_router._parse_matpower(m, text)
    assert not m.generators.at["gen_4", "active"]
    assert m.lines["active"].tolist() == [True, True, True]

    at, hour = io_router._matpower_hour(n, period=2030)
    assert (hour["period"], hour["demand_mw"], hour["highest"]) == (2030, 12, False)
    text = io_router._matpower_text(n, at)
    assert "%% Snapshot: 2030 2030-01-01 01:00:00. Demand" in text
    assert [row[10] for row in _rows(text, "branch")] == [1, 1, 0, 1]
    assert _rows(text, "gen")[3][7] == 1 and _rows(text, "bus")[3][5] == 4
    _, hour = io_router._matpower_hour(n, "2030-01-01T03:00:00", 2040)
    assert hour["demand_mw"] == 10
    with pytest.raises(HTTPException) as refused:
        io_router._matpower_hour(n, "2030-01-01T03:00", 2050)
    assert refused.value.detail == (
        "The network has no hour 2030-01-01 03:00 in period 2050. "
        "It has 8, from 2030-01-01 00:00 to 2030-01-01 03:00, in the periods 2030, 2040."
    )
    with pytest.raises(HTTPException) as refused:
        io_router._matpower_hour(n, period=2050)
    assert "has no period 2050. It" in refused.value.detail


def test_a_load_that_feeds_in_counts_against_the_demand():
    from harness.outcomes import _matpower_holds

    n = _hours()
    n.add("Load", "feeds", bus="end", sign=1, p_set=[1.0, 9.0, 8.0, 0.0], q_set=2.0)
    at, hour = io_router._matpower_hour(n)
    assert (at, hour["demand_mw"]) == (n.snapshots[0], 4)
    text = io_router._matpower_text(n, at)
    assert _rows(text, "bus")[3][2:4] == [4, 0]
    parsed = pypsa.Network()
    io_router._parse_matpower(parsed, text)
    assert _matpower_holds(n, parsed, text) is True
    assert _matpower_holds(n, parsed, text.replace("%% Snapshot: ", "%% ")) is False
    n.loads.loc["feeds", "sign"] = -1
    assert _matpower_holds(n, parsed, text) is False


def test_a_gap_in_a_loads_series_is_left_out_and_said(client):
    from tests.conftest import install_network_into_backend

    n = _hours()
    n.add("Load", "gappy", bus="end", p_set=[1.0, np.nan, 2.0, 1.0])
    n.add("Load", "off", bus="end", p_set=np.nan, active=False)
    n.generators.loc["pv", "active"] = False
    install_network_into_backend(n)

    def export(**asked):
        got = client.get("/api/io/export/matpower", params=asked)
        return got.text, json.loads(got.headers["x-exported-snapshot"])

    text, hour = export()
    assert (hour["snapshot"], hour["demand_mw"]) == ("2030-01-01T02:00:00", 14)
    assert (hour["loads_without_figure"], hour["assumed_output"]) == (0, 1)
    assert "without a figure" not in text
    text, hour = export(snapshot="2030-01-01T01:00")
    assert (hour["demand_mw"], hour["highest"], hour["loads_without_figure"]) == (
        12,
        False,
        1,
    )
    assert _rows(text, "bus")[3][2] == 12
    assert (
        "%% Loads without a figure for this snapshot, the missing part is 0: 1" in text
    )


@pytest.mark.parametrize(
    "cls, size", [("Generator", "p_nom"), ("Line", "s_nom"), ("Transformer", "s_nom")]
)
def test_the_answer_says_that_a_solve_may_choose_other_sizes(cls, size):
    n = _hours()
    n.static(cls).loc[n.static(cls).index[0], f"{size}_extendable"] = True
    at, hour = io_router._matpower_hour(n)
    assert (hour["extendable"], hour["solved_sizes"]) == (True, False)
    text = io_router._matpower_text(n, at)
    said = "%% Sizes are the ones entered in the network: there is no up-to-date run"
    assert said in text
    assert "without the capacitor banks and corrections of a campus grid study" in text


def test_a_network_without_load_gives_its_first_snapshot():
    n = _hours()
    n.remove("Load", "d")
    at, hour = io_router._matpower_hour(n)
    assert at == n.snapshots[0] and hour["demand_mw"] == 0


def test_the_file_and_the_answer_say_what_is_left_out(client):
    from tests.conftest import install_network_into_backend

    n = _pair()
    n.add("Transformer", "unsized", bus0="hv", bus1="mv", x=0.1, s_nom=0.0)
    n.add("Link", "hvdc", bus0="grid", bus1="end", p_nom=5)
    n.add("Load", "hourly", bus="mv", p_set=[3.0], q_set=[1.0])
    install_network_into_backend(n)
    got = client.get("/api/io/export/matpower")
    assert json.loads(got.headers["x-not-carried"]) == {
        "Link": 1,
        "Transformer": 1,
        "series": 2,
    }
    assert "%% Not in this file: Link (1), Transformer (1), series (2)\n" in got.text
    assert "nan" not in got.text and "inf" not in got.text.replace("info", "")


def test_a_file_that_holds_everything_says_nothing(client):
    from tests.conftest import install_network_into_backend

    install_network_into_backend(_pair())
    got = client.get("/api/io/export/matpower")
    assert (
        json.loads(got.headers["x-not-carried"]) == {}
        and "Not in this file" not in got.text
    )


def test_a_case_file_with_transformers_and_shunts_reads_as_published():
    """MATPOWER's own form of a branch: 0 is a line, any ratio a transformer. An impedance is on the case's base."""
    text = """mpc.baseMVA = 100;
mpc.bus = [
 1 3 0 0 0 0 1 1 0 132 1 1.1 0.9;
 2 1 10 5 0 19 1 1 0 33 1 1.1 0.9;
];
mpc.branch = [
 1 2 0 0.2 0 0 0 0 0.978 0 1;
 1 2 0 0.4 0.02 50 0 0 0 -30 0;
];"""
    n = pypsa.Network()
    io_router._parse_matpower(n, text)
    assert n.lines.empty
    a, b = n.transformers.loc["transformer_1"], n.transformers.loc["transformer_2"]
    assert (a.s_nom, round(a.x, 9), a.tap_ratio, a.phase_shift, a.active) == (
        1000,
        2.0,
        0.978,
        0,
        True,
    )
    assert (b.s_nom, b.x, b.tap_ratio, b.phase_shift, b.active) == (
        50,
        0.2,
        1,
        -30,
        False,
    )
    assert b.b == pytest.approx(0.04)
    assert n.shunt_impedances.at["shunt_2", "b"] * 33**2 == pytest.approx(19)


@pytest.mark.parametrize("kv", ["0", "132"])
def test_a_case_file_without_voltages_in_kv_is_read(kv):
    """MATPOWER's own 14-bus case states 0 kV at every bus: they stay 0, and the impedances are those of 1 kV."""
    text = f"""mpc.baseMVA = 100;
mpc.bus = [
 1 3 0 0 0 0 1 1 0 {kv} 1 1.1 0.9;
 2 1 0 0 0 19 1 1 0 {kv} 1 1.1 0.9;
 3 1 40 10 0 0 1 1 0 {kv} 1 1.1 0.9;
];
mpc.gen = [
 1 40 0 99 -99 1.06 100 1 100 0;
];
mpc.branch = [
 1 2 0.02 0.06 0.05 0 0 0 0 0 1;
 2 3 0 0.2 0 0 0 0 0.978 0 1;
];"""
    n = pypsa.Network()
    io_router._parse_matpower(n, text)
    assert set(n.buses["v_nom"]) == {float(kv)}
    n.buses["v_nom"] = n.buses["v_nom"].replace(0.0, 1.0)
    volts = np.abs(_flow(n))
    # Solved by hand from the admittance matrix in per unit (Newton, no PyPSA).
    np.testing.assert_allclose(volts, _solved_apart(), atol=1e-6)


def test_the_import_says_which_voltages_it_had_to_assume(client):
    def answer(*kv):
        rows = "\n".join(f" {i} 1 0 0 0 0 1 1 0 {v} 1;" for i, v in enumerate(kv, 1))
        file = ("case.m", f"mpc.bus = [\n{rows}\n];".encode())
        return client.post("/api/io/import/matpower", files={"file": file}).json()

    assert answer(132, 33)["notes"] == []
    assert answer(0, 132, 0)["notes"] == [
        "The file states no voltage for 2 buses, so no load flow can run. Enter the voltages in the file (baseKV) "
        "and import it again. Entering them in the app is not enough: the impedances were worked out for 1 kV at the "
        "import."
    ]
    (one,) = answer(0, 132)["notes"]
    assert (
        "for 1 bus, so" in one
        and "Enter the voltage in" in one
        and "Entering it in" in one
    )


def test_the_header_keeps_the_networks_name_on_one_line():
    n = _pair()
    for name in ("North\nSouth", "North\r\u2028\x85\x00South", "North \ud800 South"):
        n.name = name
        text = io_router._matpower_text(n)
        head = text.split("mpc.version")[0].split("\n")
        assert "%% Network: North South" in head
        assert all(row.startswith("%%") for row in head[1:] if row)
        text.encode()
    n.name = "x" * 500
    assert "%% Network: " + "x" * 100 + "\n" in io_router._matpower_text(n)


@pytest.mark.parametrize("hour", ["first\nhour", "first\r\nhour", "first\u2028 hour"])
def test_the_hour_stands_on_one_line(client, hour):
    from harness import outcomes
    from tests.conftest import install_network_into_backend

    n = _pair()
    n.set_snapshots([hour, "second"])
    install_network_into_backend(n)
    for asked in ({}, {"snapshot": hour}, {"snapshot": "first hour"}):
        got = client.get("/api/io/export/matpower", params=asked)
        assert (
            json.loads(got.headers["x-exported-snapshot"])["snapshot"] == "first hour"
        )
        head = got.text.split("mpc.version")[0].splitlines()
        assert all(row.startswith("%%") for row in head[1:] if row)
        assert any(row.startswith("%% Snapshot: first hour. Demand") for row in head)
        assert outcomes._matpower_snapshot(n, got.text) == hour


def test_a_long_hour_is_cut_and_one_that_reads_as_two_is_not_named(client):
    from harness import outcomes
    from tests.conftest import install_network_into_backend

    n = _pair()
    n.set_snapshots(["x" * 5000, "second"])
    install_network_into_backend(n)
    got = client.get("/api/io/export/matpower")
    assert json.loads(got.headers["x-exported-snapshot"])["snapshot"] == "x" * 100
    assert outcomes._matpower_snapshot(n, got.text) == "x" * 5000
    n.set_snapshots(["x" * 5000, "x" * 4000])
    assert outcomes._matpower_snapshot(n, got.text) is None


@pytest.mark.parametrize("kv", ["inf", "nan"])
def test_a_voltage_that_is_not_finite_is_refused(client, kv):
    file = ("case.m", f"mpc.bus = [\n1 1 0 0 0 0 1 1 0 {kv} 1;\n];".encode())
    got = client.post("/api/io/import/matpower", files={"file": file})
    assert got.status_code == 422 and "baseKV" in got.text


def test_the_refusal_of_unknown_types_is_short():
    n = _pair()
    n.lines["type"] = "no such line"
    with pytest.raises(HTTPException) as refused:
        io_router._matpower_text(n)
    assert (
        refused.value.detail
        == "The branches' values cannot be read: the network does not have the type “no such line”. "
        "Choose another type for these branches."
    )
    for k in range(5):
        n.add("Line", f"odd{k}", bus0="mv", bus1="end", type=f"{k}\ud800" + "y" * 500)
    with pytest.raises(HTTPException) as refused:
        io_router._matpower_text(n)
    said = refused.value.detail
    assert "the types “no such line”, “0 yyy" in said and " and 3 more. Choose" in said
    assert len(said) < 250 and said.encode()


def test_many_separate_parts_are_read_in_one_pass(monkeypatch):
    from harness import outcomes

    n = _pair()
    n.add("Bus", [f"heat{k}" for k in range(3000)], carrier="heat")
    n.add("Generator", [f"boiler{k}" for k in range(3000)], bus=n.buses.index[-3000:])
    made = []
    monkeypatch.setattr(
        pypsa.Network, "determine_network_topology", lambda *a, **k: made.append(1)
    )
    io_router._matpower_text(n)
    assert not made

    passes = []

    class Counted(pd.DataFrame):
        def itertuples(self, *args, **kwargs):
            passes.append(1)
            return super().itertuples(*args, **kwargs)

    buses = list(n.buses.index)
    types = outcomes._want_bus_types(Counted(n.generators), {}, buses)
    assert len(passes) == 1 and types[-3000:] == [3] * 3000


def test_the_bus_types_are_pypsas_own_on_random_networks():
    rng = np.random.default_rng(7)
    for _ in range(12):
        n = pypsa.Network()
        n.add("Bus", [f"b{k}" for k in range(9)], v_nom=10.0)
        for k in range(6):
            a, b = rng.choice(9, 2, replace=False)
            n.add(
                "Line",
                f"l{k}",
                bus0=f"b{a}",
                bus1=f"b{b}",
                x=1.0,
                s_nom=1.0,
                active=bool(rng.random() < 0.8),
            )
        for k in range(6):
            n.add(
                "Generator",
                f"g{k}",
                bus=f"b{rng.integers(9)}",
                control=str(rng.choice(["PQ", "PV", "Slack"])),
                active=bool(rng.random() < 0.8),
            )
        on = n.generators[n.generators["active"]]
        got = io_router._matpower_bus_types(io_router._per_unit(n), on)
        m = n.copy()
        m.remove("Generator", n.generators.index.difference(on.index))
        m.determine_network_topology()
        for part in m.sub_networks["obj"]:
            part.find_bus_controls()
        code = {"Slack": 3, "PV": 2, "PQ": 1}
        want = {
            b: code[c] if b in set(on["bus"]) else 1
            for b, c in m.buses["control"].items()
        }
        assert got == want


def _solved_apart():
    from scipy.optimize import fsolve

    tap, line, trafo = 0.978, 1 / (0.02 + 0.06j), 1 / 0.2j
    y = np.array(
        [
            [line + 0.025j, -line, 0],
            [-line, line + 0.025j + 0.19j + trafo / tap**2, -trafo / tap],
            [0, -trafo / tap, trafo],
        ]
    )

    def missing(x):
        v = np.array([1.06, x[0] + 1j * x[1], x[2] + 1j * x[3]])
        s = v * np.conj(y @ v) + np.array([0, 0, 0.4 + 0.1j])
        return [s[1].real, s[1].imag, s[2].real, s[2].imag]

    x = fsolve(missing, [1.0, 0.0, 1.0, 0.0], xtol=1e-12)
    return np.abs([1.06, x[0] + 1j * x[1], x[2] + 1j * x[3]])


def test_rows_that_end_early_are_read():
    n = pypsa.Network()
    text = """mpc.bus = [
 1 3 0 0 0 0 1 1.02 0 132;
 2;
 3 1 7 2;
];
mpc.gen = [
 1 40 0;
 3 40 0 9 -9 1 100;
];"""
    io_router._parse_matpower(n, text)
    assert n.generators.at["gen_1", "control"] == "Slack"
    assert n.buses.at["bus_1", "v_mag_pu_set"] == 1.02
    assert n.generators["active"].all() and n.shunt_impedances.empty
    assert n.buses["v_nom"].tolist() == [132, 1, 1]
    assert n.loads["p_set"].tolist() == [7]


def test_a_type_that_does_not_exist_is_refused_by_name():
    n = _pair()
    n.transformers.loc["t", "type"] = "gone"
    with pytest.raises(HTTPException, match="gone"):
        io_router._matpower_text(n)


def test_a_tap_ratio_of_zero_is_one_as_in_pypsas_flow():
    m = pypsa.Network()
    io_router._parse_matpower(m, io_router._matpower_text(_pair(tap_ratio=0.0)))
    assert m.transformers.at["transformer_1", "tap_ratio"] == 1.0
    assert m.lines.shape[0] == 2


def test_set_voltages_given_by_the_hour_are_those_of_the_files_hour():
    from harness.outcomes import _matpower_holds

    n = _pair()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.loads_t.p_set["d"] = [12.0, 6.0]
    n.buses_t.v_mag_pu_set["grid"] = [1.04, 1.01]
    for at, volts in zip(n.snapshots, (1.04, 1.01)):
        text, m = io_router._matpower_text(n, at), pypsa.Network()
        io_router._parse_matpower(m, text)
        assert m.buses["v_mag_pu_set"].iloc[0] == volts
        assert _matpower_holds(n, m, text) is True


def test_a_generator_of_a_later_period_holds_no_voltage_yet():
    n = _hours(periods=True)
    n.add("Bus", "far", v_nom=20.0)
    n.add("Line", "to far", bus0="mv", bus1="far", x=1.0, s_nom=9.0)
    n.add("Generator", "later", bus="far", control="PV", p_nom=5.0, build_year=2040)
    for period, kind in ((2030, 1), (2040, 2)):
        at, _ = io_router._matpower_hour(n, period=period)
        text = io_router._matpower_text(n, at)
        assert _rows(text, "bus")[-1][1] == kind
        assert _rows(text, "gen")[-1][7] == kind - 1
        m = _read(n, text)
        assert _check(n, m, text) is True
        m.generators.loc[m.generators.index[-1], "active"] = period == 2030
        assert _check(n, m, text) is False


def test_the_chats_export_takes_the_hour_and_the_period_and_names_them(monkeypatch):
    from services import chat_tools
    from tests.conftest import install_network_into_backend

    install_network_into_backend(_hours(periods=True))
    kept = []
    monkeypatch.setattr(
        chat_tools,
        "_save_agent_export",
        lambda content, *_: kept.append(content.decode()) or {"file_id": "f"},
    )
    got = chat_tools.export_matpower("2030-01-01T03:00", 2040)
    at = got["exported_snapshot"]
    assert (got["file_id"], at["snapshot"], at["period"], at["demand_mw"]) == (
        "f",
        "2030-01-01T03:00:00",
        2040,
        3,
    )
    assert "%% Snapshot: 2040 2030-01-01 03:00:00. Demand" in kept[0]


def test_a_page_on_another_address_can_read_the_exports_headers():
    from starlette.middleware.cors import CORSMiddleware

    from main import app

    cors = next(m for m in app.user_middleware if m.cls is CORSMiddleware)
    assert {io_router.SNAPSHOT_HEADER, io_router.NOT_CARRIED_HEADER} <= set(
        cors.kwargs["expose_headers"]
    )


@pytest.mark.parametrize("end", ["bus0", "bus1"])
@pytest.mark.parametrize("table", ["lines", "transformers"])
def test_a_branch_whose_bus_is_not_in_the_network_is_named(table, end):
    n = _voltages()
    static = getattr(n, table)
    name = static.index[0]
    static.loc[name, end] = "gone"
    with pytest.raises(HTTPException) as refused:
        io_router._matpower_text(n)
    assert (refused.value.status_code, refused.value.detail) == (
        422,
        f"The bus of “{name}” is not in the network: “gone”. Choose another bus for it.",
    )
