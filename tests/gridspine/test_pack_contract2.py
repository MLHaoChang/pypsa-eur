# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Read-back of battery contract v2: the ``connected`` channel (GC-12 PR-D).

Oracles are hand-written result CSVs with literal statuses and times, a
frozen real v1 EMT pack (written by master 0ab07339, before the EMT pack
moved to v2) and a real ``write_emt_pack`` output at v2. GK A2 conditions
D-1..D-5 in .scratch/grid-compliance/issues/12-contract-connected-channel.md.
"""

import csv
import hashlib
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from gridspine.handoff.test_battery import (
    CHANNELS,
    CONTRACT_VERSIONS,
    Case,
    battery_json,
    contract_channels,
)
from gridspine.readback.channels import STATUS_NOT_READ, ChannelFrame, read_csv
from gridspine.readback.pack import (
    CONNECTED_READ,
    KNOWN_CONTRACT_VERSIONS,
    NO_CONNECTED,
    Ratings,
    _truncated,
    judge_pack,
    status_counts,
)
from gridspine.schema.contracts import ContractError
from tests.gridspine.test_pack import (
    GRID,
    PROFILE,
    RATINGS,
    T,
    _by_id,
    _csv,
    _emt_pack,
    _pscad,
    _ride_through,
    _rows,
)

V1_PACK = Path(__file__).parent / "data" / "emt_pack_v1"

FAULT_ID = "fault_3ph_skmin_xrmin_v030"
F_STEP_ID = "f_step_skmin_xrmin_up"
P_STEP_ID = "p_step_skmin_xrmin_up"


def _case(case_id, kind, params, trgc="07"):
    return Case(case_id, kind, trgc, GRID, 0.2, 1.5, contract_channels("2"), params)


FAULT = _case(FAULT_ID, "fault_3ph", {"v_retained_pu": 0.3, "duration_s": 0.15})
F_STEP = _case(F_STEP_ID, "f_step", {"step_hz": 0.5}, "06")


def _pack2(tmp_path, cases, contract="2"):
    pack = tmp_path / "pack"
    (pack / "results").mkdir(parents=True)
    text = battery_json(cases, contract_version="2")
    (pack / "battery.json").write_text(text, newline="\n")
    m = {
        "pack": "pscad_emt",
        "pack_version": "1",
        "contract_version": contract,
        "files": {"battery.json": hashlib.sha256(text.encode()).hexdigest()},
        "data_hash": "d" * 64,
    }
    (pack / "manifest.json").write_text(json.dumps(m))
    return pack


def _status(*spans):
    """
    The ``connected`` column from literal ``(t_from, value)`` breakpoints:
    1 before the first, then each value from its time on. ``None`` is a blank cell.
    """
    out = [1.0] * len(T)
    for t_from, value in spans:
        for k, t in enumerate(T):
            if t >= t_from - 1e-12:
                out[k] = value
    return out


def _write(path, channels, connected, unit="status"):
    """A result CSV; a ``None`` status is written as an empty cell."""
    names = list(channels)
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            ["time [s]"]
            + [f"{n} [{channels[n][0]}]" for n in names]
            + [f"connected [{unit}]"]
        )
        for k, t in enumerate(T):
            s = connected[k]
            w.writerow(
                [repr(float(t))]
                + [repr(float(channels[n][1][k])) for n in names]
                + ["" if s is None else repr(float(s))]
            )


def _fault_channels():
    return _ride_through(connected=False)


def _f_step_channels():
    f = np.where(T < 0.2, 50.0, 50.5)
    p = np.where(T < 0.2, 50.0, 35.0)  # (0.5 - 0.2) / 50 / 0.15 = 4 %: the droop passes
    return {"f_hz": ("Hz", f), "p_poc_mw": ("MW", p)}


def _judge(tmp_path, case, channels, connected, unit="status"):
    pack = _pack2(tmp_path, [case])
    _write(pack / "results" / f"{case.case_id}.csv", channels, connected, unit)
    j = judge_pack(pack, PROFILE, RATINGS)
    return j, _by_id(j)[case.case_id]


# --- D-1: the trip, the blank, the pass ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("case", "channels"),
    [(FAULT, _fault_channels()), (F_STEP, _f_step_channels())],
    ids=["fault_3ph", "f_step"],
)
def test_all_ones_passes(tmp_path, case, channels):
    j, c = _judge(tmp_path, case, channels, _status())
    sc = _rows(c)["stays_connected"]
    assert sc["status"] == "pass"
    assert c["status"] == "pass"
    assert j["header"]["connected"] == CONNECTED_READ


@pytest.mark.parametrize(
    ("case", "channels", "spans", "at"),
    [
        # 0 then 1 again: the first 0 is the trip
        (FAULT, _fault_channels(), [(0.25, 0.0), (0.26, 1.0)], 0.25),
        # blank, then a 0: the 0 still fails
        (FAULT, _fault_channels(), [(0.22, None), (0.3, 0.0)], 0.3),
        # 0, then blanks: a trip, not a poll failure
        (FAULT, _fault_channels(), [(0.24, 0.0), (0.27, None)], 0.24),
        # an f_step trip
        (F_STEP, _f_step_channels(), [(0.5, 0.0)], 0.5),
        (F_STEP, _f_step_channels(), [(0.4, None), (0.7, 0.0), (0.8, 1.0)], 0.7),
    ],
    ids=["0_then_1", "blank_then_0", "0_then_blank", "f_step_trip", "f_step_mixed"],
)
def test_a_zero_fails_at_the_first_zero(tmp_path, case, channels, spans, at):
    _, c = _judge(tmp_path, case, channels, _status(*spans))
    sc = _rows(c)["stays_connected"]
    assert sc["status"] == "fail"
    assert f"disconnected at {at:g} s" in sc["detail"]
    assert c["status"] == "fail"


@pytest.mark.parametrize(
    ("case", "channels"),
    [(FAULT, _fault_channels()), (F_STEP, _f_step_channels())],
    ids=["fault_3ph", "f_step"],
)
def test_blanks_without_a_zero_are_unknown_naming_the_first(tmp_path, case, channels):
    _, c = _judge(tmp_path, case, channels, _status((0.3, None), (0.31, 1.0)))
    sc = _rows(c)["stays_connected"]
    assert sc["status"] == "unknown"
    assert "status poll failed at t=0.3" in sc["detail"]
    assert c["status"] == "unknown"


def test_a_zero_before_the_event_is_not_judged_as_the_trip(tmp_path):
    # the window starts at t_event (0.2 s); a 0 at 0.1 s that recovers is not in it
    conn = _status((0.1, 0.0), (0.15, 1.0))
    _, c = _judge(tmp_path, F_STEP, _f_step_channels(), conn)
    assert _rows(c)["stays_connected"]["status"] == "pass"


def test_a_zero_exactly_at_t_event_is_the_trip(tmp_path):
    # the window is closed at t_event: a sample at 0.2 s is judged
    _, c = _judge(
        tmp_path, F_STEP, _f_step_channels(), _status((0.2, 0.0), (0.201, 1.0))
    )
    sc = _rows(c)["stays_connected"]
    assert sc["status"] == "fail" and "disconnected at 0.2 s" in sc["detail"]


def test_a_v2_pass_row_carries_no_missing_channel_reason(tmp_path):
    _, c = _judge(tmp_path, F_STEP, _f_step_channels(), _status())
    sc = _rows(c)["stays_connected"]
    assert sc["status"] == "pass"
    assert NO_CONNECTED not in sc["detail"] and "None" not in sc["detail"]
    assert not any(
        "connected" in r["detail"] for r in c["rows"] if r["check"] != "stays_connected"
    )


def test_one_stays_connected_row_per_case(tmp_path):
    for case, ch in ((FAULT, _fault_channels()), (F_STEP, _f_step_channels())):
        _, c = _judge(tmp_path / case.kind, case, ch, _status())
        assert [r["check"] for r in c["rows"]].count("stays_connected") == 1, case.kind


@pytest.mark.parametrize("reader", ["csv", "pscad"])
def test_a_v2_result_without_connected_is_unknown_naming_it(tmp_path, reader):
    pack = _pack2(tmp_path, [F_STEP])
    if reader == "csv":
        _csv(pack / "results" / f"{F_STEP_ID}.csv", _f_step_channels())
    else:
        _pscad(pack / "results", F_STEP_ID, _f_step_channels())
    c = _by_id(judge_pack(pack, PROFILE, RATINGS))[F_STEP_ID]
    sc = _rows(c)["stays_connected"]
    assert sc["status"] == "unknown"
    assert "the result has no 'connected' channel" in sc["detail"]
    assert _rows(c)["droop"]["status"] == "pass"


# --- D-3: unit and value gates ---------------------------------------------------------------------------------


def test_connected_not_in_status_is_unknown_naming_the_unit(tmp_path):
    _, c = _judge(tmp_path, FAULT, _fault_channels(), _status(), unit="pu")
    sc = _rows(c)["stays_connected"]
    assert sc["status"] == "unknown"
    assert "'connected' is in 'pu', expected 'status'" in sc["detail"]
    assert c["status"] == "unknown"


@pytest.mark.parametrize("value", [2.0, 0.5])
def test_a_value_outside_0_1_blank_is_unknown_naming_the_sample(tmp_path, value):
    j, c = _judge(
        tmp_path, FAULT, _fault_channels(), _status((0.4, value), (0.41, 1.0))
    )
    assert c["status"] == "unknown" and c["rows"] == []
    assert c["detail"].startswith("not judged: ")
    assert f"got {value!r} at 0.4 s" in c["detail"]
    # the pack is still judged: the error stays with its case
    assert j["header"]["contract_version"] == "2"


def test_a_literal_minus_one_in_a_csv_is_refused_not_read_as_blank(tmp_path):
    # -1 is the reader's own "not read" marker; written literally it is not 0, 1 or blank
    j, c = _judge(tmp_path, FAULT, _fault_channels(), _status((0.4, -1.0), (0.41, 1.0)))
    assert c["status"] == "unknown" and c["rows"] == []
    assert "unreadable" in c["detail"] and "must be 0, 1 or blank" in c["detail"]
    assert "got -1.0 at row 400" in c["detail"]


def test_a_literal_minus_one_in_a_pscad_result_is_refused(tmp_path):
    pack = _pack2(tmp_path, [FAULT])
    ch = dict(_fault_channels())
    ch["connected"] = ("status", np.array(_status((0.4, -1.0), (0.41, 1.0))))
    _pscad(pack / "results", FAULT_ID, ch)
    c = _by_id(judge_pack(pack, PROFILE, RATINGS))[FAULT_ID]
    assert c["status"] == "unknown" and c["rows"] == []
    assert c["detail"].startswith(f"{FAULT_ID}.inf unreadable: ")
    assert "got -1.0 at row 400" in c["detail"]


def test_connected_in_pu_with_a_blank_cell_is_refused_not_read_as_unread(tmp_path):
    # blank_status applies to a 'status' unit only; any other blank is refused
    _, c = _judge(tmp_path, FAULT, _fault_channels(), _status((0.3, None)), unit="pu")
    assert c["status"] == "unknown" and c["rows"] == []
    assert "unreadable" in c["detail"] and "missing or non-numeric value" in c["detail"]


def test_a_status_channel_not_named_blank_status_refuses_a_blank(tmp_path):
    path = tmp_path / "r.csv"
    _write(path, _f_step_channels(), _status((0.3, None)))
    assert read_csv(path, blank_status=("connected",)).channel("connected")[300] == (
        STATUS_NOT_READ
    )
    with pytest.raises(ContractError, match="missing or non-numeric value at row 300"):
        read_csv(path)


def test_a_pscad_connected_in_pu_reads_the_unit_gate_not_unreadable(tmp_path):
    pack = _pack2(tmp_path, [FAULT])
    ch = dict(_fault_channels())
    ch["connected"] = ("pu", np.array(_status((0.4, -1.0), (0.41, 1.0))))
    _pscad(pack / "results", FAULT_ID, ch)
    c = _by_id(judge_pack(pack, PROFILE, RATINGS))[FAULT_ID]
    sc = _rows(c)["stays_connected"]
    assert sc["status"] == "unknown"
    assert "'connected' is in 'pu', expected 'status'" in sc["detail"]


# --- D-2: a v1 pack never passes stays_connected ---------------------------------------------------------------


def _frozen_v1(tmp_path):
    pack = tmp_path / "v1"
    shutil.copytree(V1_PACK, pack, ignore=shutil.ignore_patterns("*.license"))
    return pack


def test_the_frozen_v1_pack_as_shipped_is_read_without_its_other_files(tmp_path):
    # GC-27: pscad_emt 1 is a legacy pack; only its battery (and ratings) are
    # checked, as before, so the fixture that ships no other file still reads
    pack = _frozen_v1(tmp_path)
    assert not (pack / "RSCAD_NOTES.md").exists()
    assert judge_pack(pack, PROFILE, RATINGS)["header"]["pack_version"] == "1"


def test_the_frozen_v1_pack_is_real_v1():
    m = json.loads((V1_PACK / "manifest.json").read_text())
    b = json.loads((V1_PACK / "battery.json").read_text())
    assert m["pack"] == "pscad_emt" and m["contract_version"] == "1"
    assert b["contract_version"] == "1"
    assert all("connected" not in c["channels"] for c in b["cases"])


#: one case of each kind GC-07 judges (pack.NOT_JUDGED are the others)
JUDGED_KINDS = ("fault_3ph", "fault_1ph", "p_step", "q_step", "v_step", "f_step")


def _every_v1_channel():
    """Every v1 channel, flat, in its contract unit: enough for each kind to be judged."""
    flat = {
        "v_poc_pu": 1.0,
        "theta_poc_deg": 0.0,
        "f_hz": 50.0,
        "p_poc_mw": 50.0,
        "q_poc_mvar": 5.0,
        "id_pu": 0.5,
        "iq_pu": 0.0,
        "i_poc_pu": 0.5,
    }
    units = {n: CHANNELS[n].unit for n in contract_channels("1")}
    assert set(flat) == set(units)
    return {n: (units[n], np.full_like(T, v)) for n, v in flat.items()}


def test_a_v1_pack_reads_unknown_on_every_stays_connected_row(tmp_path):
    pack = _frozen_v1(tmp_path)
    battery = json.loads((pack / "battery.json").read_text())["cases"]
    picked = {}
    for c in battery:
        picked.setdefault(c["kind"], c["case_id"])
    assert set(JUDGED_KINDS) <= set(picked)
    (pack / "results").mkdir()
    for kind in JUDGED_KINDS:
        # every result carries a 'connected' column of 1s; v1 does not read it
        _write(pack / "results" / f"{picked[kind]}.csv", _every_v1_channel(), _status())
    j = judge_pack(pack, PROFILE, RATINGS)
    assert j["header"]["contract_version"] == "1"
    assert j["header"]["connected"] == NO_CONNECTED
    cases = _by_id(j)
    for kind in JUDGED_KINDS:
        c = cases[picked[kind]]
        sc = _rows(c)["stays_connected"]
        assert sc["status"] == "unknown", kind
        assert "no connected channel (contract v1)" in sc["detail"], kind
        others = [r for r in c["rows"] if r["check"] != "stays_connected"]
        assert others and not any(NO_CONNECTED in r["detail"] for r in others), kind
    assert not any(c["status"] == "pass" for c in cases.values())


# --- D-4: versions ----------------------------------------------------------------------------------------------


def test_known_contract_versions_are_the_battery_s():
    assert KNOWN_CONTRACT_VERSIONS == CONTRACT_VERSIONS == ("1", "2")


@pytest.mark.parametrize("version", ["3", "0", ""])
def test_an_unknown_version_refuses_the_whole_pack(tmp_path, version):
    pack = _pack2(tmp_path, [FAULT], contract=version)
    with pytest.raises(ContractError, match="is not one this reader knows"):
        judge_pack(pack, PROFILE, RATINGS)


# --- D-2: a real v2 EMT pack ------------------------------------------------------------------------------------


def test_a_written_v2_emt_pack_reads_connected(tmp_path):
    p = _emt_pack(tmp_path).path
    m = json.loads((p / "manifest.json").read_text())
    assert m["contract_version"] == "2"
    fault = next(i for i in m["case_ids"] if i.startswith("fault_3ph_"))
    battery = json.loads((p / "battery.json").read_text())
    t_event = next(c for c in battery["cases"] if c["case_id"] == fault)["t_event_s"]
    trip = round(t_event + 0.05, 3)
    assert trip < T[-1]
    (p / "results").mkdir(exist_ok=True)
    _write(p / "results" / f"{fault}.csv", _fault_channels(), _status((trip, 0.0)))
    j = judge_pack(p, PROFILE, RATINGS)
    assert j["header"]["connected"] == CONNECTED_READ
    sc = _rows(_by_id(j)[fault])["stays_connected"]
    assert sc["status"] == "fail" and f"disconnected at {trip:g} s" in sc["detail"]


# --- a record that ends before the case does (WALK-FIX-1, issue 05) ---------------------------------------------

P_STEP = _case(P_STEP_ID, "p_step", {"step_pu": 0.1}, "06")


def _cut(tmp_path, case, channels, end, trip=None, ratings=RATINGS):
    """The judgment of ``case`` (t_end_s 1.5 s) on a record that stops at ``end``."""
    pack = _pack2(tmp_path, [case])
    status = np.ones_like(T) if trip is None else np.where(T >= trip, 0.0, 1.0)
    keep = T <= end + 1e-9
    _csv(
        pack / "results" / f"{case.case_id}.csv",
        {
            k: (u, np.asarray(v)[keep])
            for k, (u, v) in {**channels, "connected": ("status", status)}.items()
        },
        T[keep],
    )
    return judge_pack(pack, PROFILE, ratings)


def _recovering(took):
    """A ride-through whose active power is back ``took`` s after clearing (90 % at 0.9 of it)."""
    ch = _ride_through(connected=False)
    p = np.where(T < 0.2, 100.0, 100.0 * np.clip((T - 0.35) / took, 0.0, 1.0))
    return {**ch, "p_poc_mw": ("MW", p)}


def _p_step(rate):
    return {"p_poc_mw": ("MW", 50.0 + 10.0 * np.clip((T - 0.2) * rate, 0.0, 1.0))}


def test_a_plant_that_trips_after_the_cut_is_unknown_not_pass(tmp_path):
    full = _cut(tmp_path / "a", FAULT, _recovering(0.03), 1.5, trip=0.5)
    assert full["cases"][0]["status"] == "fail"
    cut = _cut(tmp_path / "b", FAULT, _recovering(0.03), 0.4, trip=0.5)
    case = cut["cases"][0]
    assert case["status"] == "unknown"
    assert "record ends at 0.4 s" in case["detail"] and "1.5 s" in case["detail"]
    row = _rows(case)["stays_connected"]
    assert row["status"] == "unknown" and "record ends at 0.4 s" in row["detail"]
    assert status_counts(cut) == {"pass": 0, "fail": 0, "unknown": 1}


def test_a_good_plant_cut_before_its_recovery_limit_is_unknown_not_fail(tmp_path):
    ch = _recovering(0.2)  # 90 % at 0.18 s, the limit is 0.25 s
    assert _cut(tmp_path / "a", FAULT, ch, 1.5)["cases"][0]["status"] == "pass"
    case = _cut(tmp_path / "b", FAULT, ch, 0.4)["cases"][0]
    assert case["status"] == "unknown"
    assert _rows(case)["active_power_recovery"]["status"] == "unknown"


@pytest.mark.parametrize(
    "took, end, trip, check",
    [
        (0.03, 0.6, 0.5, "stays_connected"),  # trips inside the record
        (
            2.0,
            0.6,
            None,
            "active_power_recovery",
        ),  # the 0.25 s are over exactly at the cut
        (
            0.4,
            0.8,
            None,
            "active_power_recovery",
        ),  # back after 0.36 s: measured, too late
    ],
    ids=["trip", "limit-over", "late"],
)
def test_a_violation_seen_before_the_cut_stays_fail(tmp_path, took, end, trip, check):
    j = _cut(tmp_path, FAULT, _recovering(took), end, trip)
    assert j["cases"][0]["status"] == "fail"
    assert _rows(j["cases"][0])[check]["status"] == "fail"
    assert status_counts(j)["fail"] == 1


@pytest.mark.parametrize(
    "case, channels, end",
    [
        (FAULT, _recovering(0.03), 0.30),  # before the fault clears at 0.35 s
        (P_STEP, _p_step(18.0), 0.28),  # no room for the end-of-record mean
    ],
    ids=["fault", "step"],
)
def test_a_trip_in_a_record_too_short_to_judge_stays_fail(
    tmp_path, case, channels, end
):
    got = _cut(tmp_path / "a", case, channels, end, trip=0.25)["cases"][0]
    assert got["status"] == "fail"
    assert [(r["check"], r["at_s"]) for r in got["rows"]] == [
        ("stays_connected", pytest.approx(0.25))
    ]
    assert f"record ends at {end:g} s" in got["detail"]
    for name, trip in (("after", 0.5), ("never", None)):
        got = _cut(tmp_path / name, case, channels, end, trip)["cases"][0]
        assert (got["status"], got["rows"]) == ("unknown", [])
        assert f"record ends at {end:g} s" in got["detail"]


def test_a_voltage_held_past_the_cut_is_not_a_violation(tmp_path):
    """0.3 pu is allowed until the cut; only the held sample would leave the curve."""
    ch = _recovering(0.03)
    ch["v_poc_pu"] = ("pu", np.where(T < 0.2, 1.0, 0.3))
    got = _cut(tmp_path, FAULT, ch, 0.30)["cases"][0]
    assert (got["status"], got["rows"]) == ("unknown", [])


def test_a_cut_record_of_a_plant_without_a_rated_power_says_both(tmp_path):
    why = "the site has loads"
    j = _cut(tmp_path, FAULT, _recovering(0.03), 0.4, ratings=Ratings(mw_missing=why))
    (case,) = j["cases"]
    assert case["detail"].endswith(f"; {why}") and "ends at 0.4 s" in case["detail"]
    row = _rows(case)["active_power_recovery"]
    assert row["status"] == "unknown"
    assert row["detail"].endswith(why)


def test_a_recovery_limit_one_sample_past_the_cut_is_unknown(tmp_path):
    case = _cut(tmp_path, FAULT, _recovering(2.0), 0.599)["cases"][0]
    assert _rows(case)["active_power_recovery"]["status"] == "unknown"
    assert case["status"] == "unknown"


def test_a_missing_ramp_is_unknown_when_the_record_is_cut(tmp_path, monkeypatch):
    ramp = {**PROFILE["active_power_recovery"], "ramp_min_pu_per_s": 0.1}
    monkeypatch.setitem(PROFILE, "active_power_recovery", ramp)
    full = _cut(tmp_path / "a", FAULT, _recovering(9.0), 1.5)["cases"][0]
    assert _rows(full)["active_power_ramp"]["status"] == "fail"
    cut = _cut(tmp_path / "b", FAULT, _recovering(9.0), 0.4)["cases"][0]
    assert _rows(cut)["active_power_ramp"]["status"] == "unknown"


def test_reactive_current_not_reached_before_clearing_stays_fail(tmp_path):
    ch = {**_recovering(0.03), "iq_pu": ("pu", np.zeros_like(T))}
    case = _cut(tmp_path, FAULT, ch, 0.4)["cases"][0]
    assert _rows(case)["reactive_current_rise"]["status"] == "fail"
    assert case["status"] == "fail"


@pytest.mark.parametrize(
    "rate, end, rise, settling",
    [
        (18.0, 1.5, "pass", "pass"),
        (18.0, 0.35, "unknown", "unknown"),  # done, but the rest was not recorded
        (1.0, 0.35, "unknown", "unknown"),  # neither limit (0.2 s, 0.3 s) is over
        (
            1.0,
            0.42,
            "fail",
            "unknown",
        ),  # the rise limit is over, the settling limit is not
        (1.0, 0.6, "fail", "fail"),
    ],
)
def test_a_step_cut_short_fails_only_on_a_limit_that_is_over(
    tmp_path, monkeypatch, rate, end, rise, settling
):
    limits = {"rise_time_s": 0.2, "settling_time_s": 0.3}
    env = {**PROFILE["setpoint_step_response"], **limits}
    monkeypatch.setitem(PROFILE, "setpoint_step_response", env)
    rows = _rows(_cut(tmp_path, P_STEP, _p_step(rate), end)["cases"][0])
    assert (rows["rise_time"]["status"], rows["settling_time"]["status"]) == (
        rise,
        settling,
    )


@pytest.mark.parametrize("p_after", [35.0, 45.0], ids=["pass", "fail"])
def test_a_droop_read_off_a_cut_record_is_unknown(tmp_path, p_after):
    ch = _f_step_channels()
    ch["p_poc_mw"] = ("MW", np.where(T < 0.2, 50.0, p_after))
    full = _rows(_cut(tmp_path / "a", F_STEP, ch, 1.5)["cases"][0])["droop"]
    assert full["status"] == ("pass" if p_after == 35.0 else "fail")
    cut = _cut(tmp_path / "b", F_STEP, ch, 0.8)["cases"][0]
    assert _rows(cut)["droop"]["status"] == "unknown" and cut["status"] == "unknown"


@pytest.mark.parametrize(
    "end, status", [(1.5, "pass"), (1.499, "pass"), (1.498, "unknown")]
)
def test_a_record_up_to_one_step_short_keeps_its_verdict(tmp_path, end, status):
    case = _cut(tmp_path, FAULT, _recovering(0.03), end)["cases"][0]
    assert case["status"] == status
    assert case["detail"] == "" if status == "pass" else "record ends" in case["detail"]


def test_the_step_is_the_records_own(tmp_path):
    """Sampled every 10 ms the same record may stop 10 ms short, and not 20 ms."""
    for end, status in ((1.49, "pass"), (1.48, "unknown")):
        pack = _pack2(tmp_path / str(end), [FAULT])
        keep = (np.arange(T.size) % 10 == 0) & (T <= end + 1e-9)
        ch = {**_recovering(0.03), "connected": ("status", np.ones_like(T))}
        _csv(
            pack / "results" / f"{FAULT_ID}.csv",
            {k: (u, v[keep]) for k, (u, v) in ch.items()},
            T[keep],
        )
        assert judge_pack(pack, PROFILE, RATINGS)["cases"][0]["status"] == status


def test_a_hole_in_the_record_does_not_widen_its_step(tmp_path):
    """2 ms short on 1 ms steps is cut, though the mean and the longest step are over 2 ms."""
    pack = _pack2(tmp_path, [FAULT])
    keep = (T <= 0.4) | ((T >= 1.2) & (T <= 1.498 + 1e-9))
    ch = {**_recovering(0.03), "connected": ("status", np.ones_like(T))}
    _csv(
        pack / "results" / f"{FAULT_ID}.csv",
        {k: (u, v[keep]) for k, (u, v) in ch.items()},
        T[keep],
    )
    steps = np.diff(T[keep])
    assert np.median(steps) < 0.002 < np.mean(steps)
    assert judge_pack(pack, PROFILE, RATINGS)["cases"][0]["status"] == "unknown"


@pytest.mark.parametrize("samples", [0, 1])
@pytest.mark.parametrize("case", [FAULT, P_STEP, F_STEP], ids=lambda c: c.kind)
def test_a_record_without_a_step_is_unknown_by_name(tmp_path, case, samples):
    pack = _pack2(tmp_path, [case])
    channels = {**_ride_through(), "f_hz": ("Hz", np.full_like(T, 50.0))}
    _csv(
        pack / "results" / f"{case.case_id}.csv",
        {k: (u, v[:samples]) for k, (u, v) in channels.items()},
        T[:samples],
    )
    got = judge_pack(pack, PROFILE, RATINGS)["cases"][0]
    assert got["status"] == "unknown" and got["rows"] == []
    assert f"needs at least two time points, got {samples}" in got["detail"]


def test_a_ramp_measured_too_slow_in_a_cut_record_stays_fail(tmp_path, monkeypatch):
    ramp = {**PROFILE["active_power_recovery"], "ramp_min_pu_per_s": 50.0}
    monkeypatch.setitem(PROFILE, "active_power_recovery", ramp)
    case = _cut(tmp_path, FAULT, _recovering(0.2), 0.8)["cases"][0]
    row = _rows(case)["active_power_ramp"]
    assert row["measured"] is not None and row["status"] == "fail"


def test_a_trip_on_the_last_sample_of_a_short_record_is_seen(tmp_path):
    last = T[T <= 0.30 + 1e-9][-1]
    case = _cut(tmp_path, FAULT, _recovering(0.03), 0.30, trip=last)["cases"][0]
    assert case["status"] == "fail"
    assert "only the violations it shows are judged" in case["detail"]


def test_a_row_unknown_for_another_reason_keeps_it_when_cut(tmp_path):
    ch = {**_recovering(0.03), "p_poc_mw": ("MW", np.zeros_like(T))}
    row = _rows(_cut(tmp_path, FAULT, ch, 0.8)["cases"][0])["active_power_recovery"]
    assert row["status"] == "unknown"
    assert row["detail"].startswith("pre-fault active power")


@pytest.mark.parametrize("step", [1e-4, 5e-4, 1e-3, 0.01, 0.02])
def test_one_step_short_is_not_cut_whatever_the_rounding(step):
    for n in range(20, 400):
        t = np.arange(n) * step
        frame = ChannelFrame(t, {"v": np.ones(n)}, {"v": "pu"})
        assert _truncated(frame, n * step) == ""


def test_one_very_short_step_does_not_make_a_record_cut():
    t = np.sort(np.append(np.arange(100) * 0.01, 0.5 + 1e-6))
    frame = ChannelFrame(t, {"v": np.ones(t.size)}, {"v": "pu"})
    assert _truncated(frame, 1.0) == ""
    assert _truncated(frame, 1.02) != ""
