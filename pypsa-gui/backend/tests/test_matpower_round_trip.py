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
        "\t1  50.0  0  999  -999  1.05  100  1  ",
        "\t2  25.0  0  999  -999  1.0  100  0  ",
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


def _read(n):
    m = pypsa.Network()
    io_router._parse_matpower(m, io_router._matpower_text(n))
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
    # Its loads are time series, which the file names as left out.
    for load, bus in n.loads["bus"].items():
        p, q = (n.loads_t[a][load].iloc[0] for a in ("p_set", "q_set"))
        m.add(
            "Load", load, bus=f"bus_{n.buses.index.get_loc(bus) + 1}", p_set=p, q_set=q
        )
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


def test_the_file_and_the_answer_say_what_is_left_out(client):
    from services.pypsa_service import PyPSAService

    n = _pair()
    n.add("Transformer", "unsized", bus0="hv", bus1="mv", x=0.1, s_nom=0.0)
    n.add("Link", "hvdc", bus0="grid", bus1="end", p_nom=5)
    n.add("Load", "hourly", bus="mv", p_set=[3.0], q_set=[1.0])
    PyPSAService.set_network(n)
    got = client.get("/api/io/export/matpower")
    assert json.loads(got.headers["x-not-carried"]) == {
        "Link": 1,
        "Load": 1,
        "Transformer": 1,
        "series": 2,
    }
    assert (
        "%% Not in this file: Link (1), Load (1), Transformer (1), series (2)\n"
        in got.text
    )
    assert "%% The demand of loads given by the hour is missing" in got.text
    assert "nan" not in got.text and "inf" not in got.text.replace("info", "")


def test_a_file_that_holds_everything_says_nothing(client):
    from services.pypsa_service import PyPSAService

    PyPSAService.set_network(_pair())
    got = client.get("/api/io/export/matpower")
    assert (
        json.loads(got.headers["x-not-carried"]) == {}
        and "Not in this file" not in got.text
        and "is missing" not in got.text
    )


def test_a_case_file_with_transformers_and_shunts_reads_as_published():
    """MATPOWER's own form of a branch: 0 is a line, any ratio a transformer; no rating is the case's base."""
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
    assert (a.s_nom, a.x, a.tap_ratio, a.phase_shift, a.active) == (
        100,
        0.2,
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
        == "The branches' values cannot be read: the network does not have the type no such line."
    )
    for k in range(5):
        n.add("Line", f"odd{k}", bus0="mv", bus1="end", type=f"{k}\ud800" + "y" * 500)
    with pytest.raises(HTTPException) as refused:
        io_router._matpower_text(n)
    said = refused.value.detail
    assert "the types no such line, 0 yyy" in said and said.endswith(" and 3 more.")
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
