"""
Room on the grid import for the loss of one unit (``services.solver.import_room``), the order in which it and the
reserves are given up (``normal_operation.dispatch``), and how equal units share the work (``sharing``).

A site of one load on one bus behind one transformer of 35 MVA and a Link of 40 MW, with two equal engines of 10 MW.
"""

from __future__ import annotations

import dataclasses
import math

import types

import pandas as pd
import pypsa
import pytest
from gridspine.schema.island import validate_island_config

from services.integrated_design import contracts as C
from services.integrated_design import engine, normal_operation
from services.integrated_design import grid_checks as G
from services.integrated_design import sharing
from services.solver import import_room as R
from services.solver_service import SolverConfig

HOURS = pd.date_range("2030-01-01", periods=3, freq="h")


def site(load=38.0, **engine):
    n = pypsa.Network()
    n.set_snapshots(HOURS)
    n.add("Bus", ["grid", "mv"], carrier="AC", v_nom=[110.0, 20.0])
    n.add("Generator", "grid", bus="grid", p_nom=100.0, marginal_cost=10.0)
    n.add("Link", "grid_import", bus0="grid", bus1="mv", p_nom=40.0)
    for name in ("e1", "e2"):
        n.add("Generator", name, bus="mv", p_nom=10.0, marginal_cost=50.0, **engine)
    n.add("Load", "l", bus="mv", p_set=load)
    return n


def campus(sn=35.0, vk=0.0, pf=1.0, **more):
    transformer = {"hv_bus": "PCC", "lv_bus": "MV", "sn_mva": {"value": sn}, "vk_percent": {"value": vk},
                   "vkr_percent": {"value": 0.0}, "pypsa_name": "grid_import"}  # fmt: skip
    units = {
        "L": {"kind": "load", "bus": "MV", "pypsa_name": "l", "pf": {"value": pf}},
        "E1": {"kind": "genset", "bus": "MV", "pypsa_name": "e1"},
        "E2": {"kind": "genset", "bus": "MV", "pypsa_name": "e2"},
    }
    spec = {"pcc": {"bus": "PCC", "vn_kv": 110.0}, "buses": {"MV": {"vn_kv": 20.0, "pypsa_name": "mv"}},
            "transformers": {"T": transformer}, "units": units}  # fmt: skip
    return {"campus": {**spec, **more}}


def parts(n, **given):
    return R.parts_of(n, campus(**given))[0]


def test_the_limit_is_what_the_rating_leaves_beside_the_reactive_power():
    n = site()
    (part,), untold = R.parts_of(n, campus(sn=50.0, vk=10.0, pf=0.95))
    q = 38.0 * math.tan(math.acos(0.95)) + 50.0 * 0.10
    assert untold == ()
    assert part.limit.iloc[0] == pytest.approx(math.sqrt(50.0**2 - q**2))
    assert {f.name for f in part.sources} == {"e1", "e2"}


def test_without_a_rating_no_room_is_asked_for():
    spec = campus()
    del spec["campus"]["transformers"]["T"]["sn_mva"]
    got, untold = R.parts_of(site(), spec)
    assert got == () and "rating" in untold[0]


def dispatch(n, tmp_path, **given):
    return normal_operation.dispatch(n, SolverConfig(), tmp_path, **given)


def test_each_engine_can_be_lost_and_the_import_still_carries_the_rest(tmp_path):
    n = site()
    room = parts(n)
    plain, held = dispatch(n, tmp_path), dispatch(n, tmp_path, room=room)
    assert plain.solved.links_t.p0["grid_import"].iloc[0] == pytest.approx(38.0)
    assert (R.carried(held.solved, room[0]) <= 35.0 + R.TOUCH_MW).to_numpy().all()
    assert held.without_room is None
    assert held.room_eur == pytest.approx(held.running_eur - plain.running_eur)
    assert held.room_eur > 0


def test_room_that_no_way_to_run_keeps_is_said_and_the_site_still_runs(tmp_path):
    n = site(load=50.0)
    held = dispatch(n, tmp_path, room=parts(n))
    assert held.state == C.SERVED
    assert held.without_room == normal_operation.ROOM_NEVER


def test_a_solve_without_an_answer_shows_nothing(tmp_path, monkeypatch):
    asked = []

    def stuck(n, cfg, folder, rule, stop):
        asked.append(bool(getattr(n, R.ATTR, ())))
        if asked[-1]:
            return normal_operation.Normal(C.NOT_SOLVED, ended="time_limit")
        return normal_operation.Normal(C.SERVED, running_eur=1.0, solved=n)

    monkeypatch.setattr(normal_operation, "_dispatch", stuck)
    n = site()
    got = dispatch(n, tmp_path, room=parts(n))
    assert asked == [True, False]
    assert got.without_room == normal_operation.ROOM_UNDECIDED


def test_a_load_flow_over_the_rating_lowers_the_limit_for_every_hour(tmp_path):
    n = site()
    held = dispatch(n, tmp_path, room=parts(n))
    row = {"contingency_id": "E1", "worst_loading_pct": 104.0, "worst_loading_branch": "PCC-MV-1", "worst_loading_hour": 0}  # fmt: skip
    (lowered,) = G._over_after_loss({"rows": [row]}, campus()["campus"], held)
    carried = float(R.carried(held.solved, held.room[0])["e1"].iloc[0])
    q = math.sqrt((1.04 * 35.0) ** 2 - carried**2)
    assert lowered.limit.tolist() == pytest.approx([math.sqrt(35.0**2 - q**2)] * 3)
    assert G._over_after_loss({"rows": [{**row, "worst_loading_pct": 99.0}]}, campus()["campus"], held) is None  # fmt: skip


def solved(n, e1, e2, imported):
    n.generators_t.p = pd.DataFrame({"e1": e1, "e2": e2}, index=HOURS)
    n.links_t.p1 = pd.DataFrame({"grid_import": [-imported] * 3}, index=HOURS)
    return n


def outputs(n):
    return n.generators_t.p[["e1", "e2"]].iloc[0].tolist()


def test_equal_engines_share_over_as_many_as_the_room_asks_for():
    n = solved(site(), 9.0, 0.0, 29.0)
    sharing.share(n, {}, parts(n))
    assert outputs(n) == [4.5, 4.5]


def test_without_room_to_keep_no_engine_is_started():
    n = solved(site(), 9.0, 0.0, 29.0)
    sharing.share(n, {})
    assert outputs(n) == [9.0, 0.0]


def test_engines_are_not_shared_below_their_minimum_load():
    n = solved(site(), 4.0, 0.0, 32.0)
    sharing.share(n, settings(p_min_pu=0.3), parts(n))
    assert outputs(n) == [4.0, 0.0]


@pytest.mark.parametrize("campus_bus,shares", [("mv", [4.5, 4.5]), ("lv", [9.0, 0.0])])
def test_engines_are_equal_by_their_values_whoever_stated_them(campus_bus, shares):
    n = solved(site(), 9.0, 0.0, 29.0)
    units = settings()
    units["e2"]["sources"] = {k: "user" for k in units["e2"]["sources"]}
    units["e1"]["sources"] = {k: "assumed" for k in units["e1"]["sources"]}
    campus = {"e1": {"bus": "mv"}, "e2": {"bus": campus_bus}}
    sharing.share(n, units, parts(n), campus=campus)
    assert outputs(n) == shares


@pytest.mark.parametrize("engine", [{"start_up_cost": 100.0}, {"ramp_limit_up": 0.1}])
def test_engines_whose_hours_are_tied_are_shared_only_where_the_ties_hold(engine):
    n = solved(site(**engine), [0.0, 9.0, 9.0], [0.0, 0.0, 0.0], 29.0)
    sharing.share(n, {}, parts(n))
    assert n.generators_t.p["e1"].tolist() == [0.0, 9.0, 9.0]


@pytest.mark.parametrize("units", [{"e1": {"H_s": 1.5}}, None])
def test_unequal_engines_keep_their_own_work(units):
    n = solved(site(), 9.0, 0.0, 29.0)
    if units is None:
        n.generators.loc["e2", "marginal_cost"] = 51.0
    sharing.share(n, units, parts(n))
    assert outputs(n) == [9.0, 0.0]


def test_equal_grid_forming_batteries_run_at_the_same_share():
    n = site()
    for name in ("b1", "b2"):
        n.add("StorageUnit", name, bus="mv", p_nom=8.0, max_hours=2.0, cyclic_state_of_charge=True)  # fmt: skip
    for attr, b1, b2 in (("p", -8.0, 8.0), ("p_store", 8.0, 0.0), ("p_dispatch", 0.0, 8.0), ("state_of_charge", 2.0, 0.0)):  # fmt: skip
        n.storage_units_t[attr] = pd.DataFrame({"b1": b1, "b2": b2}, index=HOURS)
    units = {x: {"control": "gfm_droop"} for x in ("b1", "b2")}
    assert sharing.share(n, units) == (
        len(HOURS),
        ("b1", "b2"),
    )  # one charges as one discharges
    t = n.storage_units_t
    assert [t[a].iloc[0].tolist() for a in ("p", "p_store", "p_dispatch", "state_of_charge")] == [[0.0, 0.0], [4.0, 4.0], [4.0, 4.0], [1.0, 1.0]]  # fmt: skip


def test_no_engine_that_ran_is_switched_off():
    n = solved(site(), 2.0, 2.0, 34.0)
    sharing.share(n, {})
    assert outputs(n) == [2.0, 2.0]


@pytest.mark.parametrize(
    "committed,shares", [(("e1", "e2"), [4.5, 4.5]), ((), [9.0, 0.0])]
)
def test_a_committed_engine_takes_the_minimum_of_its_electrical_data(committed, shares):
    n = solved(site(p_min_pu=0.6), 9.0, 0.0, 29.0)
    sharing.share(n, settings(p_min_pu=0.3), parts(n), committed)
    assert outputs(n) == shares


def settings(**given):
    """The units of the settings for running without the grid, as the project's file is read."""
    values = dict(q_droop_pct=4.0, H_s=1.5, T_g_s=0.5, ramp_pu_per_s=0.3, start_s=30.0, sync_s=30.0, load_step_max_pct=50.0, cos_phi_r=0.8, xd_sat=1.8)  # fmt: skip
    tagged = {k: {"value": v, "source": "user"} for k, v in {**values, **given}.items()}
    one = {"kind": "genset", "governor": "isochronous", "excitation": "avr_shunt", "neutral_earthing": "solid", **tagged}  # fmt: skip

    def t(x):
        return {"value": x, "source": "user"}

    limits = {
        "rocof_hz_per_s": t(1.0),
        "f_min_hz": t(47.5),
        "f_max_hz": t(51.5),
        "qss_band_hz": t(1.0),
    }
    requirements = {"bridge_s": t(1.0), "sustained_h": t(1.0), "rocof_window_ms": t(500.0), "gfm_margin": t(0.0),
                    "scenarios": ["seamless"], "frequency_limits": {"transition": limits, "steady_island": limits}}  # fmt: skip
    raw = {"units": {"e1": one, "e2": one}, "requirements": requirements}
    return validate_island_config(raw)["units"]


def two_feeders():
    n = site()
    n.add("Bus", "mv2", carrier="AC", v_nom=20.0)
    n.add("Link", "grid_import_2", bus0="grid", bus1="mv2", p_nom=40.0)
    n.add("Load", "l2", bus="mv2", p_set=10.0)
    n.add("Generator", "e3", bus="mv2", p_nom=10.0, marginal_cost=50.0)
    spec = campus()["campus"]
    spec["buses"]["MV2"] = {"vn_kv": 20.0, "pypsa_name": "mv2"}
    spec["transformers"]["T2"] = {
        **spec["transformers"]["T"],
        "lv_bus": "MV2",
        "pypsa_name": "grid_import_2",
    }
    spec["units"]["E3"] = {"kind": "genset", "bus": "MV2", "pypsa_name": "e3"}
    spec["units"]["L2"] = {
        "kind": "load",
        "bus": "MV2",
        "pypsa_name": "l2",
        "pf": {"value": 1.0},
    }
    return n, spec


@pytest.mark.parametrize("tied", [False, True])
def test_two_connections_are_two_rows_unless_their_buses_are_tied(tied):
    n, spec = two_feeders()
    if tied:
        spec["cables"] = {"C": {"from_bus": "MV", "to_bus": "MV2"}}
    got, untold = R.parts_of(n, {"campus": spec})
    assert untold == ()
    assert sorted(len(p.imports) for p in got) == ([2] if tied else [1, 1])
    assert sorted(float(p.rating) for p in got) == ([70.0] if tied else [35.0, 35.0])


@pytest.mark.parametrize(
    "vk, limit, full_at", [(10.0, 40.0, (40.0, 40.0)), (5.0, 30.0, (60.0, 30.0))]
)
def test_transformers_in_parallel_share_the_import_by_their_impedance(
    vk, limit, full_at
):
    n, spec = site(), campus()["campus"]
    first = spec["transformers"]["T"]
    for key, value in (("T", 10.0), ("T2", vk)):
        spec["transformers"][key] = {**first, "sn_mva": {"value": 20.0}, "vk_percent": {"value": value}, "vkr_percent": {"value": 0.0}, "pypsa_name": f"grid_{key}"}  # fmt: skip
        n.add("Link", f"grid_{key}", bus0="grid", bus1="mv", p_nom=40.0)
    (part,), untold = R.parts_of(n, {"campus": spec})
    assert untold == ()
    assert float(part.rating) == pytest.approx(limit)
    # The loading a load flow gives of either one is of the import at which that one is full.
    assert dict(part.through) == pytest.approx(dict(zip(("grid_T", "grid_T2"), full_at, strict=True)))  # fmt: skip


def test_the_attribute_goes_also_when_the_solve_raises():
    n = site()
    with pytest.raises(RuntimeError):
        with R.held(n, parts(n)):
            raise RuntimeError
    assert not hasattr(n, R.ATTR)


def test_a_stop_during_the_solve_that_prices_the_room_ends_the_run(
    tmp_path, monkeypatch
):
    asked, real = [], normal_operation._dispatch

    def stopped(*a, **k):
        asked.append(1)
        if len(asked) > 1:
            raise InterruptedError
        return real(*a, **k)

    monkeypatch.setattr(normal_operation, "_dispatch", stopped)
    n = site()
    with pytest.raises(InterruptedError):
        dispatch(n, tmp_path, room=parts(n))
    assert len(asked) == 2


@pytest.mark.parametrize("contracted,told", [(30.0, True), (40.0, False)])
def test_an_import_above_its_contract_after_a_loss_is_said(tmp_path, contracted, told):
    n = site(load=33.0)
    n.links.loc["grid_import", "p_nom"] = contracted
    held = dispatch(n, tmp_path, room=parts(n))
    assert (held.after_loss is not None) == told
    if told:
        mw, limit = held.after_loss
        assert limit == contracted and contracted < mw <= 35.0 + R.TOUCH_MW


def test_an_hour_with_the_connection_open_is_not_above_its_capacity():
    n = solved(site(), [9.0, 0.0, 0.0], [0.0, 0.0, 0.0], 20.0)
    n.links_t.p_max_pu = pd.DataFrame({"grid_import": [0.0, 1.0, 1.0]}, index=HOURS)
    n.links_t.p1 = pd.DataFrame({"grid_import": [0.0, -20.0, -20.0]}, index=HOURS)
    assert R.after_loss(n, parts(n)) is None


def test_after_an_undecided_solve_with_reserves_the_room_is_not_tried_again(
    tmp_path, monkeypatch
):
    asked = []

    def stuck(n, cfg, folder, rule, stop):
        asked.append((bool(rule), bool(getattr(n, R.ATTR, ()))))
        if rule:
            return normal_operation.Normal(C.NOT_SOLVED, ended="time_limit")
        return normal_operation.Normal(C.SERVED, running_eur=1.0, solved=n)

    monkeypatch.setattr(normal_operation, "_dispatch", stuck)
    monkeypatch.setattr("services.solver.island.campus_f_hz", lambda folder: 50.0)
    n = site()
    cfg = SolverConfig(island_constraints=True)
    got = normal_operation.dispatch(n, cfg, tmp_path, island={"units": {}, "requirements": {}}, room=parts(n))  # fmt: skip
    assert asked == [(True, True), (False, False)]
    assert got.without_room == normal_operation.ROOM_UNDECIDED


def test_the_result_says_what_the_room_costs_or_why_it_is_not_kept():
    def told(untold=(), **given):
        normal = normal_operation.Normal(C.SERVED, running_eur=1_000_000.0, **given)
        return [x.id for x in engine._room_told(normal, set(untold))]

    assert told(room_eur=50_000.0) == ["import_room_cost"]
    assert told(without_room=normal_operation.ROOM_NEVER) == ["import_room"]
    assert told(after_loss=(44.0, 40.0)) == ["import_after_loss"]
    assert told() == []
    assert told(untold=("a rating is missing",)) == ["import_room_not_asked"]
    assert told(mixed_hours=2, mixed_units=("b1", "b2")) == ["equal_batteries"]


def test_the_sentences_about_the_room_read_as_agreed():
    def said(untold=(), **given):
        normal = normal_operation.Normal(C.SERVED, running_eur=1_000_000.0, **given)
        return [x.text for x in engine._room_told(normal, set(untold))]

    check = ". Whether the import then stays within its rating is for the check “Loss of one unit or branch”"
    lead = (
        "The design keeps no room on the grid import for the loss of one unit, because "
    )
    assert said(without_room="x") == [f"{lead}x{check}"]
    assert said(untold=(R.NO_STUDY,)) == [f"{lead}{R.NO_STUDY}"]
    assert said(room_eur=1234.0)[0].startswith(
        "Keeping room on the grid import for the loss of one unit adds €"
    )
    (near,) = said(after_loss=(40.04, 40.0))
    assert (
        "draws up to 40.04 MW" in near and "above the 40.00 MW import capacity" in near
    )
    (two,) = said(mixed_hours=1, mixed_units=("b1", "b2"))
    assert two.startswith("In 1 hour the optimisation charges one of the equal batteries “b1” and “b2” while the other discharges")  # fmt: skip
    assert "so in that hour" in two
    (many,) = said(mixed_hours=12, mixed_units=tuple("abcdefg"))
    assert (
        "some of the equal batteries “a”, “b”, “c”, “d”, “e” and 2 more while others discharge"
        in many
    )


def test_a_connection_without_a_rating_is_named():
    spec = campus()
    del spec["campus"]["transformers"]["T"]["sn_mva"]
    found, untold = R.parts_of(site(), spec)
    assert not found and untold == (R.NO_RATING.format(name="grid_import"),)


@pytest.mark.parametrize("unit,pct,told", [("e1", 101.0, True), ("e1", 99.0, False), ("grid_import", 101.0, False)])  # fmt: skip
def test_a_failed_check_names_the_room_only_where_the_import_is_overloaded(
    unit, pct, told
):
    n = site()
    normal = normal_operation.Normal(C.SERVED, solved=n)
    spec = campus()["campus"]
    spec["units"] = {"e1": {"pypsa_name": "e1"}}
    row = {
        "contingency_id": unit,
        "worst_loading_branch": "grid_import",
        "worst_loading_pct": pct,
    }
    assert G._import_overloaded({"rows": [row]}, spec, normal) == told


@pytest.mark.parametrize(
    "other,fits,behind",
    [
        (110.0, True, True),
        (130.0, True, False),
        (90.0, True, False),
        (110.0, False, False),
    ],  # fmt: skip
)
def test_a_set_that_the_room_made_dearer_than_the_next_is_said(other, fits, behind):
    def row(eur, fits=True):
        return types.SimpleNamespace(annual_cost_eur=eur, fits=lambda: fits)

    up = types.SimpleNamespace(chosen=0, simulated=(row(120.0), row(other, fits)))
    assert engine._ranked_behind(C.LIFETIME_COST, up, 100.0, 120.0) == behind
    assert not engine._ranked_behind(C.CAPEX, up, 100.0, 120.0)


def test_reserves_and_room_that_cannot_both_be_kept_leave_out_the_room(
    tmp_path, monkeypatch
):
    def either(n, cfg, folder, rule, stop):
        if rule and getattr(n, R.ATTR, ()):
            return normal_operation.Normal(C.NOT_SERVED)
        return normal_operation.Normal(C.SERVED, running_eur=1.0, solved=n)

    monkeypatch.setattr(normal_operation, "_dispatch", either)
    monkeypatch.setattr("services.solver.island.campus_f_hz", lambda folder: 50.0)
    cfg, n = SolverConfig(island_constraints=True), site()
    got = normal_operation.dispatch(n, cfg, tmp_path, island={"units": {}, "requirements": {}}, room=parts(n))  # fmt: skip
    assert got.without_room == normal_operation.ROOM_WITH_RESERVES
    assert got.without_rule is None


@dataclasses.dataclass
class Row:
    annual_cost_eur: float
    annual_parts: dict


@dataclasses.dataclass
class Up:
    row: Row
    chosen: int
    simulated: tuple
    confirmed: Row | None = None


def test_the_new_running_cost_keeps_battery_wear_in_its_own_part():
    row = Row(1100.0, {C.OPERATION: 1000.0, C.CELL_WEAR: 100.0})
    was = normal_operation.Normal(C.SERVED, running_eur=100.0, wear_eur=10.0)
    now = normal_operation.Normal(C.SERVED, running_eur=130.0, wear_eur=25.0)
    got = engine._repriced(Up(row, 0, (row,), row), was, now)
    assert got.simulated[0].annual_parts == {C.OPERATION: 1015.0, C.CELL_WEAR: 115.0}
    assert got.confirmed.annual_cost_eur == 1130.0


def test_an_import_drawn_as_an_import_and_an_export_link_is_counted_as_one():
    n = site()
    n.add("Link", "grid_export", bus0="dc", bus1="grid", p_nom=40.0)
    spec = campus()
    element = next(iter(spec["campus"]["transformers"].values()))
    element["pypsa_names"] = ["grid_export", "grid_import"]
    (part,), untold = R.parts_of(n, spec)
    assert [(f.name, f.side) for f in part.imports] == [
        ("grid_export", 0),
        ("grid_import", 1),
    ]
    assert untold == ()


def test_engines_with_their_own_energy_to_use_are_not_shared():
    n = site()
    n.generators.loc[["e1", "e2"], "e_sum_max"] = 1000.0
    n.optimize(solver_name="highs")
    before = n.generators_t.p.copy()
    sharing.share(n, {})
    pd.testing.assert_frame_equal(n.generators_t.p, before)


def test_a_switched_off_engine_takes_no_share():
    n = solved(site(), 9.0, 0.0, 29.0)
    n.generators["active"] = [x != "e2" for x in n.generators.index]
    sharing.share(n, {}, parts(n))
    assert outputs(n) == [9.0, 0.0]


@pytest.mark.parametrize("built,shares", [(10.0, [4.5, 4.5]), (3.0, [9.0, 0.0])])
def test_engines_share_within_the_size_that_was_built(built, shares):
    n = solved(site(), 9.0, 0.0, 29.0)
    n.generators.loc[["e1", "e2"], "p_nom_opt"] = built
    sharing.share(n, {})
    sharing.share(n, {}, parts(n))
    # Built at 3 MW the two cannot carry 9 MW, so the hour is left as it was solved.
    assert outputs(n) == shares


def test_committed_engines_are_marked_as_running_where_they_take_a_share():
    n = solved(site(committable=True), 9.0, 0.0, 29.0)
    n.generators_t.status = pd.DataFrame({"e1": 1.0, "e2": 0.0}, index=HOURS)
    sharing.share(n, {}, parts(n))
    assert n.generators_t.status.iloc[0].tolist() == [1.0, 1.0]


@pytest.mark.parametrize("start,after", [((1.0, 1.0), 0.5), ((2.0, 0.0), 1.0)])
def test_batteries_with_unequal_charge_at_the_start_are_left_as_solved(start, after):
    n = site()
    for name, charge in zip(("b1", "b2"), start):
        n.add("StorageUnit", name, bus="mv", p_nom=1.0, max_hours=2.0, state_of_charge_initial=charge)  # fmt: skip
    n.storage_units_t.p = pd.DataFrame({"b1": 1.0, "b2": 0.0}, index=HOURS)
    sharing.share(n, {x: {"control": "gfm_droop"} for x in ("b1", "b2")})
    assert n.storage_units_t.p["b1"].iloc[0] == after


def test_the_drafted_campus_reaches_the_sharing_after_a_real_solve(
    tmp_path, monkeypatch
):
    seen = {}
    share = sharing.share

    def spy(*args):
        seen.update(campus=args[-1])
        return share(*args)

    monkeypatch.setattr(sharing, "share", spy)
    n = site()
    n.buses.loc["grid", "eh_poc"] = True  # what the draft needs: the one marked PCC
    n.generators["carrier"] = ["", "gas", "gas"]
    n.remove("Generator", "grid")
    n.add("Generator", "supply", bus="grid", p_nom=100.0, marginal_cost=10.0, carrier="gas")  # fmt: skip
    assert dispatch(n, tmp_path).state == C.SERVED
    assert seen["campus"] and all(seen["campus"].values())


def test_a_dispatch_read_back_from_file_may_lack_the_flows_that_are_always_0(tmp_path):
    n = site(load=9.0)
    n.generators.loc[["e1", "e2"], "marginal_cost"] = 1.0  # nothing is imported
    held = dispatch(n, tmp_path, room=parts(n, sn=9.5))
    held.solved.export_to_netcdf(tmp_path / "kept.nc")
    back = dataclasses.replace(held, solved=pypsa.Network(tmp_path / "kept.nc"))
    assert "grid_import" not in back.solved.links_t.p1
    carried = R.carried(back.solved, back.room[0])
    assert carried.sum(axis=1).tolist() == pytest.approx([9.0] * 3)
    row = {"contingency_id": "E1", "worst_loading_pct": 103.0, "worst_loading_branch": "PCC-MV-1", "worst_loading_hour": 0}  # fmt: skip
    G._over_after_loss({"rows": [row]}, campus(sn=9.5)["campus"], back)


def test_a_battery_that_charges_takes_nothing_of_the_room(tmp_path):
    n = site(load=30.0)
    n.remove("Generator", ["e1", "e2"])
    n.generators_t.marginal_cost["grid"] = [1.0, 100.0, 100.0]
    n.links.loc["grid_import", "p_nom"] = 50.0
    n.add("StorageUnit", "b", bus="mv", p_nom=10.0, max_hours=1.0)
    unit = {"kind": "bess", "bus": "MV", "pypsa_name": "b"}
    load = {"kind": "load", "bus": "MV", "pypsa_name": "l", "pf": {"value": 1.0}}
    held = dispatch(n, tmp_path, room=parts(n, units={"B": unit, "L": load}))
    assert held.without_room is None
    assert held.solved.storage_units_t.p_store["b"].iloc[0] == pytest.approx(10.0)


def test_a_unit_drawn_as_several_counts_with_its_share(tmp_path):
    n = site()
    units = campus()["campus"]["units"]
    del units["E2"]
    n.remove("Generator", "e2")
    units["E1"]["pypsa_share"] = 0.5
    held = dispatch(n, tmp_path, room=parts(n, units=units))
    assert held.without_room is None
    assert held.solved.generators_t.p["e1"].iloc[0] >= 6.0 - R.TOUCH_MW


def test_the_import_counts_with_what_arrives_at_the_site(tmp_path):
    n = site()
    n.links.loc["grid_import", "efficiency"] = 0.9
    n.generators.loc["grid", "marginal_cost"] = 1.0
    held = dispatch(n, tmp_path, room=parts(n))
    assert outputs(held.solved) == pytest.approx([3.0, 3.0])


def _feeder(sn=20.0, vk=10.0):
    return {"hv_bus": "PCC", "sn_mva": {"value": sn}, "vk_percent": {"value": vk}, "vkr_percent": {"value": 0.0}}  # fmt: skip


def _cable(start, x, ka):
    return {"from_bus": start, "to_bus": "MV", "x_ohm_per_km": {"value": x}, "length_km": {"value": 1.0},
            "max_i_ka": {"value": ka}}  # fmt: skip


def test_elements_in_series_carry_the_smallest_and_add_their_impedance():
    n = site()
    n.add("Link", "grid_2", bus0="grid", bus1="mv", p_nom=40.0)
    spec = campus()["campus"]
    spec["buses"] |= {"A": {"vn_kv": 20.0}, "B": {"vn_kv": 20.0}}
    spec["transformers"] = {
        "T1": {**_feeder(), "lv_bus": "A", "pypsa_name": "grid_import"},
        "T2": {**_feeder(), "lv_bus": "B", "pypsa_name": "grid_2"},
    }
    spec["cables"] = {"C1": _cable("A", 2.0, 2.0), "C2": _cable("B", 6.0, 2.0)}
    (part,), untold = R.parts_of(n, {"campus": spec})
    assert untold == ()
    assert float(part.rating) == pytest.approx(30.0)
    spec["cables"]["C1"] = _cable("A", 2.0, 0.5)  # now the cable is the smallest
    (part,), _ = R.parts_of(n, {"campus": spec})
    assert float(part.rating) == pytest.approx(math.sqrt(3) * 20.0 * 0.5 * 1.5)


def test_an_import_whose_mw_alone_are_over_by_the_losses_lowers_the_limit_by_them():
    (part,) = parts(site())
    got = R.lowered(part, 0, 103.0, 36.5)
    assert got.limit.tolist() == pytest.approx([35.0 - 0.03 * 35.0] * 3)


def test_engines_with_different_hours_are_not_equal():
    n = solved(site(), 9.0, 0.0, 29.0)
    n.generators_t.p_max_pu = pd.DataFrame({"e1": [1.0] * 3, "e2": [1.0, 1.0, 0.95]}, index=HOURS)  # fmt: skip
    sharing.share(n, {}, parts(n))
    assert outputs(n) == [9.0, 0.0]


def test_the_minimum_load_of_each_hour_holds_in_that_hour():
    n = solved(site(), 9.0, 0.0, 29.0)
    low = [0.1, 0.6, 0.1]
    n.generators_t.p_min_pu = pd.DataFrame({"e1": low, "e2": low}, index=HOURS)
    room = parts(n)
    sharing.share(n, {}, room)
    assert n.generators_t.p["e1"].tolist() == pytest.approx([4.5, 9.0, 4.5])
