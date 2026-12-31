"""
A campus study with switches: the critical hours, the sizing and the results
of a run (slice 3).
"""

import ast
import json
import math
from pathlib import Path

import pandas as pd
import pypsa
import pytest
import yaml

from gridspine.drivers import campus_study as cs
from gridspine.ingest.campus import build_campus
from gridspine.ranking.campus import (
    _downstream,
    campus_metrics,
    select_campus_hours,
)
from gridspine.schema.campus import HOURLY_CSV, PCC_CSV
from gridspine.schema.contracts import ContractError
from gridspine.schema.switches import SWITCH_READERS
from gridspine.static import campus_flow as F
from gridspine.static import campus_sc
from gridspine.static.campus_compliance import _hold_back, _switch_fault_row
from gridspine.static.switches import switched_over
from tests.gridspine.test_campus import t
from tests.gridspine.test_switches_campus import (
    beside,
    coupler,
    interlocks_only,
    transfer_campus,
    two_bars,
)
from tests.gridspine.test_switches_flow import mill

#: MW of each unit in two hours. MV1 and MV2 hang on TR1, MV3 on TR2.
POWER = {
    "DC_LOAD": (-50.0, -20.0),
    "BESS1": (0.0, 0.0),
    "PV1": (15.0, 0.0),
    "GEN1": (0.0, 5.0),
    "DC_2": (-10.0, -4.0),
    "DC_4": (-2.0, -1.0),
}


def metrics(spec):
    units = spec["campus"]["units"]
    rows = [
        {"unit_id": u, "period": 2030, "hour": h, "p_mw": p, "status": 1}
        for u in units
        for h, p in enumerate(POWER[u])
    ]
    hourly = pd.DataFrame(rows)
    net = -hourly.groupby("hour")["p_mw"].sum()
    pcc = pd.DataFrame(
        {"period": 2030, "hour": net.index, "weight": 1.0, "import_mw": net.to_numpy()}
    )
    return campus_metrics(hourly, pcc, spec).loc[2030]


def groups(spec):
    found = metrics(spec)
    return {c: found[c].tolist() for c in found if c.startswith("trafo_")}


# --------------------------------------------------------------------------
# critical hours


def test_an_open_coupler_leaves_two_transformer_groups():
    # TR1: -50 + 15 = -35 and -20 + 5 = -15 MW; TR2: its own load
    assert groups(two_bars()) == {
        "trafo_TR1_mw": [35.0, 15.0],
        "trafo_TR2_mw": [10.0, 4.0],
    }


def test_a_closed_coupler_makes_one_group_of_the_two_transformers():
    assert groups(two_bars(normal_position="closed")) == {
        "trafo_TR1+TR2_mw": [45.0, 19.0]
    }


@pytest.mark.parametrize(
    "position, tr1, tr2",
    [("MV2", 37.0, 10.0), ("MV3", 35.0, 12.0), ("open", 35.0, 10.0)],
)
def test_the_load_of_a_transfer_switch_belongs_to_the_side_it_stands_on(
    position, tr1, tr2
):
    found = groups(transfer_campus(position))
    assert (found["trafo_TR1_mw"][0], found["trafo_TR2_mw"][0]) == (tr1, tr2)


def test_a_load_without_supply_still_counts_in_the_consumption():
    """Its hour is selected, so that the study can fail there."""
    spec = transfer_campus("open")
    assert metrics(spec)["consumption_mw"].tolist() == [62.0, 25.0]
    selected = select_campus_hours(
        metrics(spec).set_index(
            pd.MultiIndex.from_product([[2030], [0, 1]], names=["period", "hour"])
        ),
        k=1,
    )
    assert "max_consumption_mw" in selected.set_index("hour").at[0, "reasons"]


def test_a_cable_beside_a_closed_coupler_is_no_way_of_its_own():
    """Both ends of the cable are one bus then, and nothing else changes."""
    spec = two_bars(normal_position="closed", from_bus="MV1", to_bus="MV2")
    assert groups(spec) == {"trafo_TR1_mw": [35.0, 15.0], "trafo_TR2_mw": [10.0, 4.0]}


def test_a_chain_of_closed_switches_is_one_bus():
    spec = two_bars(normal_position="closed")
    spec["campus"]["switches"]["BC-2"] = {
        "kind": "tie",
        "from_bus": "MV2",
        "to_bus": "MV3",
        "normal_position": "closed",
    }
    assert groups(spec) == {"trafo_TR1+TR2_mw": [45.0, 19.0]}


@pytest.mark.parametrize(
    "spec", [beside(two_bars(), "switches"), beside(interlocks_only(), "interlocks")]
)
def test_the_critical_hours_refuse_a_block_beside_the_campus(spec):
    with pytest.raises(ContractError, match="beside “campus”"):
        metrics(spec)


# --------------------------------------------------------------------------
# a run, from the critical hours to the ratings


def run_dir(path, spec, hours):
    """A prepared run: ``hours`` = ``{hour: {unit: MW drawn}}``, every other unit at its rated load."""
    units = build_campus(spec, SIZE).units
    rows = [
        {"unit_id": u, "period": 2030, "hour": h, "status": 1,
         "p_mw": -mw.get(u, x["p_mw"] if x["kind"] == "load" else 0.0)}
        for h, mw in hours.items()
        for u, x in units.iterrows()
    ]  # fmt: skip
    hourly = pd.DataFrame(rows)
    net = -hourly.groupby("hour")["p_mw"].sum()
    pcc = pd.DataFrame(
        {"period": 2030, "hour": net.index, "weight": 1.0, "import_mw": net.to_numpy()}
    )
    (path / cs.CAMPUS_YAML).write_text(yaml.safe_dump(spec))
    gone = {"network_path": str(path / "gone.nc"), "network_sha256": ""}
    (path / cs.CAMPUS_MANIFEST).write_text(json.dumps(gone))
    hourly.to_csv(path / HOURLY_CSV, index=False)
    pcc.to_csv(path / PCC_CSV, index=False)
    return path


SIZE = "gridspine.drivers.campus_study.size_campus"
SWITCH_FILES = (cs.LF_SWITCH_CSV, cs.SC_POSITIONS_CSV, cs.SC_SWITCH_CSV)


def study(path, spec, hours, k=1):
    run = run_dir(path, spec, hours)
    selection = cs.rank_campus(run, k=k)
    out = cs.size_campus(run, F.SizingCriteria(margin=0.0))
    return run, selection, out["compliance"].set_index("check")


def rated(spec, ka=25.0):
    c = spec["campus"]
    c["pcc"]["ik_rated_ka"] = t(ka)
    for b in c["buses"].values():
        b["ik_rated_ka"] = t(ka)
    for s in c["switches"].values():
        s["i_rated_ka"], s["ik_rated_ka"] = t(2.0), t(ka)
    return spec


def without_motors(spec):
    """Every load states that it has no motor: the fault levels have one end."""
    for unit in spec["campus"]["units"].values():
        if unit["kind"] == "load":
            unit["motors_total_kw"] = t(0.0)
    return spec


def test_an_hour_without_supply_is_studied_even_when_it_is_the_quietest(tmp_path):
    spec = rated(mill("open"))
    quiet = {"PRESS": 0.5, "DRYER": 0.2, "PUMPS": 0.1}
    hours = {
        0: {"PUMPS": 0.0},
        1: {**quiet, "PUMPS": 0.0},
        2: quiet,
        3: {**quiet, "PUMPS": 0.05},
    }
    run, selection, rows = study(tmp_path, spec, hours)
    at = selection.set_index("hour")["reasons"]
    assert at[2] == ["max_no_supply_mw"] and 3 not in at
    assert rows.at["campus_voltage", "status_as_is"] == "fail"
    assert rows.at["campus_voltage", "worst_hour"] == 2
    # the fault levels are calculated per switch position: an hour without supply does not hold them back
    faults = ["switchgear", "switch_fault_level"]
    assert (
        set(rows.loc[faults, "status_as_is"]) == {"pass"}
        and rows.loc[faults, "no_result"].isna().all()
    )
    held = rows.drop([*faults, "switch_over"], errors="ignore")
    assert "pass" not in set(held["status_as_is"]) | set(held["status_with_measures"])
    assert "“PUMPS” at bus “PUMP_BOARD”" in rows.at["campus_voltage", "detail"]
    (whole,) = set(held["no_result"])  # the same in each row
    assert rows.at["campus_voltage", "detail"].startswith(
        "Fails: “PUMP_BOARD” has units in operation but no supply in 2 of the 4 studied hours, "
        f"so its voltage is outside the limits. {whole}"
    )
    # hours 0 and 1 have a voltage, 2 and 3 have none where units run: each is judged, two of them fail
    assert tuple(
        rows.loc["campus_voltage", ["hours_judged", "hours_failing", "hours_unsolved"]]
    ) == (4, 2, 0)
    rest = held.drop("campus_voltage")["detail"]
    assert rest.str.startswith(whole).all()
    after = [d.removeprefix(whole).strip() for d in rest]
    assert all(d[:1] == d[:1].upper() for d in after) and any(
        d.startswith("Inverters supply") for d in after
    )
    # said once: the board is the reason already, not also "no supply in any hour"
    assert "in any hour" not in rows.at["campus_voltage", "detail"]
    pcc = pd.read_csv(run / cs.LF_PCC_CSV)
    cut = pcc[pcc["no_supply"].notna()]
    # the sizing solves every hour, the ones nobody chose too
    assert set(cut["hour"]) == {2, 3} and not cut["converged"].any()


def test_a_study_without_supply_in_any_hour_still_answers(tmp_path):
    """No case has a bus or a transformer row then."""
    run, _, rows = study(tmp_path, rated(mill("open")), {0: {}, 1: {"PUMPS": 0.5}})
    assert rows.at["campus_voltage", "status_as_is"] == "fail"
    assert "“PUMPS” at bus “PUMP_BOARD”" in rows.at["campus_voltage", "detail"]
    held = rows.drop(["switchgear", "switch_fault_level"])  # these read no hour
    assert "pass" not in set(held["status_as_is"]) | set(held["status_with_measures"])
    assert tuple(rows.loc["campus_voltage", ["hours_judged", "hours_failing"]]) == (
        2,
        2,
    )
    for name in (cs.LF_BUS_CSV, cs.LF_TRAFO_CSV):
        table = pd.read_csv(run / name)
        assert table.empty and {"period", "hour", "case"} <= set(table)


def test_a_switch_is_judged_at_the_hour_of_its_own_highest_current(tmp_path):
    """The load behind it peaks while the site is low, in an hour nobody chose."""
    spec = rated(mill("A"))
    spec["campus"]["switches"]["TS-PUMPS"]["i_rated_ka"] = t(0.05)
    low = {"PRESS": 0.4, "DRYER": 0.4, "PUMPS": 0.1}
    hours = {0: {"PUMPS": 0.2}, 1: {**low, "PUMPS": 0.8}, 2: low}
    run, selection, rows = study(tmp_path, spec, hours)
    assert selection["hour"].tolist() == [0]
    row = rows.loc["switch_loading"]
    assert (row["status_as_is"], row["worst_hour"]) == ("fail", 1)
    assert (row["hours_judged"], row["hours_failing"]) == (3, 1)
    current = pd.read_csv(run / cs.LF_SWITCH_CSV)
    assert row["value"] == pytest.approx(current["loading_pct"].max())
    after = pd.read_csv(run / cs.STUDY_HOURS_CSV).set_index("hour")["reasons"]
    assert "largest switch current" in after[1]


def test_a_reason_in_front_leaves_a_name_as_it_is_written():
    for detail, said in (
        ("worst at A", "Worst at A"),
        ("ta+tb: 1 x 10 MVA", "ta+tb: 1 x 10 MVA"),
        ("", ""),
    ):
        row = {"status_as_is": "pass", "status_with_measures": "fail", "detail": detail}
        _hold_back(row, "Why.")
        assert row["detail"] == f"Why. {said}".strip()
        assert (row["status_as_is"], row["status_with_measures"]) == ("unknown", "fail")


@pytest.mark.parametrize(
    "why, held",
    [
        ("no_rating", {"switchgear": "not_rated", "switch_fault_level": "unknown"}),
        ("some_positions", {"switchgear": "unknown", "switch_fault_level": "unknown"}),
        ("never_supplied", {"switchgear": "unknown", "switch_fault_level": "pass"}),
    ],
)
def test_fault_levels_beside_an_hour_without_supply_pass_only_when_they_are_judged(
    tmp_path, monkeypatch, why, held
):
    spec = rated(mill("open"))
    c = spec["campus"]
    if why == "no_rating":
        del c["buses"]["PUMP_BOARD"]["ik_rated_ka"], c["switches"]["BC"]["ik_rated_ka"]
    elif why == "some_positions":
        monkeypatch.setattr(campus_sc, "MAX_FAULT_POSITIONS", 1)
    else:
        # the campus file refuses such a board, so its fault levels are taken away here
        real = cs.position_fault_levels

        def without(*args):
            found = real(*args)
            board = found.buses["bus"] == "PUMP_BOARD"
            found.buses.loc[board, ["ikss_max_ka", "ip_max_ka"]] = math.nan
            found.buses["adequate"] = found.buses["adequate"].astype(object).mask(board)
            return found

        monkeypatch.setattr(cs, "position_fault_levels", without)
    _, _, rows = study(tmp_path, spec, {0: {}})
    assert rows.at["campus_voltage", "status_as_is"] == "fail"
    assert rows.loc[list(held), "status_as_is"].to_dict() == held


def test_a_run_with_switches_has_its_rows_and_files(tmp_path):
    run, _, rows = study(tmp_path, rated(mill("A")), {0: {}})
    assert "no_result" not in rows
    good = ["pcc_reactive", "pcc_voltage", "campus_voltage", "transformer_loading", "switchgear", "switch_loading",
            "switch_fault_level"]  # fmt: skip
    assert rows.loc[good, "status_as_is"].to_dict() == dict.fromkeys(good, "pass")
    # a pass names the position of its worst figure too
    assert "source: assumed, with “BC” closed" in rows.at["switchgear", "detail"]
    over = rows.loc["switch_over"]
    assert over["status_as_is"] == over["status_with_measures"] == "unknown"
    assert "If transformer “TA” or “TB” is out, a switch may" in over["detail"]
    current = pd.read_csv(run / cs.LF_SWITCH_CSV)
    assert set(current["case"]) == {"intact"} and set(current["contact"]) == {
        "BC",
        "TS-PUMPS~1",
        "TS-PUMPS~2",
    }
    # the coupler, and the pumps on A, on B or on neither
    positions = pd.read_csv(run / cs.SC_POSITIONS_CSV)
    assert len(positions.groupby(["moved", positions["out"].fillna("")])) == 6
    assert pd.read_csv(run / cs.SC_SWITCH_CSV)["switch"].tolist() == ["BC", "TS-PUMPS"]


def test_the_fault_levels_are_judged_in_the_worst_position(tmp_path):
    spec = without_motors(rated(mill("A")))
    normal = pd.read_csv(study(tmp_path, spec, {0: {}})[0] / cs.SC_POSITIONS_CSV)
    ik = normal.groupby("moved")["ikss_max_ka"].max()
    apart, together = ik["{}"], ik['{"BC": "closed"}']
    assert together > 1.1 * apart
    (tmp_path / "b").mkdir()
    # between the two: only the closed coupler is too much
    run, _, rows = study(
        tmp_path / "b",
        without_motors(rated(mill("A"), float(apart + together) / 2)),
        {0: {}},
    )
    row = rows.loc["switchgear"]
    assert row["status_as_is"] == "fail" and row["value"] == pytest.approx(together)
    assert "A: Ik''" in row["detail"] and "with “BC” closed" in row["detail"]
    ratings = cs.rate_campus(run)
    assert ratings["switchgear"].set_index("bus").at["A", "ikss_ka"] == pytest.approx(
        together
    )
    assert ratings["assumptions"][-1]["name"] == "switch_position"


def test_the_minimum_with_hot_cables_is_not_calculated_with_switches(tmp_path):
    """The sequence networks behind it know none. The column is there, so the run does not read as an older one."""
    spec = rated(mill("A"))
    levels = pd.read_csv(study(tmp_path, spec, {0: {}})[0] / cs.SHORT_CIRCUIT_CSV)
    assert levels["ikss_min_end_ka"].isna().all()
    assert levels["ikss_min_ka"].notna().any()
    campus = build_campus(spec, SIZE)
    with pytest.raises(ContractError, match="does not support switches yet"):
        campus_sc.campus_fault_levels(campus, set(), end_of_fault=True)


def test_the_rating_of_a_board_without_any_fault_level_says_why(tmp_path):
    run, *_ = study(tmp_path, rated(mill("A")), {0: {}})
    levels = pd.read_csv(run / cs.SHORT_CIRCUIT_CSV)
    ends = ["ikss_max_ka", "ip_max_ka", "ikss_max_high_ka", "ip_max_high_ka"]
    levels.loc[levels["bus"] == "PUMP_BOARD", ends] = math.nan
    levels.to_csv(run / cs.SHORT_CIRCUIT_CSV, index=False)
    chosen = cs.rate_campus(run)["switchgear"].set_index("bus")
    assert (
        chosen.at["PUMP_BOARD", "governing"]
        == "no fault level: no supply in any calculated switch position"
    )
    assert chosen.at["PUMP_BOARD", "flag"] == "not_evaluated"
    assert "calculated switch position" not in chosen.at["A", "governing"]


def test_the_bays_of_a_board_with_a_switch_say_that_the_switch_is_not_counted(tmp_path):
    """The bay rule counts feeders; a missing bay must not read as a checked count (E6-10)."""
    spec = rated(mill("A"))
    run, *_ = study(tmp_path, spec, {0: {}})
    notes = cs.rate_campus(run)["switchgear"].set_index("bus")["bays_note"]
    at = {
        str(bus)
        for w in spec["campus"]["switches"].values()
        for bus in [
            *w.get("source_buses", ()),
            *(w[k] for k in ("load_bus", "from_bus", "to_bus") if k in w),
        ]
    }
    assert "PUMP_BOARD" in at and set(notes.index) - at
    for bus, note in notes.items():
        assert note.endswith(cs.SWITCH_BAYS) == (bus in at), (bus, note)


def test_boards_whose_names_are_numbers_keep_their_fault_level_in_the_ratings(tmp_path):
    spec = rated(mill("A"))
    c = spec["campus"]
    names = {b: str(i) for i, b in enumerate([c["pcc"]["bus"], *c["buses"]], 1)}
    c["buses"] = {names[b]: row for b, row in c["buses"].items()}
    for row in [c["pcc"], *(r for part in ("transformers", "units", "switches") for r in c[part].values())]:  # fmt: skip
        for key, b in row.items():
            if key.endswith("bus") or b in ("A", "B"):
                row[key] = names[b]
            elif key == "source_buses":
                row[key] = [names[x] for x in b]
    run, *_ = study(tmp_path, spec, {0: {}})
    chosen = cs.rate_campus(run)["switchgear"].set_index("bus")
    assert set(chosen.index) == set(names.values())
    assert not chosen["governing"].str.contains("no fault level").any()


def test_a_rating_from_some_positions_only_carries_a_flag(tmp_path, monkeypatch):
    run, *_ = study(tmp_path, rated(mill("A")), {0: {}})
    flags = cs.rate_campus(run)["switchgear"]["flag"]
    assert not flags.fillna("").str.contains("positions_not_calculated").any()
    monkeypatch.setattr(campus_sc, "MAX_FAULT_POSITIONS", 3)
    (tmp_path / "b").mkdir()
    run, _, rows = study(tmp_path / "b", rated(mill("A")), {0: {}})
    assert rows.at["switchgear", "status_as_is"] == "unknown"
    assert "switch positions are not calculated" in rows.at["switchgear", "detail"]
    assert rows.at["switchgear", "detail"].count("If the plant has interlocks") == 1
    assert rows.at["switch_fault_level", "status_as_is"] == "unknown"
    flags = cs.rate_campus(run)["switchgear"]["flag"]
    assert flags.fillna("").str.contains("positions_not_calculated").all()
    monkeypatch.setattr("gridspine.schema.switches.MAX_TRIED", 5)
    (tmp_path / "c").mkdir()
    _, _, many = study(tmp_path / "c", rated(mill("A")), {0: {}})
    assert "too many to list" in many.at["switchgear", "detail"]
    assert "interlocks" not in many.at["switchgear", "detail"]


def at_11_kv(spec):
    """The library has cables at 11 kV, and none at 10 kV."""
    c = spec["campus"]
    for b in c["buses"].values():
        b["vn_kv"] = 11.0
    for x in c["transformers"].values():
        x["vn_lv_kv"] = t(11.0)


def test_a_cable_rated_without_the_cut_hours_carries_a_flag(tmp_path):
    spec = rated(mill("open"))
    at_11_kv(spec)
    c = spec["campus"]
    c["buses"]["FAR"] = {"vn_kv": 11.0, "ik_rated_ka": t(25.0)}
    c["cables"] = {"CB": {"from_bus": "PUMP_BOARD", "to_bus": "FAR", "length_km": t(0.5), "r_ohm_per_km": t(0.1),
                          "x_ohm_per_km": t(0.1), "c_nf_per_km": t(300.0), "max_i_ka": t(0.5)}}  # fmt: skip
    c["cables"]["CA"] = {**c["cables"]["CB"], "from_bus": "A", "to_bus": "NEAR"}
    c["buses"]["NEAR"] = {"vn_kv": 11.0, "ik_rated_ka": t(25.0)}
    run, *_ = study(tmp_path, spec, {0: {}, 1: {"PUMPS": 0.0}}, k=2)
    cables = cs.rate_campus(run)["cables"].set_index("cable")
    assert "hours_without_supply" in cables.at["CA", "flag"]
    dead = cables.loc["CB"]
    assert (
        pd.isna(dead["chosen_id"])
        and dead["governing"] == "no load flow result in any studied hour"
    )


def test_the_files_of_the_switches_go_when_the_switches_go(tmp_path):
    spec = rated(mill("A"))
    run, *_ = study(tmp_path, spec, {0: {}})
    assert all((run / name).is_file() for name in SWITCH_FILES)
    c = spec["campus"]
    del c["switches"]
    c["units"]["PUMPS"]["bus"] = "A"
    del c["buses"]["PUMP_BOARD"]
    run, _, rows = study(tmp_path, spec, {0: {}})
    assert not any((run / name).exists() for name in SWITCH_FILES)
    assert not {"switch_loading", "switch_fault_level", "switch_over"} & set(rows.index)
    assert "no_supply" not in pd.read_csv(run / cs.LF_PCC_CSV)
    assert "no_supply_mw" not in pd.read_csv(run / cs.METRICS_CSV)


CLOSED = (cs.load_run_campus, cs.invest_campus, cs.voltage_stability_campus, cs.voltage_control_campus,
          cs.strength_campus, cs.planning_campus, cs.powerfactory_campus, cs.psse_campus, cs.ssti_screens_campus)  # fmt: skip


def test_every_other_way_in_still_refuses_switches(tmp_path, monkeypatch):
    spec = rated(mill("A"))
    run, *_ = study(tmp_path, spec, {0: {}})
    # some check first that the project has not changed since the run was prepared
    monkeypatch.setattr(cs, "_unchanged_project", lambda run_dir: pypsa.Network())
    for closed in CLOSED:
        with pytest.raises(ContractError, match="switches"):
            closed(run)


def test_a_study_opens_a_run_with_switches_only_under_its_own_name():
    tree = ast.parse(Path(cs.__file__).read_text())
    named = {
        (f.name, ast.unparse(call.args[1]))
        for f in tree.body
        if isinstance(f, ast.FunctionDef) and f.name != "load_run_campus"
        for call in ast.walk(f)
        if isinstance(call, ast.Call)
        and getattr(call.func, "id", None)
        in ("_run_campus_spec", "load_run_campus", "_built")
        and len(call.args) + len(call.keywords) > 1
    }
    own = ("rank_campus", "size_campus", "rate_campus", "run_unstated", "counted_unbuilt",
           "harmonic_scan_campus")  # fmt: skip
    assert named == {(n, n) for n in own} | {
        ("_compliance_not_judged", "run_unstated"),
        ("_size_context", "size_campus"),  # its worker processes
        ("_with_bays", "rate_campus"),
    }
    mine = f"{cs.__name__}."
    assert {r.removeprefix(mine) for r in SWITCH_READERS if r.startswith(mine)} == {
        *(n for _, n in named),
        "check_campus",  # these two build the file itself, under their own name
        "prepare_campus",
    }


@pytest.mark.parametrize("change, want", [
    ({}, ["TA", "TB"]),
    ({"BC": "closed"}, []),  # one group of two: the study takes each one out
])  # fmt: skip
def test_the_transformers_whose_boards_a_switch_can_move(change, want):
    spec = mill("A")
    for name, position in change.items():
        spec["campus"]["switches"][name]["normal_position"] = position
    assert switched_over(build_campus(spec, SIZE)) == want


def test_a_transformer_that_no_switch_stands_in_for_is_not_named():
    spec = mill("A")
    c = spec["campus"]
    c["buses"]["LV"] = {"vn_kv": 0.4}
    c["transformers"]["TL"] = {**c["transformers"]["TA"], "hv_bus": "A", "lv_bus": "LV", "vn_hv_kv": t(10.0),
                               "vn_lv_kv": t(0.4), "sn_mva": t(1.0)}  # fmt: skip
    assert switched_over(build_campus(spec, SIZE)) == ["TA", "TB"]


def test_a_board_that_is_never_fed_in_normal_operation_names_no_transformer():
    spec = mill("A")
    c = spec["campus"]
    c["switches"]["BC"]["normal_position"] = "closed"
    c["buses"]["SPARE"] = {"vn_kv": 10.0}
    c["switches"]["SC"] = coupler(from_bus="A", to_bus="SPARE")
    assert switched_over(build_campus(spec, SIZE)) == []


def test_a_transformer_with_a_closed_switch_beside_it_cuts_nothing_off():
    spec = mill("A")
    c = spec["campus"]
    c["buses"]["REG"] = {"vn_kv": 10.0}
    c["transformers"]["TR"] = {**c["transformers"]["TA"], "hv_bus": "A", "lv_bus": "REG"}  # fmt: skip
    c["switches"]["BY"] = coupler(from_bus="A", to_bus="REG")
    assert _downstream(spec)[0]["TR"] == {"REG"}
    c["switches"]["BY"]["normal_position"] = "closed"
    cut, supplied = _downstream(spec)
    assert "TR" not in cut and "REG" in supplied and cut["TA"] >= {"A", "REG"}


def fault(name, **over):
    over = {
        "ikss_max_high_ka": over.get("ikss_max_ka", 10.0),
        "ip_max_high_ka": over.get("ip_max_ka", 25.0),
        **over,
    }
    return {"not_decided": False, "switch": name, "ikss_max_ka": 10.0, "ip_max_ka": 25.0, "basis": "bus", "utilisation": 0.5,
            "rated_ka": 20.0, "rating_source": "assumed", "adequate": True, "moved": "{}", "out": None,
            "period": 2030, **over}  # fmt: skip


UNRATED = {"rated_ka": math.nan, "utilisation": math.nan, "adequate": None}
OPEN = {
    "ikss_max_high_ka": 22.0,
    "utilisation": 1.1,
    "adequate": None,
    "not_decided": True,
}
BAD = {
    "ikss_max_ka": 30.0,
    "utilisation": 1.5,
    "adequate": False,
    "moved": '{"BC": "closed", "TS": "B"}',
    "out": "TA",
}


@pytest.mark.parametrize("rows, status, says", [
    ([fault("BC")], "pass", "Worst: “BC”, 10.00 kA of 20 kA, peak 25.00 kA. Not checked: the peak current when a switch closes onto"),
    ([fault("BC", **UNRATED), fault("TS")], "unknown", "Not judged: switch “BC” has no rated short-time current. Enter it. Worst: “TS”, 10"),
    ([fault("BC", adequate=None), fault("TS")], "unknown", "Not judged: not every switch position is calculated for switch “BC”."),
    ([fault("BC", **UNRATED), fault("TS", **BAD)], "fail", "Worst: “TS”, 30.00 kA of 20 kA, peak 25.00 kA, with “BC” closed "
     "and “TS” in position B and “TA” out"),
    ([fault("BC", **{**BAD, "basis": "share_unknown"})], "fail", "Its own share of the current is not known, so"),
    ([fault("BC", basis="not_closed", **UNRATED)], "unknown", "Never closed with supply in a calculated position: “BC”."),
    ([fault("BC", basis="not_closed", **UNRATED), fault("TS")], "pass", "Never closed with supply in a calculated position: “BC”."),
    ([fault("BC", utilisation=0.9, ikss_max_ka=18.0), fault("TS")], "pass", "Worst: “BC”, 18.00 kA"),
    ([fault("BC", **OPEN), fault("TS")], "not_decided", "Not decided: “BC” within the rating with the "
     "stated motors, above it with everything that may be a motor. To settle it, state the total motor power"),
    ([fault("BC", **OPEN)], "not_decided", "Worst: “BC”, 10.00 to 22.00 kA of 20 kA, peak 25.00 kA"),
    ([fault("BC", **OPEN), fault("TS", adequate=None)], "unknown", "Not judged: not every switch position is calculated for switch “TS”. Not decided"),
    ([fault("BC", **OPEN), fault("TS", **BAD)], "fail", "Not decided: “BC”"),
])  # fmt: skip
def test_the_fault_current_row_of_the_switches(rows, status, says):
    row = _switch_fault_row(pd.DataFrame(rows))
    assert (row["status_as_is"], row["status_with_measures"]) == (status, status)
    assert says in row["detail"]


def test_an_hour_counts_once_however_many_of_its_cases_have_no_supply():
    spec = mill("open")
    spec["campus"]["switches"]["BC"]["normal_position"] = "closed"
    campus = build_campus(spec, SIZE)
    rows = pd.DataFrame(
        [
            {"unit_id": u, "p_mw": -x["p_mw"], "status": 1}
            for u, x in campus.units.iterrows()
        ]
    )
    cases = F.solve_cases(campus, rows)
    assert len(cases) == 3 and all(f.no_supply for f in cases.values())
    why = F.size_transformers({(2030, 0): cases}, campus)[F.SIZING_REASON]
    assert why.str.startswith("No result in 1 of the 1 studied hours.").all()


def test_an_outage_that_cuts_the_supply_is_not_one_without_a_solution():
    spec = mill("A")
    spec["campus"]["switches"]["BC"]["normal_position"] = "closed"
    campus = build_campus(spec, SIZE)
    intact = F.HourFlow(
        True,
        *(math.nan,) * 3,
        pd.DataFrame(
            {"trafo": ["TA", "TB"], "s_mva": [1.0, 1.0], "loading_pct": [2.0, 2.0]}
        ),
        pd.DataFrame(),
    )
    for why, hours in (("", 1), ("No supply: “PUMPS”", 0)):
        cases = {"intact": intact, "N-1:TA": F._not_converged(no_supply=why)}
        row = F.size_transformers({(2030, 0): cases}, campus).iloc[0]
        assert row["unconverged_hours"] == hours and not row["adequate"]


def test_a_switch_that_fails_stands_before_those_not_judged():
    row = _switch_fault_row(pd.DataFrame([fault("BC", **UNRATED), fault("TS", **BAD)]))
    assert row["detail"].startswith("Worst: “TS”")
    assert "Not judged: switch “BC” has" in row["detail"]


def test_the_position_named_is_the_one_of_the_current_shown(tmp_path, monkeypatch):
    """The peak decides with A alone, the highest Ik'' comes with the coupler closed."""
    kept = campus_sc.campus_fault_levels

    def peaky(campus, *args, **kwargs):
        found = kept(campus, *args, **kwargs)
        if campus.net.switch.loc[campus.net.switch["name"] == "BC", "closed"].item():
            return found
        # both ends of the motors (E2-06): the position that decides is read at the high end
        return found.assign(
            ip_max_ka=found["ikss_max_ka"] * 4.0,
            ip_max_high_ka=found["ikss_max_high_ka"] * 4.0,
        )

    monkeypatch.setattr(campus_sc, "campus_fault_levels", peaky)
    run, _, rows = study(tmp_path, rated(mill("A"), 63.0), {0: {}})
    level = pd.read_csv(run / cs.SHORT_CIRCUIT_CSV).set_index("bus").loc["A"]
    assert "BC" not in level["moved"] and level["ikss_max_moved"] == '{"BC": "closed"}'
    assert "with “BC” closed" in rows.at["switchgear", "detail"]


def test_a_study_whose_every_hour_cuts_a_load_off_finishes_and_says_which(tmp_path):
    hours = {h: {"PRESS": 0.5, "DRYER": 0.2, "PUMPS": 0.1} for h in (0, 1)}
    run, _, rows = study(tmp_path, rated(mill("open")), hours)
    assert not pd.read_csv(run / cs.LF_PCC_CSV)["converged"].any()
    assert rows.at["campus_voltage", "status_as_is"] == "fail"
    assert "“PUMPS” at bus “PUMP_BOARD”" in rows.at["campus_voltage", "detail"]
    faults = ["switchgear", "switch_fault_level"]
    assert "pass" not in set(rows.drop(faults)["status_as_is"])


def test_two_links_that_may_be_one_leave_the_switches_unjudged_too(tmp_path):
    """A mill whose project draws its grid connection as an import and an export link, behind TA and TB."""
    n = pypsa.Network()
    n.add("Bus", ["grid", "site"], v_nom=[33.0, 10.0])
    n.add("Link", "import", bus0="grid", bus1="site", p_nom=20.0)
    n.add("Link", "export", bus0="site", bus1="grid", p_nom=20.0)
    network = tmp_path / "network.nc"
    n.export_to_netcdf(network)
    spec = rated(mill("A"))
    c = spec["campus"]
    c["transformers"]["TA"]["pypsa_name"] = "import"
    c["transformers"]["TB"]["pypsa_name"] = "export"
    (tmp_path / "run").mkdir()
    run = run_dir(tmp_path / "run", spec, {0: {}})
    manifest = {
        "network_path": str(network),
        "network_sha256": cs._sha256_file(network),
    }
    (run / cs.CAMPUS_MANIFEST).write_text(json.dumps(manifest))
    assert set(cs.run_unstated(run)) == {"TA", "TB"}
    cs.rank_campus(run, k=1)
    rows = cs.size_campus(run, F.SizingCriteria(margin=0.0))["compliance"]
    status = rows.set_index("check")["status_as_is"]
    assert status["transformer_loading"] == status["switch_loading"] == "unknown"
    said = rows.set_index("check")["detail"]
    assert "import" in said["switch_loading"]
    assert "higher" in said["switch_fault_level"]


def test_a_unit_that_was_not_built_is_found_on_a_site_with_switches(
    tmp_path, monkeypatch
):
    spec = rated(mill("A"))
    unit = next(iter(spec["campus"]["units"]))
    spec["campus"]["units"][unit]["pypsa_name"] = "never"
    run = run_dir(tmp_path, spec, {0: {unit: 0.0}})
    monkeypatch.setattr(cs, "_unchanged_project", lambda run_dir: None)
    monkeypatch.setattr(cs, "not_built", lambda n, name: name == "never")
    assert cs.counted_unbuilt(run) == [unit]


def test_a_board_between_both_ends_of_the_motors_names_its_position_before_them(
    tmp_path,
):
    run, *_ = study(tmp_path, rated(mill("A")), {0: {}})
    levels = pd.read_csv(run / cs.SHORT_CIRCUIT_CSV).set_index("bus").loc["A"]
    (tmp_path / "b").mkdir()
    rating = float(levels["ikss_max_ka"] + levels["ikss_max_high_ka"]) / 2
    run, _, rows = study(tmp_path / "b", rated(mill("A"), rating), {0: {}})
    row = rows.loc["switchgear"]
    assert row["status_as_is"] == "not_decided"
    says = row["detail"]
    assert "A: not decided: Ik''" in says
    assert says.index("with “BC” closed") < says.index("Not stated how much of")
