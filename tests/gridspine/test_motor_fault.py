"""
The campus's stated motors in the fault levels (E2-06), by hand.

A 6 MW motor takes 6 / 0.85 = 7.0588 MVA; at 6 times rated current and with
c = 1.1 it gives 1.1 * 6 * 7.0588 / (sqrt(3) * 20 kV) = 1.3449 kA on a 20 kV
bus.
"""

import math

import pandas as pd
import pytest
import yaml

from gridspine.drivers import campus_study as D
from gridspine.handoff.emt_pack import stage_reference
from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
from gridspine.static import motor_fault as MF
from gridspine.static.campus_compliance import NO_CURRENT
from gridspine.static.campus_milp import _duty
from gridspine.static.campus_sc import campus_fault_levels, judge_range
from gridspine.static.island_sc import island_fault_levels, machine_net, relay_check
from tests.gridspine.test_campus import campus_spec, t
from tests.gridspine.test_campus_ratings import _run
from tests.gridspine.test_frequency_events import ups_campus_spec
from tests.gridspine.test_island_relays import feeder, relay

SQ3 = math.sqrt(3.0)
OWN_KA = 1.1 * 6.0 * 6.0 / 0.85 / (SQ3 * 20.0)


def _bus(motor=None, *, kv=20.0, sk=2000.0, rated=None, extra=None):
    """The grid's own bus with one load on it."""
    load = {"kind": "load", "bus": "A", "p_mw": t(10.0), "pf": t(0.95), **(motor or {})}
    pcc = {
        "bus": "A",
        "vn_kv": kv,
        "vm_pu": t(1.0),
        "sk_max_mva": t(sk),
        "sk_min_mva": t(sk),
        "rx_max": t(0.1),
        "rx_min": t(0.1),
    }
    if rated:
        pcc["ik_rated_ka"] = t(rated, "datasheet")
    # a cable keeps the network from being a single bus
    cable = {
        "from_bus": "A",
        "to_bus": "C",
        "length_km": t(1.0),
        "r_ohm_per_km": t(0.1),
        "x_ohm_per_km": t(0.1),
        "c_nf_per_km": t(1.0),
        "max_i_ka": t(1.0),
    }
    return build_campus(
        {
            "campus": {
                "name": "M",
                "f_hz": 50,
                "pcc": pcc,
                "buses": {"C": {"vn_kv": kv}},
                "cables": {"F": cable},
                "units": {"MILL": load, **(extra or {})},
            }
        }
    )


def _motor(method="dol", kw=6000.0, **more):
    return {"motor_kw": t(kw), "start_method": method, **more}


def _row(campus, bus="A"):
    return (
        campus_fault_levels(campus, set(campus.units.index)).set_index("bus").loc[bus]
    )


def _added(motor, col="ikss_max_ka", **kw):
    return _row(_bus(motor, **kw))[col] - _row(_bus(**kw))[col]


@pytest.mark.parametrize(
    "motor, times",
    [
        (_motor(), 1.0),
        (_motor(i_start_pu=t(5.0, "datasheet")), 5 / 6),
        (_motor("soft"), 1.0),
        (
            _motor("soft", i_start_pu=t(3.0, "datasheet")),
            1.0,
        ),  # the starter's limit, not the motor's
        (_motor("vfd"), 0.0),  # not stated: at the high end only
        (_motor("vfd", drive_feeds_back=True), 0.5),
        (_motor("vfd", i_start_pu=t(1.0), drive_feeds_back=True), 0.5),
        (_motor("vfd", drive_feeds_back=False), 0.0),
    ],
)
def test_the_current_a_motor_adds_on_its_own_bus(motor, times):
    # grid and motor have the same R/X, so their currents add up
    assert OWN_KA == pytest.approx(1.3449, abs=1e-4)
    assert _added(motor) == pytest.approx(times * OWN_KA, abs=2e-4)


def test_a_motor_raises_the_peak_and_leaves_the_minimum_alone():
    assert _added(_motor(), "ip_max_ka") > 1.8 * OWN_KA
    assert _added(_motor(), "ikss_min_ka") == 0.0


def test_a_low_voltage_motor_has_the_damped_ratio():
    net = {}
    for kv in (1.0, 1.01):
        c = _bus(_motor(kw=200.0), kv=kv, sk=50.0)
        net[kv] = machine_net(c, set(c.units.index)).motor.iloc[0]
    assert (net[1.0].rx, net[1.01].rx) == (0.42, 0.10)
    assert net[1.0].pn_mech_mw == pytest.approx(0.2) and net[1.0].lrc_pu == 6.0


def test_the_motors_leave_the_campus_net_and_the_minimum_net_alone():
    c = _bus(_motor())
    assert len(machine_net(c, {"MILL"}, case="min").motor) == 0
    assert len(machine_net(c, {"MILL"}).motor) == 1
    assert len(c.net.motor) == 0


# ── the island ──────────────────────────────────────────────────────────────


def _battery():
    return {
        "BESS": {
            "kind": "bess",
            "bus": "C",
            "p_mw": t(10.0),
            "e_mwh": t(20.0),
            "s_mva": t(12.0),
            "k_sc": t(1.2),
            "rx_sc": t(0.1),
        }
    }


def test_an_island_on_converters_alone_has_its_motors_too():
    plain = island_fault_levels(
        _bus(extra=_battery()), online={"BESS", "MILL"}
    ).set_index("bus")
    with_motor = island_fault_levels(
        _bus(_motor(), extra=_battery()), online={"BESS", "MILL"}
    ).set_index("bus")
    battery = 1.2 * 12.0 / (SQ3 * 20.0)
    assert OWN_KA + battery == pytest.approx(1.7606, abs=1e-4)
    assert plain.at["A", "ikss_max_ka"] == pytest.approx(battery, rel=1e-6)
    # at A the motor feeds the fault directly and the battery through the cable, past nothing
    assert with_motor.at["A", "ikss_max_ka"] == pytest.approx(
        battery + OWN_KA, rel=1e-6
    )
    # at C the cable (0.1 + j0.1 ohm) lies between the motor and the fault
    z = 20.0**2 / (6.0 * 6.0 / 0.85) * complex(0.1, 1.0) / math.sqrt(1.01)
    through = 1.1 * 20.0 / SQ3 / abs(z + complex(0.1, 0.1))
    assert with_motor.at["C", "ikss_max_ka"] == pytest.approx(
        battery + through, rel=1e-6
    )
    for col in ("ikss_min_ka", "ikss_min_end_ka", "ikss_min_n1_ka"):
        assert with_motor[col].tolist() == pytest.approx(
            plain[col].tolist(), nan_ok=True
        )


def test_a_genset_beside_the_motor_and_the_battery_gives_the_same_sum():
    """With a very small genset the pandapower solve is the one on converters alone."""
    small = {
        "G": {
            "kind": "genset",
            "bus": "A",
            "p_mw": t(1e-4),
            "s_mva": t(1.25e-4),
            "xd_pp": t(0.15),
            "rx_sc": t(0.07),
        }
    }
    alone, beside = (
        island_fault_levels(
            _bus(_motor(), extra={**_battery(), **more}), online={"BESS", "MILL", *more}
        ).set_index("bus")
        for more in ({}, small)
    )
    for bus in ("A", "C"):
        assert beside.at[bus, "ikss_max_ka"] == pytest.approx(
            alone.at[bus, "ikss_max_ka"], rel=1e-4
        )


# ── what the verdict on the switchgear says ─────────────────────────────────


GRID_KA = 2000.0 / (SQ3 * 20.0)
#: 10 MW of load as motors: 6 x 10 / 0.85 MVA at 1.1 x 20 kV.
WHOLE_KA = 1.1 * 6.0 * 10.0 / 0.85 / (SQ3 * 20.0)


@pytest.mark.parametrize(
    "motor, extra, adequate",
    [
        (None, -0.1, False),  # fails without any motor
        (None, 0.1, None),
        (None, WHOLE_KA - 0.01, None),
        (None, WHOLE_KA + 0.01, True),  # passes with all of it
        (_motor(), OWN_KA - 0.01, False),  # the stated 6 MW alone is too much
        (_motor(), OWN_KA + 0.01, None),  # the other 4 MW may be motors
        (_motor(), WHOLE_KA + 0.01, True),
        (
            _motor("vfd", drive_feeds_back=False),
            0.1,
            None,
        ),  # the drive gives 0, the other 4 MW are open
        (_motor("vfd", drive_feeds_back=False), 0.4 * WHOLE_KA + 0.01, True),
        ({"motors_total_kw": t(0.0)}, 0.1, True),  # typed: no motor
        (
            {"motors_total_kw": t(4000.0)},
            0.4 * WHOLE_KA - 0.01,
            False,
        ),  # 4 MW of motors, at both ends
        ({"motors_total_kw": t(4000.0)}, 0.4 * WHOLE_KA + 0.01, True),
        (
            _motor(motors_total_kw=t(6000.0)),
            OWN_KA + 0.01,
            True,
        ),  # "this is the only motor"
        (_motor("vfd"), 0.1, None),  # nobody says whether the drive feeds back
        (_motor("vfd", motors_total_kw=t(6000.0)), 0.5 * OWN_KA + 0.01, True),
        (
            _motor("vfd", motors_total_kw=t(6000.0), drive_feeds_back=True),
            0.5 * OWN_KA - 0.01,
            False,
        ),
    ],
)
def test_a_rating_between_the_two_ends_is_not_decided(motor, extra, adequate):
    row = _row(_bus(motor, rated=GRID_KA + extra))
    assert row["adequate"] is adequate
    assert row["detail"].startswith("not decided: ") == (adequate is None)


def test_both_ends_by_hand_and_the_peak_decides_too():
    row = _row(_bus())
    assert WHOLE_KA == pytest.approx(2.2415, abs=1e-4)
    assert row["ikss_max_ka"] == pytest.approx(GRID_KA, rel=1e-9)
    assert row["ikss_max_high_ka"] == pytest.approx(GRID_KA + WHOLE_KA, abs=3e-4)
    assert row["ip_max_high_ka"] > row["ip_max_ka"] + 1.8 * WHOLE_KA
    # the current passes at both ends and the peak only at the low one
    assert judge_range((10.0, 24.0), (10.0, 26.0), 10.0, 50)[0] is None
    assert judge_range((10.0, 24.0), (10.0, 25.0), 10.0, 50)[0] is True
    assert judge_range((10.0, 26.0), (10.0, 27.0), 10.0, 50)[0] is False


@pytest.mark.parametrize(
    "low, high, verdict",
    [
        ((math.nan, 24.0), (9.0, 24.0), None),
        ((9.0, math.nan), (9.0, 24.0), None),
        ((9.0, 24.0), (math.nan, 24.0), None),
        ((9.0, 24.0), (9.0, math.nan), None),
        ((math.nan, 24.0), (math.nan, 24.0), None),
        ((math.nan, 26.0), (9.0, 27.0), False),
        ((math.inf, 24.0), (math.inf, 24.0), False),
    ],
)
def test_a_current_without_a_value_never_passes_and_is_not_put_down_to_the_motors(
    low, high, verdict
):
    ok, detail = judge_range(low, high, 10.0, 50)
    assert ok is verdict and "not decided" not in detail
    assert detail.startswith(NO_CURRENT) is (verdict is None)


@pytest.mark.parametrize(
    "source, words",
    [("assumed", "(0 MW in all, assumed)"), ("datasheet", "(0 MW in all)")],
)
def test_the_note_says_which_total_of_the_motors_is_assumed(source, words):
    note = MF.motor_note(_bus({"motors_total_kw": {"value": 0.0, "source": source}}))
    assert words in note


def _ups_site(ups_mw=60.0, **load):
    """50 MW of IT load on MV2, a UPS beside it."""
    spec = ups_campus_spec()
    units = spec["campus"]["units"]
    units["UPS1"].update(p_mw=t(ups_mw), s_mva=t(ups_mw + 1.0))
    units["DC_LOAD"].update(load)
    return spec


def test_a_load_behind_a_ups_adds_nothing_at_either_end():
    spec = _ups_site()
    units = spec["campus"]["units"]
    units["PUMP"] = {
        "kind": "load",
        "bus": units["DC_LOAD"]["bus"],
        "p_mw": t(2.0),
        "pf": t(0.9),
    }
    c = build_campus(spec)
    assert MF.unstated_motors(c) == {"PUMP": 2.0}
    assert MF.motor_note(c).endswith(
        ". DC_LOAD behind a UPS cannot feed back (50 MW, up to the UPS's rating; a UPS with a rectifier is assumed)"
    )


@pytest.mark.parametrize(
    "load", [{}, {**_motor(kw=500.0)}, {"motors_total_kw": t(500.0)}]
)
def test_motors_that_a_ups_carries_whole_add_nothing(load):
    c = build_campus(_ups_site(**load))
    assert MF._entries(c, high=True) == [] and "otors counted" not in MF.motor_note(c)


@pytest.mark.parametrize(
    "load, rest",
    [
        ({}, 42.0),  # what the 8 MW UPS cannot carry
        (_motor(kw=2000.0), 40.0),
        ({"motors_total_kw": t(5000.0)}, None),
        ({"motors_total_kw": t(49000.0)}, None),
    ],
)
def test_a_ups_smaller_than_its_load_leaves_the_rest_open(load, rest):
    c = build_campus(_ups_site(8.0, **load))
    assert MF.unstated_motors(c) == ({"DC_LOAD": pytest.approx(rest)} if rest else {})
    total = sum(m["motor_kw"] for _, m, _ in MF._entries(c, high=True))
    stated = load.get("motors_total_kw", {}).get("value")
    assert total == pytest.approx(min(stated, 42000.0) if stated else 42000.0)


def test_a_small_ups_is_shared_by_its_loads_and_two_carry_no_more_than_the_load():
    spec = _ups_site(8.0)
    units = spec["campus"]["units"]
    units["IT2"] = {
        "kind": "load",
        "bus": "MV2",
        "p_mw": t(30.0),
        "pf": t(0.9),
    }
    units["UPS1"]["island"]["it_load"] = ["DC_LOAD", "IT2"]
    assert MF._behind_ups(build_campus(spec)) == pytest.approx(
        {"DC_LOAD": 5.0, "IT2": 3.0}
    )
    units["UPS2"] = {**units["UPS1"], "p_mw": t(200.0), "s_mva": t(201.0)}
    assert MF._behind_ups(build_campus(spec)) == {"DC_LOAD": 50.0, "IT2": 30.0}


def test_a_load_that_is_not_built_yet_has_no_motors():
    """57.74 kA from the grid passes 58.5 kA; the mill of a later period adds 1.34 kA."""
    c = _bus(_motor())
    c.params = pd.concat(
        [
            c.params,
            pd.DataFrame(
                [
                    {
                        "element": "A",
                        "param": "ik_rated_ka",
                        "value": 58.5,
                        "source": "datasheet",
                    }
                ]
            ),
        ]
    )
    before, after = (
        campus_fault_levels(c, s).set_index("bus").loc["A"] for s in (set(), {"MILL"})
    )
    assert before["ikss_max_ka"] == pytest.approx(
        _row(_bus())["ikss_max_ka"], rel=1e-12
    )
    assert (before["adequate"], before["motor_note"]) == (True, "")
    assert after["adequate"] is False


def test_a_ups_that_is_not_built_yet_carries_nothing():
    c = build_campus(_ups_site())
    assert MF.unstated_motors(c, {"DC_LOAD"}) == {"DC_LOAD": 50.0}
    assert MF.unstated_motors(c, {"DC_LOAD", "UPS1"}) == {}
    assert MF.has_range(c, {"DC_LOAD"}) and not MF.has_range(c, {"DC_LOAD", "UPS1"})


def test_the_island_has_both_ends_too():
    plain = (
        island_fault_levels(_bus(extra=_battery()), online={"BESS", "MILL"})
        .set_index("bus")
        .loc["A"]
    )
    assert plain["ikss_max_high_ka"] == pytest.approx(
        plain["ikss_max_ka"] + WHOLE_KA, rel=1e-6
    )
    none = (
        island_fault_levels(
            _bus({"motors_total_kw": t(0.0)}, extra=_battery()), online={"BESS", "MILL"}
        )
        .set_index("bus")
        .loc["A"]
    )
    assert none["ikss_max_high_ka"] == none["ikss_max_ka"] == plain["ikss_max_ka"]


@pytest.mark.parametrize(
    "motor, words",
    [
        (_motor(i_start_pu=t(5.0)), "MILL (6 MW, direct on line, 5 x rated current)"),
        (
            _motor("vfd"),
            "MILL (6 MW, variable-speed drive, not stated whether it feeds back: 0 at the low end, 3 x rated current at the high end)",
        ),
        (
            _motor("vfd", drive_feeds_back=True),
            "MILL (6 MW, variable-speed drive, 3 x rated current, assumed)",
        ),
        (
            _motor("vfd", drive_feeds_back=False),
            "MILL (6 MW, variable-speed drive, cannot feed back: 0)",
        ),
    ],
)
def test_the_note_says_how_a_motor_counts(motor, words):
    assert words in MF.motor_note(_bus(motor))


def test_a_drive_has_its_own_ratio_and_a_stated_motor_alone_can_open_the_range():
    drive = _motor("vfd", motors_total_kw=t(6000.0))
    assert (
        MF._rx(_bus(drive).motors["MILL"], 0.4) == 0.10
    )  # a plain motor at 400 V: 0.42
    assert MF.has_range(_bus(drive))  # nobody says whether it feeds back
    assert not MF.has_range(_bus({**drive, "drive_feeds_back": True}))
    assert not MF.has_range(_bus(_motor(motors_total_kw=t(6000.0))))


def test_a_reader_that_wants_the_machines_alone_gets_no_motor_at_either_end():
    c = _bus(extra=_battery())
    alone = campus_fault_levels(c, {"MILL"}, motors=False).set_index("bus").loc["A"]
    assert alone["ikss_max_high_ka"] == alone["ikss_max_ka"]
    assert alone["ikss_max_ka"] == pytest.approx(GRID_KA, rel=1e-9)
    c, online = _bus(_motor(), extra=_battery()), {"BESS", "MILL"}
    assert len(machine_net(c, online, island=True).motor) == 1
    assert machine_net(c, online, island=True, motors=False).motor.empty


def test_a_rating_without_a_value_is_not_a_pass():
    assert judge_range((9.0, 24.0), (9.0, 24.0), math.nan, 50)[0] is None


def test_the_note_leaves_out_the_total_of_a_load_that_is_not_built():
    c = _bus({"motors_total_kw": t(4000.0)})
    assert "MILL (4 MW in all" in MF.motor_note(c, {"MILL"})
    assert "MILL" not in MF.motor_note(c, set())


def test_the_note_names_three_loads_and_counts_the_rest():
    more = {
        f"L{i}": {"kind": "load", "bus": "A", "p_mw": t(1.0), "pf": t(0.95)}
        for i in range(4)
    }
    assert (
        "how much of L0, L1, L2 and 2 more is motors (14 MW): none at the low end"
        in MF.motor_note(_bus(extra=more))
    )
    three = {u: more[u] for u in ("L0", "L1")}
    assert "how much of L0, L1, MILL is motors (12 MW)" in MF.motor_note(
        _bus(extra=three)
    )


def test_a_campus_without_a_load_has_no_note():
    spec = campus_spec()
    units = spec["campus"]["units"]
    spec["campus"]["units"] = {u: v for u, v in units.items() if v["kind"] != "load"}
    assert MF.motor_note(build_campus(spec)) == ""


# ── the campus description ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    "motor, match",
    [
        ({"motor_kw": t(6000.0)}, "both motor_kw and start_method"),
        ({"start_method": "dol"}, "both motor_kw and start_method"),
        ({"i_start_pu": t(5.0)}, "both motor_kw and start_method"),
        (_motor("star"), "both motor_kw and start_method"),
        (_motor(kw=0.0), "must be positive"),
        (
            {"motor_kw": t(0.0)},
            "both motor_kw and start_method",
        ),  # a default 0 states nothing
        ({"motors_total_kw": t(-1.0)}, "must be non-negative"),
        ({"motors_total_kw": 0.0}, "mapping with 'value' and 'source'"),
        (_motor(motors_total_kw=t(5000.0)), "below its largest motor"),
        (
            {"motor_kw": 6000.0, "start_method": "dol"},
            "mapping with 'value' and 'source'",
        ),
        (_motor(drive_feeds_back=False), "only for start_method 'vfd'"),
        (_motor("vfd", drive_feeds_back="no"), "true or false"),
    ],
)
def test_a_motor_that_is_not_fully_stated_is_refused(motor, match):
    with pytest.raises(ContractError, match=match):
        _bus(motor)


def test_only_a_load_has_a_motor():
    spec = campus_spec()
    unit = next(v for v in spec["campus"]["units"].values() if v["kind"] != "load")
    unit.update(_motor())
    with pytest.raises(ContractError, match="unknown field"):
        build_campus(spec)


# ── the draft from a project ────────────────────────────────────────────────


@pytest.mark.parametrize(
    "stated, motor",
    [
        (
            {"motor_kw": 6000.0, "start_method": "dol"},
            {"motor_kw": 6000.0, "start_method": "dol"},
        ),
        (
            {"motor_kw": 6000.0, "start_method": "soft", "i_start_pu": 3.0},
            {"motor_kw": 6000.0, "start_method": "soft", "i_start_pu": 3.0},
        ),
        ({"motor_kw": 6000.0, "start_method": ""}, {}),
        ({"motor_kw": 0.0, "start_method": "dol"}, {}),
        ({"motor_kw": math.nan, "start_method": "dol"}, {}),
        ({"motor_kw": math.inf, "start_method": "dol"}, {}),
        *(
            (
                {"motor_kw": 6000.0, "start_method": "dol", "i_start_pu": own},
                {"motor_kw": 6000.0, "start_method": "dol"},
            )
            for own in (0.0, math.inf)
        ),
        ({}, {}),
    ],
)
def test_the_draft_takes_the_motor_of_a_process_unit(stated, motor):
    from gridspine.producers.campus import _motor as drafted

    links = pd.DataFrame({k: [v] for k, v in stated.items()}, index=["MILL"])
    got = drafted(links, "MILL")
    assert {
        k: v["value"] if isinstance(v, dict) else v for k, v in got.items()
    } == motor


def test_only_the_switchgear_side_counts_motors():
    """A reader that needs the grid or the machines alone leaves them out."""
    c = _bus(_motor())
    without = campus_fault_levels(c, set(), motors=False).set_index("bus")
    assert without.at["A", "ikss_max_ka"] == pytest.approx(
        2000.0 / (SQ3 * 20.0), rel=1e-9
    )
    assert without.at["A", "motor_note"] == ""


def test_a_motor_does_not_clear_a_torsional_interaction_flag():
    """The UIF compares the fault level with and without a machine; a motor's infeed would make it smaller."""
    from gridspine.static.ssti_uif import campus_uif

    genset = {
        "kind": "genset",
        "bus": "C",
        "p_mw": t(10.0),
        "s_mva": t(12.5),
        "xd_pp": t(0.15),
        "rx_sc": t(0.07),
    }
    units = {**_battery(), "G1": genset, "G2": genset}
    plain, motor = (
        campus_uif(_bus(m, sk=300.0, extra=units), 0.1).rows for m in (None, _motor())
    )
    assert len(plain) and motor["uif"].tolist() == pytest.approx(
        plain["uif"].tolist(), rel=1e-12
    )


@pytest.mark.parametrize("genset", [False, True])
def test_the_unbalanced_faults_of_the_island_count_the_motors_too(genset):
    from gridspine.static.island_sc_seq import unbalanced_fault_levels

    units = _battery()
    if genset:
        units["G"] = {
            "kind": "genset",
            "bus": "C",
            "p_mw": t(10.0),
            "s_mva": t(12.5),
            "xd_pp": t(0.15),
            "rx_sc": t(0.07),
        }
    on = {*units, "MILL"}
    plain, motor = (_bus(m, extra=units) for m in (None, _motor()))
    was, now = (
        unbalanced_fault_levels(c, online=on).set_index("bus") for c in (plain, motor)
    )
    sym = island_fault_levels(motor, online=on).set_index("bus")["ikss_max_ka"]
    for bus in ("A", "C"):
        # the converters add in phase here and as amounts there
        assert now.at[bus, "ik3_max_ka"] == pytest.approx(sym[bus], rel=2e-2)
        two = was.at[bus, "ik2_max_ka"]
        # converters alone have no negative-sequence path, so nothing was calculated; the motor is one
        assert math.isnan(two) is not genset
        # a motor's two-phase current is sqrt(3) / 2 of its three-phase one, and the converter adds to it
        assert now.at[bus, "ik2_max_ka"] > (two if genset else 0.0) + 0.75 * OWN_KA
    for col in ("ik3_min_ka", "ik2_min_ka", "ik1_min_ka"):
        assert now[col].tolist() == pytest.approx(was[col].tolist(), nan_ok=True)


@pytest.mark.parametrize("none", [False, True])
def test_new_equipment_is_chosen_for_the_whole_load_as_motors_and_says_so(
    tmp_path, none
):
    run = _run(tmp_path)
    path = run / D.CAMPUS_YAML
    spec = yaml.safe_load(path.read_text())
    for u in spec["campus"]["units"].values():
        if none and u["kind"] == "load":
            u["motors_total_kw"] = t(0.0)
    path.write_text(yaml.safe_dump(spec))
    sc = pd.read_csv(run / D.SHORT_CIRCUIT_CSV)
    more = 0.0 if none else 8.0
    sc.assign(
        ikss_max_high_ka=sc["ikss_max_ka"] + more,
        ip_max_high_ka=sc["ip_max_ka"] + 2 * more,
    ).to_csv(run / D.SHORT_CIRCUIT_CSV, index=False)
    out = D.rate_campus(run)
    beside = {
        a["applies_to"]: a["value"]
        for a in out["assumptions"]
        if a["name"] == "motor_fault_current"
    }
    chosen = out["switchgear"].set_index("bus").at["MV1", "chosen_ka"]
    if none:
        assert beside == {} and chosen == 31.5  # 21.4 kA and the margin
        return
    assert chosen == 40.0  # 29.4 kA and the margin
    assert out["cables"]["ith_ka"].iloc[0] > 29.0
    assert beside["cables"].startswith(
        MF.CABLE_BASIS + ". With the stated motors alone CB1 2 x 240 mm² (EUR "
    )
    assert beside["switchgear"].startswith(
        MF.SWITCHGEAR_BASIS + ". With the stated motors alone "
    )
    assert "MV1 31.5 kA (EUR " in beside["switchgear"] and beside[
        "switchgear"
    ].endswith(MF.SETTLE)


@pytest.mark.parametrize(
    "ka, flag",
    [(25.0, "declared_below_chosen"), (31.5, "motors_not_decided"), (40.0, None)],
)
def test_a_declared_rating_between_the_two_choices_is_not_decided(tmp_path, ka, flag):
    run = _run(tmp_path)
    sc = pd.read_csv(run / D.SHORT_CIRCUIT_CSV)
    sc["rated_ka"] = sc["rated_ka"].where(sc["bus"] != "MV1", ka)
    sc.assign(
        ikss_max_high_ka=sc["ikss_max_ka"] + 8.0, ip_max_high_ka=sc["ip_max_ka"] + 16.0
    ).to_csv(run / D.SHORT_CIRCUIT_CSV, index=False)
    got = D.rate_campus(run)["switchgear"].set_index("bus").at["MV1", "flag"]
    assert got == flag


@pytest.mark.parametrize(
    "declared, flag",
    [(0.7, "declared_below_chosen"), (0.8, "motors_not_decided"), (1.2, None)],
)
def test_a_declared_cable_follows_the_same_three_states(tmp_path, declared, flag):
    """0.72 kA of cable would do for the stated motors, 0.92 kA for the whole load as motors."""
    run = _run(tmp_path, declared_i_ka=declared)
    sc = pd.read_csv(run / D.SHORT_CIRCUIT_CSV)
    sc.assign(
        ikss_max_high_ka=sc["ikss_max_ka"] + 8.0, ip_max_high_ka=sc["ip_max_ka"] + 16.0
    ).to_csv(run / D.SHORT_CIRCUIT_CSV, index=False)
    assert D.rate_campus(run)["cables"].iloc[0]["flag"] == flag


def test_a_not_decided_rating_stays_so_beside_a_period_without_a_current(tmp_path):
    run = _run(tmp_path)
    sc = pd.read_csv(run / D.SHORT_CIRCUIT_CSV)
    sc["rated_ka"] = sc["rated_ka"].where(sc["bus"] != "MV1", 31.5)
    sc = sc.assign(
        ikss_max_high_ka=sc["ikss_max_ka"] + 8.0, ip_max_high_ka=sc["ip_max_ka"] + 16.0
    )
    gap = sc.assign(
        period=sc["period"].max() + 1,
        ikss_max_ka=math.nan,
        ip_max_ka=math.nan,
        ikss_max_high_ka=math.nan,
        ip_max_high_ka=math.nan,
    )
    pd.concat([sc, gap]).to_csv(run / D.SHORT_CIRCUIT_CSV, index=False)
    flag = D.rate_campus(run)["switchgear"].set_index("bus").at["MV1", "flag"]
    assert flag == "motors_not_decided; partly_evaluated"


def test_the_emt_reference_is_the_grid_and_the_sources_without_the_motors():
    with_motor, without = _bus(_motor()), _bus({"motors_total_kw": t(0.0)})
    (got,), (want,) = (
        stage_reference(c, {"all": {"MILL"}}) for c in (with_motor, without)
    )
    assert got["ikss_max_ka"] == want["ikss_max_ka"]
    assert _row(with_motor)["ikss_max_ka"] > got["ikss_max_ka"]


def test_the_joint_optimisation_holds_a_given_rating_to_the_low_end_and_its_own_choice_to_the_high_end():
    """MOTOR-RANGE-1: a rating between the ends is not decided, so it is not broken; new equipment covers both."""
    (row,) = campus_fault_levels(_bus(), {"MILL"}).query("bus == 'A'").itertuples()
    assert row.ikss_max_high_ka > row.ikss_max_ka and row.ip_max_high_ka > row.ip_max_ka
    assert _duty(row, set()) == (row.ikss_max_ka, row.ip_max_ka)
    assert _duty(row, {"A"}) == (row.ikss_max_high_ka, row.ip_max_high_ka)


def test_the_grid_level_beside_an_island_relay_leaves_the_motors_out():
    def grid_ka(motor):
        spec = feeder([relay("R", "F1", "B", 0.1)])
        load = {"kind": "load", "bus": "B", "p_mw": t(10.0), "pf": t(0.95)}
        spec["campus"]["units"]["MILL"] = {**load, **motor}
        return relay_check(build_campus(spec))["grid_ikss_max_ka"].item()

    assert grid_ka(_motor()) == grid_ka({"motors_total_kw": t(0.0)})
