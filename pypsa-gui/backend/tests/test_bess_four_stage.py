"""DC study chain 19: four-stage BESS sizing (`services.adequacy.bess_four_stage`) and its sizing-loop hook.

Generic engineering values only (SAGC-1)."""

from __future__ import annotations

import json
import math

import pytest

from services.adequacy import bess_four_stage as bfs
from services.adequacy import rbd
from services.adequacy.bess_four_stage import (
    BessFourStageError,
    Drivers,
    StringReliability,
    Unit,
)
from services.study_chain.availability import METRIC_KEY, AGREED_METRIC, metric_ref

REL = StringReliability(q=0.02, mttr_hours=24.0, source="assumed")
# Four strings of 5 MW, N = 3 the shortfall needs, N+1 tier; 2 MWh usable each.
BACKUP = {
    "strings": 4,
    "strings_n": 3,
    "string_mw": 5.0,
    "p_mw": 20.0,
    "e_usable_mwh_per_string": 2.0,
    "redundancy": "N+1",
}
LOAD = Unit(
    "ls",
    "load_side",
    p_mw=18.0,
    e_nom_mwh=10.0,
    e_min_pu=0.1,
    e_max_pu=0.9,
    s_x_mva=2.0,
    min_hours=0.25,
)
GEN = Unit(
    "gs",
    "generation_side",
    p_mw=30.0,
    e_nom_mwh=120.0,
    e_min_pu=0.1,
    e_max_pu=0.9,
    min_hours=2.0,
)


def _g(table, group="load_side"):
    return table["groups"][group]


def _stage(table, n, group="load_side"):
    return _g(table, group)["stages"][n - 1]


def _q(table, key, group="load_side"):
    return _g(table, group)["quantities"][key]


SCENARIOS = [
    (
        [LOAD, GEN],
        Drivers(smoothing_power_mw=12.0, smoothing_energy_mwh=3.0, backup=BACKUP),
    ),
    (
        [LOAD, GEN],
        Drivers(
            smoothing_power_mw=40.0,
            smoothing_energy_mwh=30.0,
            backup=BACKUP,
            availability_target=0.9999,
            string_reliability=REL,
        ),
    ),
    ([LOAD], Drivers(smoothing_power_mw=5.0, smoothing_energy_mwh=1.0)),
    (
        [GEN, Unit("b", "both", p_mw=4.0, e_nom_mwh=8.0, s_x_mva=1.0, min_hours=2.0)],
        Drivers(
            smoothing_power_mw=1.0,
            smoothing_energy_mwh=0.5,
            backup=BACKUP,
            availability_target=0.99,
            string_reliability=REL,
        ),
    ),
]


@pytest.mark.parametrize("units,drivers", SCENARIOS)
def test_every_stage_is_no_lower_than_each_of_its_own_drivers(units, drivers):
    table = bfs.size(units, drivers)
    for group in bfs.GROUPS:
        for st in _g(table, group)["stages"]:
            if st["status"] != "sized":
                continue
            assert st["drivers"], st
            for d in st["drivers"]:
                assert st["value"] >= d["value"] - 1e-9, (group, st["name"], d)
            assert st["binding"] == max(st["drivers"], key=lambda d: d["value"])["name"]
            # The quantity's final value is never below its own stage.
            assert _q(table, st["quantity"], group)["value"] >= st["value"] - 1e-9


def test_each_stage_names_its_binding_driver_and_each_quantity_its_binding_stage():
    t = bfs.size(
        [LOAD],
        Drivers(smoothing_power_mw=12.0, smoothing_energy_mwh=3.0, backup=BACKUP),
    )
    assert [s["binding"] for s in _g(t)["stages"]] == [
        "backup_power",
        "backup_energy",
        "reactive_need",
        None,
    ]
    assert _stage(t, 1)["value"] == 20.0
    assert _stage(t, 2)["value"] == 8.0  # 4 strings x 2 MWh beats 3 and 20 x 0.2
    q = math.sqrt(20.0**2 - 18.0**2)  # PCS share at p 18, S_x 2
    assert _stage(t, 3)["value"] == pytest.approx(math.hypot(20.0, q))
    assert [
        _q(t, k)["binding_stage"] for k in ("power_mw", "energy_mwh", "inverter_mva")
    ] == [1, 2, 3]
    assert _q(t, "strings")["status"] == "not_sized"
    assert _q(t, "strings")["reason"] == "no availability target (issue 17)"


def test_stage_four_binding_raises_power_energy_and_inverter_together():
    """GK A F4: the availability target adds a string; P, E and MVA all rise and name stage 4."""
    t = bfs.size(
        [LOAD],
        Drivers(
            smoothing_power_mw=12.0,
            smoothing_energy_mwh=3.0,
            backup=BACKUP,
            availability_target=0.9999,
            string_reliability=REL,
        ),
    )
    s4 = _stage(t, 4)
    assert s4["binding"] == "availability_target"
    assert s4["value"] == 5
    assert _rbd(5, 3) >= 0.9999 > _rbd(4, 3)
    q = math.sqrt(20.0**2 - 18.0**2)
    assert _q(t, "power_mw")["value"] == 25.0
    assert _q(t, "energy_mwh")["value"] == 10.0  # 5 x 2, above 25 x 0.25 x 0.8 = 5
    assert _q(t, "inverter_mva")["value"] == pytest.approx(math.hypot(25.0, q))
    assert [
        _q(t, k)["binding_stage"]
        for k in ("power_mw", "energy_mwh", "inverter_mva", "strings")
    ] == [4] * 4
    # The stage rows keep their own values; only the quantities rise.
    assert _stage(t, 1)["value"] == 20.0 and _stage(t, 2)["value"] == 8.0


def test_the_duration_floor_takes_each_units_own_power_never_the_strings():
    """GK A B3: a store's min_hours applies to its own solved power, not to the power the backup strings set."""
    unit = Unit("ls", "load_side", p_mw=2.0, e_nom_mwh=4.0, min_hours=1.0)
    t = bfs.size(
        [unit],
        Drivers(backup=BACKUP, availability_target=0.9999, string_reliability=REL),
    )
    dur = next(d for d in _stage(t, 2)["drivers"] if d["name"] == "duration")
    assert dur["value"] == 2.0  # 2 MW x 1 h, not 20 MW of strings x 1 h
    assert _q(t, "power_mw")["value"] == 25.0
    assert (
        _q(t, "energy_mwh")["value"] == 10.0
    )  # 5 strings x 2 MWh: the strings' own energy
    assert _q(t, "energy_mwh")["binding_stage"] == 4
    two = [
        unit,
        Unit("hc", "load_side", p_mw=10.0, e_nom_mwh=4.0, e_max_pu=0.5, min_hours=0.25),
    ]
    st = _stage(bfs.size(two, Drivers()), 2)
    assert st["drivers"] == [
        {
            "name": "duration",
            "label": "Technology minimum duration of the group's units",
            "value": 3.25,  # 2 x 1 x 1 + 10 x 0.25 x 0.5
            "unit": "MWh",
            "basis": "usable: each unit's solved power x min_hours x (e_max_pu - e_min_pu)",
            "source": "split_storage",
        }
    ]


def _rbd(n, k):
    comps = tuple(
        rbd.Component(f"s{i}", q=REL.q, mttr_hours=REL.mttr_hours) for i in range(n)
    )
    return rbd.availability(rbd.KofN("x", comps, k=k))


def test_a_met_target_adds_no_string_and_the_tier_binds():
    t = bfs.size(
        [LOAD], Drivers(backup=BACKUP, availability_target=0.99, string_reliability=REL)
    )
    assert _stage(t, 4)["binding"] == "redundancy" and _stage(t, 4)["value"] == 4
    assert _q(t, "power_mw")["binding_stage"] == 1


def test_load_side_and_generation_side_are_sized_separately():
    t = bfs.size(
        [LOAD, GEN],
        Drivers(smoothing_power_mw=12.0, smoothing_energy_mwh=3.0, backup=BACKUP),
    )
    names = {
        g: {d["name"] for s in _g(t, g)["stages"] for d in s["drivers"]}
        for g in bfs.GROUPS
    }
    assert {
        "smoothing_power",
        "backup_power",
        "smoothing_energy",
        "backup_energy",
    } <= names["load_side"]
    assert not names["generation_side"] & {
        "smoothing_power",
        "backup_power",
        "smoothing_energy",
        "backup_energy",
    }
    assert (
        "solved_power" not in names["load_side"]
        and "solved_power" in names["generation_side"]
    )
    assert _g(t)["units"] == ["ls"] and _g(t, "generation_side")["units"] == ["gs"]
    assert _q(t, "power_mw", "generation_side")["value"] == 30.0
    assert (
        _q(t, "strings", "generation_side")["reason"]
        == "no backup strings in this group"
    )


def test_a_both_unit_is_in_each_group_and_there_is_no_cross_group_total():
    both = Unit("b", "both", p_mw=4.0, e_nom_mwh=8.0)
    t = bfs.size([both], Drivers())
    assert _g(t)["units"] == ["b"] and _g(t, "generation_side")["units"] == ["b"]
    assert set(t) == {"schema", "site_metric", "notes", "groups"}
    assert set(t["groups"]) == set(bfs.GROUPS)
    assert not any("total" in k for g in t["groups"].values() for k in g["quantities"])


def test_an_unset_role_is_generation_side_as_bess_roles_says():
    assert bfs.groups_of("") == ("generation_side",)
    assert bfs.groups_of("load_side") == ("load_side",)
    assert bfs.groups_of("both") == ("load_side", "generation_side")


def test_an_unknown_role_is_refused_never_dropped():
    with pytest.raises(ValueError, match="not a battery role"):
        bfs.size([Unit("x", "middle", p_mw=1.0, e_nom_mwh=1.0)], Drivers())
    n = _net(role="middle")
    with pytest.raises(BessFourStageError, match="not a battery role"):
        bfs.units_from_network(n, {"charger:s": 1.0, "store:s": 2.0})


def test_a_nameplate_energy_is_converted_to_usable_before_the_max():
    """GK A F5: 120 MWh nameplate in a 0.1..0.9 window is 96 MWh usable; the 120 never enters the max."""
    t = bfs.size([GEN], Drivers())
    st = _stage(t, 2, "generation_side")
    solved = next(d for d in st["drivers"] if d["name"] == "solved_energy")
    assert solved["value"] == pytest.approx(96.0)
    assert solved["basis"].startswith("usable")
    assert all(d["basis"].startswith("usable") for d in st["drivers"])
    assert st["value"] == pytest.approx(96.0)  # beats 30 MW x 2 h x 0.8 = 48
    assert _q(t, "energy_mwh", "generation_side")["held"] == pytest.approx(96.0)


def test_the_duration_floor_binds_on_the_usable_basis():
    unit = Unit(
        "g",
        "generation_side",
        p_mw=30.0,
        e_nom_mwh=50.0,
        e_min_pu=0.1,
        e_max_pu=0.9,
        min_hours=2.0,
    )
    st = _stage(bfs.size([unit], Drivers()), 2, "generation_side")
    assert st["binding"] == "duration" and st["value"] == pytest.approx(48.0)


def test_a_requirement_above_the_solved_plant_shows_both_and_the_shortfall():
    """GK A F1."""
    t = bfs.size([LOAD], Drivers(smoothing_power_mw=12.0, backup=BACKUP))
    p = _q(t, "power_mw")
    assert (p["value"], p["held"], p["shortfall"], p["short"]) == (
        20.0,
        18.0,
        2.0,
        True,
    )
    g = _q(bfs.size([GEN], Drivers()), "power_mw", "generation_side")
    assert (g["shortfall"], g["short"]) == (0.0, False)


def test_a_group_with_no_unit_holds_nothing_and_says_so():
    t = bfs.size([GEN], Drivers(smoothing_power_mw=12.0))
    p = _q(t, "power_mw")
    assert (
        p["value"] == 12.0
        and p["held"] is None
        and p["shortfall"] is None
        and p["short"] is None
    )


def test_a_quantity_with_no_driver_is_not_sized_never_zero():
    t = bfs.size([], Drivers())
    for g in bfs.GROUPS:
        for key, q in _g(t, g)["quantities"].items():
            assert (
                q["status"] == "not_sized"
                and q["value"] is None
                and q["binding_stage"] is None
            ), (g, key)
            assert q["reason"]
    assert _q(t, "inverter_mva")["reason"] == "power is not sized"


def test_genset_backup_is_no_string_driver():
    genset = {**BACKUP, "strings": 0, "strings_n": 0, "p_mw": 0.0}
    t = bfs.size(
        [LOAD], Drivers(backup=genset, availability_target=0.99, string_reliability=REL)
    )
    assert (
        _q(t, "strings")["reason"]
        == "no battery backup strings (genset backup or none given)"
    )
    assert not any(
        d["name"].startswith("backup") for s in _g(t)["stages"] for d in s["drivers"]
    )


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1.0])
@pytest.mark.parametrize(
    "where", ["unit", "smoothing", "backup", "target", "reliability"]
)
def test_non_finite_and_negative_inputs_are_refused(where, bad):
    units, d = (
        [LOAD],
        Drivers(backup=BACKUP, availability_target=0.99, string_reliability=REL),
    )
    if where == "unit":
        units = [Unit("ls", "load_side", p_mw=bad, e_nom_mwh=1.0)]
    elif where == "smoothing":
        d = Drivers(smoothing_power_mw=bad)
    elif where == "backup":
        d = Drivers(backup={**BACKUP, "p_mw": bad})
    elif where == "target":
        d = Drivers(availability_target=bad)
    else:
        d = Drivers(
            string_reliability=StringReliability(
                q=bad, mttr_hours=1.0, source="assumed"
            )
        )
    with pytest.raises(BessFourStageError):
        bfs.size(units, d)


@pytest.mark.parametrize(
    "unit",
    [
        Unit("w", "", p_mw=1.0, e_nom_mwh=1.0, e_min_pu=0.6, e_max_pu=0.5),
        Unit("w", "", p_mw=1.0, e_nom_mwh=1.0, e_max_pu=1.5),
    ],
)
def test_a_usable_window_outside_zero_to_one_is_refused(unit):
    with pytest.raises(BessFourStageError, match="usable window"):
        bfs.size([unit], Drivers())


def test_a_target_above_one_and_a_certain_string_outage_are_refused():
    with pytest.raises(BessFourStageError, match="at most 1"):
        bfs.size([], Drivers(availability_target=99.9))
    with pytest.raises(BessFourStageError, match="below 1"):
        bfs.size(
            [],
            Drivers(
                string_reliability=StringReliability(
                    q=1.0, mttr_hours=1.0, source="assumed"
                )
            ),
        )


def test_the_string_reliability_needs_a_labelled_source():
    """GK A F3: never a bare literal."""
    with pytest.raises(BessFourStageError, match="source"):
        bfs.size(
            [],
            Drivers(
                string_reliability=StringReliability(q=0.01, mttr_hours=1.0, source="")
            ),
        )
    t = bfs.size(
        [LOAD], Drivers(backup=BACKUP, availability_target=0.99, string_reliability=REL)
    )
    assert _g(t)["availability"]["reliability_source"] == "assumed"
    assert "assumed" in _stage(t, 4)["drivers"][1]["source"]


def test_without_a_per_string_input_stage_four_is_not_sized():
    t = bfs.size([LOAD], Drivers(backup=BACKUP, availability_target=0.99))
    assert _q(t, "strings")["status"] == "not_sized"
    assert _q(t, "strings")["reason"] == "no per-string reliability input"
    assert _g(t)["availability"] is None


def test_an_unreachable_target_is_not_sized_with_its_reason():
    t = bfs.size(
        [LOAD],
        Drivers(
            backup=BACKUP,
            availability_target=1.0,
            string_reliability=StringReliability(
                q=0.5, mttr_hours=1.0, source="placeholder"
            ),
        ),
    )
    assert _q(t, "strings")["status"] == "not_sized"
    assert "not met within 53 strings" in _q(t, "strings")["reason"]


def test_the_string_availability_is_a_subsystem_value_never_the_site_metric():
    """GK A F2."""
    t = bfs.size(
        [LOAD], Drivers(backup=BACKUP, availability_target=0.99, string_reliability=REL)
    )
    a = _g(t)["availability"]
    assert a["key"] == bfs.STRING_KEY != METRIC_KEY
    assert (
        a["label"] == "BESS string availability (subsystem)"
        and a["label"] != AGREED_METRIC.label
    )
    assert "necessary floor, not an allocation" in a["note"]
    assert a["availability"] == pytest.approx(_rbd(4, 3))
    assert a["value_pct"] == pytest.approx(100 * _rbd(4, 3))
    assert a["downtime_minutes_per_year"] == pytest.approx((1 - _rbd(4, 3)) * 8760 * 60)
    assert (a["strings"], a["k"], a["meets_target"]) == (4, 3, True)
    assert t["site_metric"] == metric_ref()
    assert METRIC_KEY not in json.dumps(t["groups"])


# ── the solved network and the sizing-loop hook ──────────────────────────────


def _net(role=None):
    import pypsa

    n = pypsa.Network()
    n.add("Bus", "b")
    n.add("Store", "s", bus="b", e_min_pu=0.1, e_max_pu=0.9)
    n.add("Store", "plain", bus="b")
    if role is not None:
        n.stores["eh_bess_role"] = ""
        n.stores.loc["s", "eh_bess_role"] = role
    n.stores["min_hours"] = float("nan")
    n.stores.loc["s", "min_hours"] = 0.25
    return n


def test_units_come_from_the_split_stores_and_the_row_sizes():
    units = bfs.units_from_network(
        _net(role="load_side"), {"charger:s": 6.0, "store:s": 4.0, "s_x:s": 1.0}
    )
    assert units == [Unit("s", "load_side", 6.0, 4.0, 0.1, 0.9, 1.0, 0.25)]


def test_the_hook_reads_the_verdict_row_and_refuses_by_name():
    from services.adequacy import sizing_loop_runner as slr

    inp = _inputs()
    n = _net(role="load_side")
    assert slr.bess_requirement(n, {"final": None}, inp) is None
    out = {"final": {"sizes": {"charger:s": 6.0, "store:s": 4.0}}}
    t = slr.bess_requirement(n, out, inp)
    assert t["schema"] == bfs.SCHEMA and _g(t)["units"] == ["s"]
    # The smoothing drivers are the envelope's closed-form floors (40 MW: swing 30 + amplitude 10).
    assert (
        next(d for d in _stage(t, 1)["drivers"] if d["name"] == "smoothing_power")[
            "value"
        ]
        == 40.0
    )
    bad = slr.bess_requirement(
        n, {"final": {"sizes": {"charger:s": float("nan"), "store:s": 4.0}}}, inp
    )
    assert set(bad) == {"refused"} and "not finite" in bad["refused"]


def test_the_hook_takes_a_reliability_from_a_request_body():
    inp = _inputs(
        string_reliability={"q": 0.01, "mttr_hours": 8.0, "source": "datasheet"}
    )
    assert inp.string_reliability == StringReliability(0.01, 8.0, "datasheet")
    from services.adequacy.sizing_loop_runner import SizingLoopRefusal

    with pytest.raises(SizingLoopRefusal, match="string_reliability"):
        _inputs(string_reliability={"q": 0.01})


def _inputs(**kw):
    from tests.test_sizing_loop_runner import _inputs as base

    return base(**kw)


_TIMERS = ("solve_s", "forward_s", "seconds")


def _strip(out):
    """The loop result without the table and the wall-clock timers (which differ between any two runs)."""

    def drop(v):
        if isinstance(v, dict):
            return {k: drop(x) for k, x in v.items() if k not in _TIMERS}
        return [drop(x) for x in v] if isinstance(v, list) else v

    return json.dumps(
        drop({k: v for k, v in out.items() if k != "bess_requirement"}),
        sort_keys=True,
        default=repr,
    )


def test_the_hook_changes_nothing_else_in_the_loop_result(monkeypatch):
    """GK A F7: the loop's outputs and the network fingerprints are identical with and without the hook."""
    from tests.test_sizing_loop_runner import _config, _fingerprints, _tiny

    from services.adequacy import sizing_loop_runner as slr

    n, cfg = _tiny(), _config()
    before = _fingerprints(n, cfg)
    inp = _inputs(
        backup_sizing=BACKUP, availability_target=0.999, string_reliability=REL
    )
    on = slr.run_sizing(n, cfg, inp)
    assert _fingerprints(n, cfg) == before
    monkeypatch.setattr(slr, "bess_requirement", lambda *a: None)
    off = slr.run_sizing(n, cfg, inp)
    assert (
        on["bess_requirement"]["schema"] == bfs.SCHEMA
        and off["bess_requirement"] is None
    )
    assert _strip(on) == _strip(off)
    # The split stores of the campus are in the table: no role set, flagged smoothing_tier, so load side
    # (DC chain 73, `bess_roles.store_role`), and the notes name them.
    assert _g(on["bess_requirement"], "load_side")["units"]
    assert not _g(on["bess_requirement"], "generation_side")["units"]
    assert any("smoothing_tier" in x for x in on["bess_requirement"]["notes"])


def test_a_refusal_inside_the_hook_leaves_the_loop_result_whole(monkeypatch):
    from tests.test_sizing_loop_runner import _config, _tiny

    from services.adequacy import sizing_loop_runner as slr

    inp = _inputs(backup_sizing={**BACKUP, "p_mw": -1.0})
    out = slr.run_sizing(_tiny(), _config(), inp)
    assert (
        set(out["bess_requirement"]) == {"refused"}
        and "negative" in out["bess_requirement"]["refused"]
    )
    assert out["status"] in ("converged", "not_converged")


def test_the_table_is_plain_json():
    t = bfs.size([LOAD, GEN], SCENARIOS[1][1])
    assert json.loads(json.dumps(t)) == t
    assert isinstance(_q(t, "strings")["value"], int)


# ── edges the mutant run found ───────────────────────────────────────────────


def test_units_may_come_as_any_iterable():
    t = bfs.size((u for u in [LOAD, GEN]), Drivers())
    assert _g(t)["units"] == ["ls"] and _g(t, "generation_side")["units"] == ["gs"]


def test_no_solved_driver_enters_the_load_side_group():
    t = bfs.size([LOAD], Drivers())
    # Only the units' own technology duration; the LP's solved sizes are generation-side drivers.
    assert [d["name"] for s in _g(t)["stages"] for d in s["drivers"]] == ["duration"]
    assert _q(t, "power_mw")["status"] == "not_sized"


@pytest.mark.parametrize(
    "backup,match",
    [
        (
            {"strings": 4, "string_mw": 5.0},
            "missing strings_n, p_mw, e_usable_mwh_per_string",
        ),
        ({**BACKUP, "strings": 2.5}, "not a whole number"),
        ({**BACKUP, "string_mw": "five"}, "not a number"),
        ({**BACKUP, "strings": 7}, "not a redundancy tier"),
        ({**BACKUP, "strings": 2}, "not a redundancy tier"),
        ({**BACKUP, "strings": 1001, "strings_n": 600}, "at most 1000"),
        ({**BACKUP, "strings_n": 0}, "not a redundancy tier"),
    ],
)
def test_a_malformed_backup_is_refused_by_name(backup, match):
    with pytest.raises(BessFourStageError, match=match):
        bfs.size([LOAD], Drivers(backup=backup))


@pytest.mark.parametrize(
    "strings,strings_n",
    [(1, 1), (3, 3), (6, 3), (1000, 1000)],
    ids=["one-string", "N", "2N", "at-the-cap"],
)
def test_every_redundancy_tier_up_to_the_cap_is_accepted(strings, strings_n):
    backup = {**BACKUP, "strings": strings, "strings_n": strings_n}
    backup["p_mw"] = strings * backup["string_mw"]
    t = bfs.size([LOAD], Drivers(backup=backup))
    s4 = t["groups"]["load_side"]["stages"][3]
    assert [(d["name"], d["value"]) for d in s4["drivers"]] == [("redundancy", strings)]


def test_a_malformed_backup_in_the_hook_is_a_named_refusal():
    from services.adequacy import sizing_loop_runner as slr

    out = {"final": {"sizes": {"charger:s": 6.0, "store:s": 4.0}}}
    got = slr.bess_requirement(
        _net(role="load_side"), out, _inputs(backup_sizing={"strings": 4})
    )
    assert set(got) == {"refused"} and "missing strings_n" in got["refused"]


def test_an_overflowing_result_is_refused_not_shown():
    huge = Unit("g", "generation_side", p_mw=1e308, e_nom_mwh=1.0, s_x_mva=1e308)
    with pytest.raises(BessFourStageError, match="overflows|not finite"):
        bfs.size([huge, huge], Drivers())
    with pytest.raises(BessFourStageError, match="not finite"):
        bfs.size(
            [Unit("g", "load_side", p_mw=1.0, e_nom_mwh=1.0)],
            Drivers(
                backup={**BACKUP, "string_mw": 1e308},
                availability_target=0.9999,
                string_reliability=REL,
            ),
        )


def test_an_empty_usable_window_is_accepted():
    unit = Unit(
        "z", "generation_side", p_mw=1.0, e_nom_mwh=4.0, e_min_pu=0.5, e_max_pu=0.5
    )
    assert (
        _q(bfs.size([unit], Drivers()), "energy_mwh", "generation_side")["value"] == 0.0
    )


def test_a_target_exactly_met_needs_no_further_string():
    exact = _rbd(5, 3)
    t = bfs.size(
        [LOAD],
        Drivers(backup=BACKUP, availability_target=exact, string_reliability=REL),
    )
    assert _stage(t, 4)["value"] == 5 and _g(t)["availability"]["meets_target"] is True


def test_the_generation_group_holds_no_backup_string():
    t = bfs.size([LOAD, GEN], Drivers(backup=BACKUP))
    assert _q(t, "strings", "generation_side")["held"] is None
    assert _q(t, "strings")["held"] == 4


def test_a_zero_min_hours_is_no_duration_driver():
    unit = Unit("g", "generation_side", p_mw=1.0, e_nom_mwh=4.0, min_hours=0.0)
    names = [
        d["name"]
        for d in _stage(bfs.size([unit], Drivers()), 2, "generation_side")["drivers"]
    ]
    assert names == ["solved_energy"]


def test_the_redundancy_driver_names_its_tier():
    def label(red):
        t = bfs.size(
            [LOAD],
            Drivers(
                backup={**BACKUP, "redundancy": red},
                availability_target=0.9,
                string_reliability=REL,
            ),
        )
        return _stage(t, 4)["drivers"][0]["label"]

    assert label("N+1") == "Redundancy tier (N+1)"
    assert label("") == "Redundancy tier (as given)"


def test_a_store_without_min_hours_has_no_duration():
    units = bfs.units_from_network(
        _net(role="load_side"), {"charger:s": 6.0, "charger:plain": 1.0}
    )
    assert [(u.name, u.min_hours, u.e_nom_mwh) for u in units] == [
        ("s", 0.25, 0.0),
        ("plain", None, 0.0),
    ]
    n = _net()
    n.stores = n.stores.drop(columns="min_hours")
    assert bfs.units_from_network(n, {"charger:s": 1.0})[0].min_hours is None


# ── GK A NOT OK fixes (B1-B4) ────────────────────────────────────────────────


def test_a_zero_repair_time_is_refused():
    with pytest.raises(BessFourStageError, match="mttr_hours: must be above 0"):
        bfs.size(
            [],
            Drivers(
                string_reliability=StringReliability(
                    q=0.01, mttr_hours=0.0, source="assumed"
                )
            ),
        )


@pytest.mark.parametrize(
    "kw,match",
    [
        (
            {
                "string_reliability": StringReliability(
                    q=0.01, mttr_hours=0.0, source="assumed"
                )
            },
            "mttr_hours",
        ),
        ({"backup_sizing": [4, 3]}, "a mapping"),
        ({"backup_sizing": "N+1"}, "a mapping"),
    ],
)
def test_the_hook_refuses_bad_stage_four_inputs_by_name(kw, match):
    """GK A B1: never an exception out of run_sizing after the rounds solved."""
    from services.adequacy import sizing_loop_runner as slr

    out = {"final": {"sizes": {"charger:s": 6.0, "store:s": 4.0}}}
    got = slr.bess_requirement(
        _net(role="load_side"), out, _inputs(availability_target=0.99, **kw)
    )
    assert set(got) == {"refused"} and match in got["refused"]


def test_an_rbd_refusal_is_the_modules_refusal(monkeypatch):
    def boom(_):
        raise ValueError("component x: MTTR 0 h must be positive")

    monkeypatch.setattr(bfs.rbd, "availability", boom)
    with pytest.raises(BessFourStageError, match="backup strings: component x"):
        bfs.size(
            [LOAD],
            Drivers(backup=BACKUP, availability_target=0.99, string_reliability=REL),
        )


def test_role_less_stores_and_an_empty_group_are_named_in_the_result():
    """GK A B2: whole-dict pins of the group-level and the result-level notes."""
    t = bfs.size([Unit("plain", "", p_mw=3.0, e_nom_mwh=6.0)], Drivers())
    assert t["notes"] == [
        "1 solved split store(s) carry no battery role and count as generation side (an unset role takes "
        "reserve and shifting); load-side ride-through and smoothing are not modelled on them (issue 73)"
    ]
    not_sized = {"status": "not_sized", "value": None, "binding": None}
    assert _g(t) == {
        "units": [],
        "stages": [
            {
                "stage": 1,
                "name": "power",
                "quantity": "power_mw",
                "drivers": [],
                **not_sized,
                "reason": "no power driver for this group",
            },
            {
                "stage": 2,
                "name": "energy",
                "quantity": "energy_mwh",
                "drivers": [],
                **not_sized,
                "reason": "no energy driver for this group",
            },
            {
                "stage": 3,
                "name": "inverter",
                "quantity": "inverter_mva",
                "drivers": [],
                **not_sized,
                "reason": "power is not sized",
            },
            {
                "stage": 4,
                "name": "availability",
                "quantity": "strings",
                "drivers": [],
                **not_sized,
                "reason": "no battery backup strings (genset backup or none given)",
            },
        ],
        "quantities": {
            key: {
                "label": label,
                "unit": unit,
                "status": "not_sized",
                "value": None,
                "binding_stage": None,
                "reason": reason,
                "held": None,
                "shortfall": None,
                "short": None,
            }
            for key, label, unit, reason in [
                ("power_mw", "Power", "MW", "no power driver for this group"),
                (
                    "energy_mwh",
                    "Usable energy",
                    "MWh",
                    "no energy driver for this group",
                ),
                ("inverter_mva", "Inverter rating", "MVA", "power is not sized"),
                (
                    "strings",
                    "Backup strings",
                    "strings",
                    "no battery backup strings (genset backup or none given)",
                ),
            ]
        },
        "availability": None,
        "note": "no load-side battery in the network, so nothing is held against this requirement",
    }
    gen = _g(t, "generation_side")
    assert gen["note"] is None and gen["units"] == ["plain"]
    assert bfs.size([LOAD], Drivers())["notes"] == []
    assert _g(bfs.size([LOAD], Drivers()), "generation_side")["note"] == (
        "no generation-side battery in the network, so nothing is held against this requirement"
    )


def test_the_hook_names_role_less_split_stores():
    from services.adequacy import sizing_loop_runner as slr

    out = {"final": {"sizes": {"charger:s": 6.0, "store:s": 4.0}}}
    got = slr.bess_requirement(_net(), out, _inputs())
    assert len(got["notes"]) == 1 and got["notes"][0].startswith(
        "1 solved split store(s) carry no battery role"
    )


@pytest.mark.parametrize(
    "source,indicative",
    [("placeholder", True), ("assumed", False), ("measured", False)],
)
def test_a_placeholder_reliability_marks_the_verdict_indicative(source, indicative):
    """GK A B4."""
    rel = StringReliability(q=0.02, mttr_hours=24.0, source=source)
    a = _g(
        bfs.size(
            [LOAD],
            Drivers(backup=BACKUP, availability_target=0.99, string_reliability=rel),
        )
    )["availability"]
    assert a["meets_target"] is True
    assert a["indicative"] is indicative
    assert a["verdict_note"] == (
        "indicative only: the per-string reliability is a placeholder"
        if indicative
        else None
    )
