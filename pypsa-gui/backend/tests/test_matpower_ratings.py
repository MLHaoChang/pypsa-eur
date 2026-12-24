# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""In a MATPOWER case a rateA of 0 is no limit. The import assumes a rating that never limits, marked as assumed; a
rating that the user enters takes its place without a change of the impedance; the export writes 0 again."""

import json

import numpy as np
import pandas as pd
import pypsa
import pytest

from gridspine.ingest import ratings
from routers import io as io_router
from services import assistant_tools, assumed_rating, workflow_tools
from services.pypsa_service import PyPSAService
from tests.fixtures.matpower_cases import CASE5, CASE14


def _read(text):
    n = pypsa.Network()
    io_router._parse_matpower(n, text)
    return n


def _sources(n):
    return [
        source
        for t in (n.lines, n.transformers)
        if len(t)
        for source in t["s_nom_source"]
    ]


def _import(client, text):
    return client.post(
        "/api/io/import/matpower", files={"file": ("case.m", text.encode())}
    )


def _admittances(n):
    """Each transformer's r, x, g and b on 1 MVA, which are its values in ohms and siemens at its voltage."""
    m = n.copy()
    m.calculate_dependent_values()
    return m.transformers.sort_index()[["r_pu", "x_pu", "g_pu", "b_pu"]].to_numpy(float)


def _voltages(n):
    n = n.copy()
    n.lpf()
    assert n.pf(use_seed=True).converged.all(axis=None)
    v = n.buses_t.v_mag_pu.iloc[0] * np.exp(1j * n.buses_t.v_ang.iloc[0])
    return v.reindex(n.buses.index).to_numpy()


# ── the import ───────────────────────────────────────────────────────────


def test_a_case_with_and_without_ratings_costs_what_is_published():
    """The PJM 5-bus case: its least cost with the two limits is 17 479.90 $/h (MATPOWER, DC OPF). With a rating of 0
    on the other four lines there is no plan at all, since nothing can flow on them."""
    n = _read(CASE5)
    assert _sources(n) == ["file", *["assumed"] * 4, "file"]
    assert n.lines["s_nom"].iloc[[0, 5]].tolist() == [400, 240]
    # Ten times the load of 1000 MW and 328.69 Mvar.
    assert set(n.lines["s_nom"].iloc[1:5]) == {
        np.ceil(10 * sum(np.hypot(p, p * 0.3287) for p in (300, 300, 400)))
    }
    status = n.optimize(solver_name="highs", log_to_console=False)
    assert status[0] == "ok"
    assert n.objective == pytest.approx(17479.90, abs=0.01)
    assert n.lines_t.p0.abs().iloc[0].iloc[5] == pytest.approx(
        240
    )  # the stated limit is the one that binds


def test_no_branch_of_the_14_bus_case_is_a_limit():
    n = _read(CASE14)
    assert _sources(n) == ["assumed"] * 20 and len(n.transformers) == 3
    load = ratings.total_load_mva(n.loads)
    assert set(n.lines["s_nom"]) == set(n.transformers["s_nom"]) == {np.ceil(10 * load)}
    # The published impedances on the case's 100 MVA.
    np.testing.assert_allclose(_admittances(n)[:, 1] * 100, [0.20912, 0.55618, 0.25202])
    np.testing.assert_allclose(n.transformers["tap_ratio"], [0.978, 0.969, 0.932])


def _case(rate, *, rest=" 0 0 0.95 0 1", kv=(110, 20), load=5.0):
    return f"""mpc.baseMVA = 100;
mpc.bus = [
 1 3 0 0 0 0 1 1 0 {kv[0]} 1 1.1 0.9;
 2 1 {load} 2 0 0 1 1 0 {kv[1]} 1 1.1 0.9;
];
mpc.gen = [
 1 0 0 9 -9 1 100 1 50 0;
];
mpc.branch = [
 1 2 0.01 0.1 0.02 {rate}{rest};
];"""


@pytest.mark.parametrize("rest", [" 0 0 0.95 0 1", " 0 0 0 0 1"])
@pytest.mark.parametrize(
    "rate, s_nom, source",
    [
        ("0", 1000, "assumed"),
        ("0.0", 1000, "assumed"),
        ("Inf", 1000, "assumed"),
        ("100", 100, "file"),
        ("9999", 9999, "file"),
        ("0.001", 0.001, "file"),
    ],
)
def test_a_rating_is_read_as_the_format_means_it(rate, s_nom, source, rest):
    """10 times the case's base of 100 MVA is more here than the load and the floor of the 110 kV class."""
    n = _read(_case(rate, rest=rest))
    (branch,) = [row for t in (n.lines, n.transformers) for _, row in t.iterrows()]
    assert (branch["s_nom"], branch["s_nom_source"]) == (s_nom, source)


@pytest.mark.parametrize("rate", ["-1", "NaN", "-Inf"])
def test_a_rating_that_is_none_is_refused_by_the_branchs_name(client, rate):
    got = _import(client, _case(rate))
    assert got.status_code == 422
    assert "MATPOWER branch 1 (bus 1 to bus 2) has a rateA of" in got.json()["detail"]


def test_a_row_that_ends_before_the_rating_has_no_limit():
    n = _read(_case("", rest=""))
    assert n.lines["s_nom_source"].tolist() == ["assumed"]


def test_a_phase_shifter_without_a_ratio_has_a_ratio_of_1():
    n = _read(_case("100", rest=" 0 0 0 10 1"))
    assert n.transformers[["tap_ratio", "phase_shift"]].values.tolist() == [[1, 10]]


def test_a_load_that_is_off_does_not_count():
    n = _read(_case("0", load=200))
    assert n.transformers["s_nom"].tolist() == [np.ceil(10 * np.hypot(200, 2))]


def test_the_import_says_how_many_ratings_it_assumed(client):
    summary = _import(client, CASE5).json()
    assert summary["assumed_ratings"] == 4
    (note,) = summary["notes"]
    assert note.startswith(
        "The file states no limit (rateA 0) for 4 branches: "
        "“line_2”, “line_3”, “line_4”, “line_5”. The app assumes"
    )
    entries = client.get("/api/changelog/").json()
    assert any("4 assumed ratings" in e["description"] for e in entries)
    one = _import(client, _case("0")).json()
    assert (
        "for 1 branch: “transformer_1”. The app assumes a rating too high to limit it"
        in one["notes"][0]
    )
    many = _import(client, CASE14).json()
    assert " and 15 more. The app assumes" in many["notes"][-1]
    none = _import(client, _case("40")).json()
    assert (none["assumed_ratings"], none["notes"]) == (0, [])


def test_the_import_flags_no_assumed_rating_as_out_of_range(client):
    assert not [
        f for f in _import(client, CASE5).json()["range_flags"] if "s_nom" in str(f)
    ]


def test_a_build_without_gridspine_assumes_the_same(monkeypatch):
    import builtins
    import importlib.util

    real = builtins.__import__

    def without(name, *a, **k):
        if name.startswith("gridspine"):
            raise ImportError(name)
        return real(name, *a, **k)

    spec = importlib.util.spec_from_file_location(
        "assumed_rating_alone", assumed_rating.__file__
    )
    alone = importlib.util.module_from_spec(spec)
    with monkeypatch.context() as m:
        m.setattr(builtins, "__import__", without)
        spec.loader.exec_module(alone)
    assert alone.assumed_rating_mva is not ratings.assumed_rating_mva
    edges = [
        v
        for kv in (1.0, 36.0, 150.0, 300.0)
        for v in (np.nextafter(kv, 0), kv, np.nextafter(kv, 999))
    ]
    for load in (0.0, 0.01, 33.33, 5000.0):
        for kv in [(v,) for v in edges] + [
            (),
            (0.0,),
            (float("nan"),),
            (0.4, 110.0),
            (float("nan"), 20.0),
        ]:
            assert alone.assumed_rating_mva(load, *kv) == ratings.assumed_rating_mva(
                load, *kv
            ), (load, kv)
    loads = pd.DataFrame(
        {
            "p_set": [3.0, 5.0, 100.0],
            "q_set": [4.0, 0.0, 0.0],
            "active": [True, True, False],
        }
    )
    assert alone.total_load_mva(loads) == ratings.total_load_mva(loads) == 10


# ── a rating that the user enters ────────────────────────────────────────


def test_the_assumed_number_does_not_change_the_impedance():
    small, large = _read(_case("0")), _read(_case("0", load=5000))
    assert small.transformers["s_nom"].item() != large.transformers["s_nom"].item()
    np.testing.assert_allclose(_admittances(small), _admittances(large))


@pytest.fixture
def opened(install_network):
    """The 14-bus case in the app, its voltages given; its transformers' T circuit has a branch to earth."""
    n = install_network(_read(CASE14.replace(" 0 1 1.06 0.94;", " 132 1 1.06 0.94;")))
    n.transformers["g"], n.transformers["b"] = 0.02, -0.3
    return n


#: The routes want the name and the ends with every edit, as the edit form sends them.
ENDS = {"name": "transformer_2", "bus0": "bus_4", "bus1": "bus_9"}


def _single(client, attrs):
    got = client.put("/api/network/transformers/transformer_2", json=ENDS | attrs)
    assert got.status_code == 200, got.text


def _bulk(client, attrs):
    from services import chat_tools

    chat_tools.bulk_update_components("Transformer", ["transformer_2"], attrs)


def _chat(client, attrs):
    from services import chat_tools

    chat_tools.update_component("Transformer", "transformer_2", ENDS | attrs)


@pytest.mark.parametrize("edit", [_single, _bulk, _chat])
def test_an_entered_rating_keeps_the_impedance_and_the_flow(client, opened, edit):
    n, before = opened, opened.copy()
    edit(client, {"s_nom": 60.0})
    assert n.transformers["s_nom_source"].sort_index().tolist() == [
        "assumed",
        "file",
        "assumed",
    ]
    assert n.transformers.at["transformer_2", "s_nom"] == 60
    # 0.55618 on 100 MVA is 0.333708 on 60 MVA.
    assert n.transformers.at["transformer_2", "x"] == pytest.approx(0.333708)
    np.testing.assert_allclose(_admittances(n), _admittances(before))
    np.testing.assert_allclose(_voltages(n), _voltages(before), atol=1e-9)

    # From here on it is the user's own: per unit of the rating, as for every transformer in the app.
    edit(client, {"s_nom": 120.0})
    assert n.transformers.at["transformer_2", "x"] == pytest.approx(0.333708)


def test_an_edit_keeps_the_transformers_circuit(client, opened):
    """A pi circuit stays one: as a T circuit, the same numbers are another transformer."""
    before = _admittances(opened)
    _single(client, {"capital_cost": 1.0})
    assert set(opened.transformers["model"]) == {"pi"}
    np.testing.assert_allclose(_admittances(opened), before)


def test_what_is_entered_with_the_rating_stays_as_entered(client, opened):
    n, before = opened, _admittances(opened)
    _single(client, {"s_nom": 60.0, "x": 0.12})
    assert n.transformers.at["transformer_2", "x"] == 0.12
    after = _admittances(n)
    np.testing.assert_allclose(after[1, [0, 2, 3]], before[1, [0, 2, 3]])


def test_another_value_leaves_the_rating_assumed(client, opened):
    x = opened.transformers.at["transformer_2", "x"]
    _single(client, {"tap_ratio": 0.98})
    row = opened.transformers.loc["transformer_2"]
    assert (row["s_nom_source"], row["x"]) == ("assumed", x)


@pytest.mark.parametrize("s_nom", [0.0, float("inf")])
def test_a_rating_that_no_impedance_can_be_put_on_leaves_it(s_nom):
    n = _read(_case("0"))
    before = n.transformers.iloc[0].copy()
    n.transformers["s_nom"] = s_nom
    assumed_rating.mark_entered(
        n, "Transformer", "transformer_1", {"s_nom": before["s_nom"]}
    )
    after = n.transformers.iloc[0]
    assert after["s_nom_source"] == "file" and after["x"] == before["x"]


def test_a_network_without_the_marks_takes_a_rating_as_before(client, install_network):
    n = _read(CASE14)
    n.transformers.drop(columns="s_nom_source", inplace=True)
    install_network(n)
    x = n.transformers.at["transformer_2", "x"]
    _single(client, {"s_nom": 60.0})
    assert n.transformers.at["transformer_2", "s_nom"] == 60
    assert n.transformers.at["transformer_2", "x"] == x
    assert "s_nom_source" not in n.transformers


def test_an_assumed_rating_cannot_become_0(client, opened):
    """The impedance is per unit of it, so 0 and then the real rating would lose the ohms."""
    before = opened.transformers.loc["transformer_2"].copy()
    got = client.put(
        "/api/network/transformers/transformer_2", json=ENDS | {"s_nom": 0.0}
    )
    assert got.status_code == 422
    assert "Enter the real rating, or keep" in got.text
    pd.testing.assert_series_equal(opened.transformers.loc["transformer_2"], before)


@pytest.mark.parametrize("edit", [_bulk, _chat])
def test_nor_through_the_table_or_the_chat(client, opened, edit):
    before = opened.transformers.loc["transformer_2"].copy()
    with pytest.raises(Exception, match="Enter the real rating, or keep"):
        edit(client, {"s_nom": 0.0})
    pd.testing.assert_series_equal(opened.transformers.loc["transformer_2"], before)


def test_a_stated_rating_and_a_line_may_be_0(client, opened):
    _single(client, {"s_nom": 60.0})
    _single(client, {"s_nom": 0.0})
    assert opened.transformers.at["transformer_2", "s_nom"] == 0
    line = opened.lines.loc["line_1"]
    got = client.put(
        "/api/network/lines/line_1",
        json={"name": "line_1", "bus0": line["bus0"], "bus1": line["bus1"], "s_nom": 0},
    )
    assert got.status_code == 200, got.text
    assert opened.lines.at["line_1", "s_nom_source"] == "file"


def test_a_transformer_with_a_type_keeps_its_stored_values():
    n = _read(_case("0"))
    n.transformers["type"] = "40 MVA 110/20 kV"
    x, old = n.transformers["x"].item(), n.transformers["s_nom"].item()
    n.transformers["s_nom"] = 40.0
    assumed_rating.mark_entered(n, "Transformer", "transformer_1", {"s_nom": old})
    assert n.transformers["x"].item() == x


def test_a_line_keeps_its_ohms(client, opened):
    x = opened.lines.at["line_1", "x"]
    ends = {"name": "line_1", "bus0": "bus_1", "bus1": "bus_2"}
    assert (
        client.put(
            "/api/network/lines/line_1", json={**ends, "s_nom": 150.0}
        ).status_code
        == 200
    )
    row = opened.lines.loc["line_1"]
    assert (row["s_nom"], row["s_nom_source"], row["x"]) == (150, "file", x)


def test_undo_brings_the_assumed_rating_and_its_impedance_back(client, opened):
    before = opened.transformers.copy()
    _single(client, {"s_nom": 60.0})
    assert client.post("/api/network/undo").status_code == 200
    back = pd.DataFrame(client.get("/api/network/transformers").json()).set_index(
        "name"
    )
    columns = ["s_nom", "r", "x", "g", "b"]
    pd.testing.assert_frame_equal(back[columns], before[columns], check_names=False)
    assert back["s_nom_source"].tolist() == ["assumed"] * 3


def test_the_chats_edit_card_shows_the_impedance_that_follows(opened):
    from harness import edit_card

    card = edit_card.preview(
        "update_component",
        {
            "component_class": "Transformer",
            "name": "transformer_2",
            "attrs": ENDS | {"s_nom": 60.0},
        },
    )
    shown = {r["field"]: (r["role"], r["new"]) for r in card["rows"]}
    assert shown["s_nom"][0] == "typed" and shown["s_nom_source"] == ("follows", "file")
    assert shown["x"][0] == "follows" and shown["x"][1] == pytest.approx(0.333708)


def test_an_experiments_rating_is_stated_too(opened):
    ctx = PyPSAService.get_active_context()
    change = workflow_tools.SensitivityChange(
        component_class="Line", names=["line_1"], attribute="s_nom", value=150.0
    )
    candidate, _, _ = assistant_tools._candidate(ctx, [change])
    assert candidate.network.lines["s_nom_source"].tolist()[:2] == ["file", "assumed"]


def test_an_experiment_that_repeats_the_assumed_number_leaves_it_assumed(opened):
    change = workflow_tools.SensitivityChange(
        component_class="Line",
        names=["line_1"],
        attribute="s_nom",
        value=float(opened.lines.at["line_1", "s_nom"]),
    )
    context = PyPSAService.get_active_context()
    candidate, _, _ = assistant_tools._candidate(context, [change])
    assert candidate.network.lines.at["line_1", "s_nom_source"] == "assumed"


# ── the export ───────────────────────────────────────────────────────────


def _rate_a(text):
    return [
        row[5]
        for row in (
            line.split()
            for line in text.split("mpc.branch = [\n")[1].split("];")[0].splitlines()
        )
    ]


def _export(client):
    got = client.get("/api/io/export/matpower")
    assert got.status_code == 200, got.text
    return got.text, json.loads(got.headers["x-exported-snapshot"])


def test_a_case_goes_out_with_the_limits_it_came_with(client, install_network):
    n = install_network(_read(CASE5))
    n.lines["s_nom_extendable"] = True  # still an assumed number
    text, said = _export(client)
    assert [float(v) for v in _rate_a(text)] == [400, 0, 0, 0, 0, 240]
    assert (said["assumed_ratings"], said["unrated"]) == (4, 0)
    assert (
        "%% Branches whose rating the app assumed, written as no limit (rateA 0): 4\n"
        in text
    )
    back = _read(text)
    assert _sources(back) == ["file", *["assumed"] * 4, "file"]


def test_a_transformer_goes_out_without_a_limit_and_with_its_impedance():
    back = _read(
        io_router._matpower_text(
            n := _read(CASE14.replace(" 0 1 1.06 0.94;", " 132 1 1.06 0.94;"))
        )
    )
    assert _sources(back) == ["assumed"] * 20
    np.testing.assert_allclose(_admittances(back), _admittances(n))


def test_a_rating_of_0_in_the_network_is_named_since_the_file_cannot_say_it(
    client, install_network
):
    n = _read(CASE5)
    n.lines["s_nom_source"] = "file"
    n.lines["s_nom"] = [0.0, float("nan"), float("inf"), 0.00001, 10.0, 0.0]
    install_network(n)
    text, said = _export(client)
    assert [float(v) for v in _rate_a(text)] == [0, 0, 0, 0.00001, 10, 0]
    assert (said["assumed_ratings"], said["unrated"]) == (0, 3)
    names = "“line_1”, “line_2”, “line_6”"
    assert f"so they are not limited: {names}\n" in text
    entries = client.get("/api/changelog/").json()
    assert any(
        e["description"].endswith(f"since their rating is 0: {names}") for e in entries
    )
    n.lines["s_nom"] = 0.0
    assert "“line_5” and 1 more\n" in _export(client)[0]
    n.lines.loc["line_6", "s_nom"] = 10.0
    assert "“line_5”\n" in _export(client)[0]


def test_a_line_with_an_assumed_rating_of_0_is_not_named_twice(client, install_network):
    n = _read(CASE5)
    n.lines["s_nom_source"] = ["assumed"] + ["file"] * 5
    n.lines["s_nom"] = [0.0] + [10.0] * 5
    install_network(n)
    assert (_export(client)[1]["assumed_ratings"], _export(client)[1]["unrated"]) == (
        1,
        0,
    )


def test_a_types_own_rating_goes_out():
    n = _read(_case("0"))
    n.transformers["type"] = "40 MVA 110/20 kV"
    assert [float(v) for v in _rate_a(io_router._matpower_text(n))] == [40]


def test_the_chats_check_of_the_file_reads_0_as_no_limit():
    from harness.outcomes import _matpower_holds

    n = _read(CASE14.replace(" 0 1 1.06 0.94;", " 132 1 1.06 0.94;"))
    n.lines.loc["line_1", ["s_nom", "s_nom_source"]] = [0.0, "file"]
    n.lines.loc["line_2", ["s_nom", "s_nom_source"]] = [90.0, "file"]
    n.lines.loc["line_3", ["s_nom", "s_nom_source"]] = [np.inf, "file"]
    n.transformers.loc["transformer_1", "s_nom_source"] = "file"
    n.transformers.loc["transformer_2", "type"] = "40 MVA 110/20 kV"
    # Another load than the assumed ratings were worked out from: the reader comes to other numbers.
    n.loads["p_set"] *= 1.5
    text = io_router._matpower_text(n)

    def holds(**changed):
        m = _read(text)
        for at, value in changed.items():
            table, row, column = at.split("__")
            getattr(m, table).at[row, column] = value
        return _matpower_holds(n, m, text)

    assert holds() is True
    assert (
        holds(lines__line_1__s_nom_source="file") is False
    )  # a limit that the network does not have
    assert holds(lines__line_2__s_nom_source="assumed") is False  # a limit that is lost
    assert holds(lines__line_2__s_nom=91.0) is False
    assert holds(transformers__transformer_1__s_nom_source="assumed") is False
    assert holds(transformers__transformer_2__s_nom_source="assumed") is False
    assert holds(transformers__transformer_3__s_nom_source="file") is False


# ── by hand ──────────────────────────────────────────────────────────────


def test_a_tap_and_a_phase_shift_have_the_formats_admittances():
    """MATPOWER's branch model: with y = 1/(r + jx) and the tap t = ratio·e^(j·angle) at the from bus,
    Yff = (y + jb/2)/ratio², Yft = -y/conj(t), Ytf = -y/t, Ytt = y + jb/2."""
    n = _read(_case("0", rest=" 0 0 0.95 30 1"))
    n.determine_network_topology()
    sub = n.sub_networks.obj.iloc[0]
    sub.calculate_Y()
    y, half, t = 1 / (0.01 + 0.1j), 0.01j, 0.95 * np.exp(1j * np.pi / 6)
    by_hand = (
        np.array([[(y + half) / 0.95**2, -y / np.conj(t)], [-y / t, y + half]]) * 100
    )
    order = [list(sub.buses_o).index(b) for b in ("bus_1", "bus_2")]
    np.testing.assert_allclose(
        sub.Y.toarray()[np.ix_(order, order)], by_hand, rtol=1e-9
    )
