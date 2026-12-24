# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The campus sizing judges every hour of the run (E9-01). Each case here fails in one hour whose MW is not among the
extremes the ranking takes, so a sizing of the chosen hours alone passes it.
"""

import hashlib
import json
from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest
import yaml

from gridspine.drivers import campus_study as cs
from gridspine.schema.contracts import ContractError
from gridspine.static import campus_hours
from gridspine.static.campus_compliance import count_hours, require_solved
from gridspine.static.campus_invest import chosen_hours_only
from gridspine.templates.grid_codes import load_grid_code


def t(value):
    return {"value": value, "source": "assumed"}


def load(bus, p, pf):
    return {"kind": "load", "bus": bus, "p_mw": t(p), "pf": t(pf)}


def cable(a, b, km, ka):
    return {
        "from_bus": a, "to_bus": b, "length_km": t(km), "r_ohm_per_km": t(0.125), "x_ohm_per_km": t(0.11),
        "c_nf_per_km": t(300.0), "max_i_ka": t(ka),
    }  # fmt: skip


def campus(units, buses=("MV",), cables=None):
    spec = {
        "name": "H", "f_hz": 50,
        "pcc": {"bus": "PCC", "vn_kv": 110.0, "vm_pu": t(1.0), "sk_max_mva": t(2000.0), "sk_min_mva": t(2000.0),
                "rx_max": t(0.1), "rx_min": t(0.1), "p_connection_mw": t(32.0)},
        "buses": {b: {"vn_kv": 20.0} for b in buses},
        "transformers": {"TR1": {
            "hv_bus": "PCC", "lv_bus": "MV", "sn_mva": t(40.0), "vn_hv_kv": t(110.0), "vn_lv_kv": t(20.0),
            "vk_percent": t(10.0), "vkr_percent": t(0.5), "pfe_kw": t(20.0), "i0_percent": t(0.1)}},
        "units": units,
    }  # fmt: skip
    if cables:
        spec["cables"] = cables
    return {"campus": spec}


def prepared(run, spec, load_mw):
    """A ranked run with the ``load_mw`` = ``{unit: [MW per hour]}``."""
    run.mkdir(parents=True, exist_ok=True)
    (run / cs.CAMPUS_YAML).write_text(yaml.safe_dump(spec, sort_keys=False))
    # it has no links, so none that may be one connection
    project = run.parent / "project.nc"
    if not project.is_file():
        n = pypsa.Network()
        hours = max(map(len, load_mw.values()))
        n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
        n.export_to_netcdf(project)
    manifest = {
        "period_weightings": {"2030": 10},
        "network_path": str(project),
        "network_sha256": hashlib.sha256(project.read_bytes()).hexdigest(),
    }
    (run / cs.CAMPUS_MANIFEST).write_text(json.dumps(manifest))
    h = pd.DataFrame(
        [
            {"unit_id": u, "period": 2030, "hour": i, "p_mw": -float(p), "status": 1}
            for u, s in load_mw.items()
            for i, p in enumerate(s)
        ]
    )
    h.to_csv(run / cs.HOURLY_CSV, index=False)
    pcc = (-h.groupby(["period", "hour"])["p_mw"].sum()).rename("import_mw")
    pcc.reset_index().assign(weight=1.0).to_csv(run / cs.PCC_CSV, index=False)
    return cs.rank_campus(run)["hour"].tolist()


def motors(run):
    """Motors at 0.85 beside an electrolyser at 1.0: 30 MW with 10 MW of motors, and 28 MW of motors alone in hour 7."""
    units = {"MOTORS": load("MV", 30.0, 0.85), "ELY": load("MV", 20.0, 1.0)}
    chosen = prepared(
        run,
        campus(units),
        {
            "MOTORS": [10, 10.1, 10.2, 5, 5, 5, 5, 28, 5, 5, 5, 5],
            "ELY": [20, 20, 20, 5, 5, 5, 5, 0, 5, 5, 5, 5],
        },
    )
    assert 7 not in chosen
    return cs.size_campus(run)


def feeders(run, km, ka):
    """Feeder B peaks at 12 MW in hour 6, while the site as a whole is low."""
    spec = campus(
        {"PLANT_A": load("FA", 24.0, 0.95), "PLANT_B": load("FB", 12.0, 0.9)},
        ("MV", "FA", "FB"),
        {"CA": cable("MV", "FA", 1.0, 0.8), "CB": cable("MV", "FB", km, ka)},
    )
    chosen = prepared(
        run,
        spec,
        {
            "PLANT_A": [22, 22.5, 23, 15, 15, 15, 4, 15, 15, 15, 15, 15],
            "PLANT_B": [4, 4, 4, 4, 4, 4, 12, 4, 4, 4, 4, 4],
        },
    )
    assert 6 not in chosen
    return cs.size_campus(run)


def row(out, check):
    return out["compliance"].set_index("check").loc[check]


def test_the_transformer_takes_the_hour_of_the_highest_mva(tmp_path):
    """28 MW at 0.85 is 32.9 MVA at the load, more with the transformer's own Mvar, and more than 40 with the margin."""
    sizing = motors(tmp_path / "run")["transformers"].iloc[0]
    assert sizing["worst_hour"] == 7 and not sizing["adequate"]
    assert sizing["max_s_intact_mva"] > 28.0 / 0.85
    assert sizing["recommended_unit_mva"] == 50.0


def test_the_compensation_takes_the_hour_of_the_highest_mvar(tmp_path):
    """The motors draw 28 tan(acos 0.85) = 17.4 Mvar, more than the band, and the transformer adds its own."""
    out = motors(tmp_path / "run")
    need = out["compensation"].set_index("direction").loc["capacitive"]
    assert need["worst_hour"] == 7 and need["required_mvar"] > 0
    reactive = row(out, "pcc_reactive")
    assert reactive["status_as_is"] == "fail" and reactive["worst_hour"] == 7
    assert reactive["value"] == pytest.approx(20.4, abs=0.1)


def test_the_cable_takes_the_hour_of_its_own_highest_current(tmp_path):
    """12 MW at 0.9 and 20 kV is 0.385 kA before the voltage drop, on a cable for 0.3 kA."""
    run = tmp_path / "run"
    feeders(run, 9.0, 0.3)
    cb = cs.rate_campus(run)["cables"].set_index("cable").loc["CB"]
    assert cb["design_i_ka"] > 0.385 and "hour 6" in cb["design_case"]
    assert cb["flag"] and "below" in cb["flag"]


def test_the_voltage_takes_the_hour_of_the_lowest_voltage(tmp_path):
    voltage = row(feeders(tmp_path / "run", 16.0, 0.6), "campus_voltage")
    assert voltage["status_as_is"] == "fail" and voltage["worst_hour"] == 6
    assert voltage["value"] == pytest.approx(0.881, abs=0.001)


def test_the_result_is_the_same_on_two_processes(tmp_path):
    names = (cs.LF_TRAFO_CSV, cs.LF_BUS_CSV, cs.LF_PCC_CSV, cs.LF_LINE_CSV, cs.REACTIVE_CSV, cs.COMPLIANCE_CSV,
             cs.STUDY_HOURS_CSV, cs.HOURS_JSON, cs.SIZING_TRAFO_CSV, cs.SIZING_COMP_CSV)  # fmt: skip
    one, two = tmp_path / "one", tmp_path / "two"
    feeders(one, 9.0, 0.3)
    feeders(two, 9.0, 0.3)
    cs.size_campus(two, workers=2)
    assert [(one / n).read_bytes() for n in names] == [
        (two / n).read_bytes() for n in names
    ]
    assert len(pd.read_csv(one / cs.LF_PCC_CSV).query("case == 'intact'")) == 12


def test_a_stop_ends_the_sizing_with_nothing_written(tmp_path):
    from gridspine.static.parallel import Stopped

    run = tmp_path / "run"
    motors(run)
    (run / cs.COMPLIANCE_CSV).unlink()
    asked = iter([False, False, True])
    with pytest.raises(Stopped):
        cs.size_campus(run, should_stop=lambda: next(asked))
    assert not (run / cs.COMPLIANCE_CSV).exists()


def test_each_row_says_how_many_hours_were_judged_and_how_many_fail(tmp_path):
    table = motors(tmp_path / "run")["compliance"].set_index("check")
    counts = table[["hours_judged", "hours_failing"]].astype("Float64")
    assert counts.loc["pcc_reactive"].tolist() == [12, 1]
    assert counts.loc["pcc_voltage"].tolist() == [12, 0]
    assert counts.loc["transformer_loading"].tolist() == [12, 0]
    assert (
        counts.loc["switchgear"].isna().all()
    )  # judged per period, with every installed unit in
    low = feeders(tmp_path / "low", 16.0, 0.6)
    assert row(low, "campus_voltage")[["hours_judged", "hours_failing"]].tolist() == [
        12,
        1,
    ]


def test_the_hours_are_counted_as_they_are_done(tmp_path):
    run, said = tmp_path / "run", []
    motors(run)
    cs.size_campus(run, progress=lambda *at: said.append(at))
    # hours 3, 4, 5, 6 and 8 to 11 are alike, and so run once
    assert said == [(i, 5) for i in range(1, 6)]


def test_the_steps_after_the_sizing_get_the_worst_hours_too(tmp_path):
    run = tmp_path / "run"
    feeders(run, 16.0, 0.6)
    study = cs.study_hours(run).set_index("hour")
    assert set(cs.selected_hours(run)["hour"]) == set(study.index[study["ranked"]])
    assert not study.at[6, "ranked"]
    assert {"lowest voltage", "largest cable current"} <= set(study.at[6, "reasons"])
    cs.rank_campus(run)  # a new ranking takes the old sizing's hours away
    assert set(cs.study_hours(run)["hour"]) == set(cs.selected_hours(run)["hour"])


def _limit(**values):
    return {"clause": "c", "source": "code", **values}


@pytest.mark.parametrize(
    "check, limits",
    [
        (
            "pcc_power_factor",
            {
                "pf_min_lagging": _limit(value=0.92),
                "pf_min_leading": _limit(value=0.92),
            },
        ),
        # a band that is narrow at a fifth of the power and wide at both ends
        (
            "pcc_q_band",
            {
                "q_capability_pq": _limit(
                    points=[[0.0, -0.6, 0.6], [0.22, -0.08, 0.08], [1.1, -0.6, 0.6]]
                )
            },
        ),
    ],
)
def test_the_investment_judges_the_worst_hour_of_a_check_that_weighs_q_against_p(
    tmp_path, check, limits
):
    """Motors at 0.7 alone in hour 7: the lowest power factor, but neither the lowest MW nor the highest Mvar."""
    run, codes = tmp_path / "run", tmp_path / "codes"
    codes.mkdir()
    code = {**load_grid_code("generic_assumed", raw=True), "title": "Weighs", **limits}
    (codes / "weighs.yaml").write_text(yaml.safe_dump(code))
    units = {"MOTORS": load("MV", 10.0, 0.7), "ELY": load("MV", 20.0, 1.0)}
    mw = {
        "MOTORS": [8, 8.1, 8.2, 1, 5, 5, 5, 7, 5, 5, 5, 5],
        "ELY": [20, 20, 20, 3, 15, 15, 15, 0, 15, 15, 15, 15],
    }
    assert 7 not in prepared(run, campus(units), mw)
    sized = cs.size_campus(run, profile="weighs", profile_dirs=[codes])
    assert row(sized, check)[["status_as_is", "worst_hour"]].tolist() == ["fail", 7]
    assert (2030, 7) in sized["compliance"].attrs["worst"][check]
    study = cs.study_hours(run).set_index("hour")
    assert any(r.startswith("worst ") for r in study.at[7, "reasons"])
    table = cs.invest_campus(run, profile="weighs", profile_dirs=[codes])["compliance"]
    after = table.set_index("check").loc[check]
    assert after[["status_as_is", "worst_hour"]].tolist() == ["fail", 7]
    assert after["value"] == pytest.approx(row(sized, check)["value"])


def test_the_balance_of_a_harmonic_filter_covers_the_worst_hour(tmp_path):
    run = tmp_path / "run"
    need = motors(run)["compensation"].set_index("direction")["required_mvar"]
    found = cs._filter_balance(
        run, load_grid_code(cs.DEFAULT_PROFILE), cs.load_run_campus(run), "MV", 0.0
    )
    assert found["q_cap_without_mvar"] == pytest.approx(need["capacitive"], abs=1e-3)
    assert need["capacitive"] > 4


def test_every_worst_hour_a_verdict_or_a_size_names_is_studied_further(tmp_path):
    out = motors(tmp_path / "run")
    out["compliance"].attrs["worst"] = {"pcc_power_factor": [(2030, 4)]}
    out["transformers"].loc[0, ["worst_period", "worst_hour"]] = 2030, 5
    named = campus_hours.named_hours(
        out["compliance"], out["transformers"], out["compensation"]
    )
    assert named["pcc_power_factor"] == [(2030, 4)]
    assert named["transformer size"] == [(2030, 5)]
    assert named["compensation size"] == named["pcc_reactive"] == [(2030, 7)]
    assert "switchgear" not in named  # it has a period and no hour
    empty = frame(["converged", "q0_mvar", "q_comp_mvar", "case"])
    worst = campus_hours.worst_hours([], [], [], [], empty, empty, named)
    assert {(2030, 4), (2030, 5), (2030, 7)} <= set(worst)
    assert worst[(2030, 4)] == ["worst pcc power factor"]


def test_the_sizing_hands_every_table_that_names_an_hour_on(tmp_path, monkeypatch):
    seen, real = [], campus_hours.named_hours
    monkeypatch.setattr(
        campus_hours, "named_hours", lambda *a: seen.append(a) or real(*a)
    )
    out = motors(tmp_path / "run")
    ((compliance, sizing, compensation),) = seen
    assert set(compliance["check"]) == set(out["compliance"]["check"])
    assert sizing["worst_hour"].equals(out["transformers"]["worst_hour"])
    assert compensation["worst_hour"].equals(out["compensation"]["worst_hour"])
    assert len(sizing) and len(compensation)


def test_the_worst_hour_is_taken_per_period_and_direction():
    from gridspine.static.campus_compliance import _Hour, _worst_per_period

    hours = [
        _Hour(1, 0, 9.0, 3.0, 1.0),
        _Hour(1, 1, 9.0, 4.0, 0.0),
        _Hour(1, 2, 9.0, -1.0, -2.0),
        _Hour(2, 0, 9.0, 1.0, 1.0),
    ]
    worst = _worst_per_period(
        hours,
        lambda group, q: [
            max((abs(getattr(h, q)), h.period, h.hour) for h in group)[1:]
        ],
    )
    # as is: hours 1 and 2 of the first period, one per direction; with measures hours 0 and 2
    assert worst == [(1, 0), (1, 1), (1, 2), (2, 0)]


def frame(columns, *rows):
    return pd.DataFrame(rows, columns=["period", "hour", *columns])


def test_the_worst_hours_have_both_ends_and_an_unsolved_hour_of_each_case():
    found = campus_hours.worst_hours(
        bus=frame(["case", "bus", "vm_pu"], (1, 0, "intact", "A", 0.95), (1, 1, "intact", "A", 1.05),
                  (1, 2, "intact", "A", 1.0), (2, 0, "intact", "A", 1.0)),
        trafo=frame(["case", "trafo", "loading_pct"], (1, 3, "intact", "T", 90.0), (1, 4, "N-1:X", "T", 120.0),
                    (1, 5, "intact", "T", 80.0)),
        line=frame(["case", "cable", "i_ka"], (1, 6, "intact", "C", 0.3), (1, 7, "intact", "C", 0.2)),
        series_cap=frame(["case", "series_cap", "i_ka"], (1, 8, "intact", "S", 0.3), (1, 7, "intact", "S", 0.2)),
        reactive=frame(["converged", "q0_mvar", "q_comp_mvar"], (1, 9, True, 5.0, 0.0), (1, 10, True, -5.0, 0.0),
                       (1, 11, True, 0.0, 2.0), (1, 12, True, 0.0, -2.0), (1, 13, False, float("nan"), 0.0)),
        pcc=frame(["case", "converged"], (1, 14, "intact", False), (1, 15, "intact", False),
                  (1, 15, "N-1:X", False), (1, 16, "N-1:X", False), (1, 17, "intact", True)),
    )  # fmt: skip
    # not hours 2, 5, 7, 16 and 17: no end of anything, or a case an earlier hour stands for
    assert [h for p, h in found if p == 1] == [
        0,
        1,
        3,
        4,
        6,
        8,
        9,
        10,
        11,
        12,
        13,
        14,
        15,
    ]
    assert found[(2, 0)] == ["lowest voltage", "highest voltage"]


def test_the_tables_leave_rows_out_and_say_how_many(tmp_path, monkeypatch):
    """Eight hours fail by voltage and one failing hour is kept beside the hours studied further."""
    monkeypatch.setattr(campus_hours, "KEPT_FAILING", 1)
    run = tmp_path / "run"
    units = {"PLANT_A": load("MV", 1.0, 1.0), "PLANT_B": load("FB", 12.0, 0.9)}
    prepared(run, campus(units, ("MV", "FB"), {"CB": cable("MV", "FB", 16.0, 0.6)}),
             {"PLANT_A": [0.0] * 20, "PLANT_B": [1.0] * 12 + [12.0 - i / 100 for i in range(8)]})  # fmt: skip
    out = cs.size_campus(run)
    assert row(out, "campus_voltage")[["hours_judged", "hours_failing"]].tolist() == [
        20,
        8,
    ]
    said = json.loads((run / cs.HOURS_JSON).read_text())
    bus = pd.read_csv(run / cs.LF_BUS_CSV)
    site = set(bus.loc[bus["bus"] == "FB", "hour"])
    assert set(cs.study_hours(run)["hour"]) <= site and len(site) < 20
    assert (
        said["failing_hours_left_out"]["campus_voltage"]
        == len(set(range(12, 20)) - site)
        > 0
    )
    study = pd.read_csv(run / cs.STUDY_HOURS_CSV)
    kept = pd.read_csv(run / cs.LF_TRAFO_CSV)[["period", "hour"]].drop_duplicates()
    assert (said["ranked"], said["studied_further"]) == (study["ranked"].sum(), len(study))  # fmt: skip
    assert said["rows_kept_of_hours"] == len(kept)
    assert said["hours_per_period"] == {"2030": 20} and said["rows"][cs.LF_BUS_CSV] == {"written": len(bus), "left_out": 2 * (20 - len(site))}  # fmt: skip
    # the connection point's voltage is there at every hour, for the voltage-stability screen
    assert bus.loc[bus["bus"] == "PCC", "hour"].tolist() == list(range(20))


def unsolved_in_hour_7(run):
    """Hour 7 draws 20 MW at a power factor of 0.05, which no transformer of the site carries: no solution."""
    units = {"FURNACE": load("MV", 20.0, 0.05), "ELY": load("MV", 30.0, 1.0)}
    chosen = prepared(run, campus(units), {"FURNACE": [0.0] * 7 + [20.0] + [0.0] * 4, "ELY": [30, 29, 28] + [5] * 4 + [0] + [6] * 4})  # fmt: skip
    assert 7 not in chosen
    return cs.size_campus(run)


def test_an_unsolved_hour_nobody_chose_is_counted_and_never_passed_by_the_investment(
    tmp_path,
):
    run = tmp_path / "run"
    voltage = row(unsolved_in_hour_7(run), "campus_voltage")
    assert voltage["status_as_is"] == "unknown" and voltage["hours_unsolved"] == 1
    said = json.loads((run / cs.HOURS_JSON).read_text())
    assert (said["hours_total"], said["hours_judged"]) == (12, 11)
    assert (
        "no load-flow solution"
        in cs.study_hours(run).set_index("hour").at[7, "reasons"]
    )
    table = cs.invest_campus(run)["compliance"].set_index("check")
    for check in ("campus_voltage", "transformer_loading", "pcc_reactive"):
        assert (
            "pass"
            not in table.loc[check, ["status_as_is", "status_with_measures"]].tolist()
        )


def test_the_investment_judges_every_hour_of_the_run(tmp_path):
    run = tmp_path / "run"
    motors(run)
    table = cs.invest_campus(run)["compliance"].set_index("check")
    assert len(cs.study_hours(run)) < 12
    for check in (
        "pcc_voltage",
        "campus_voltage",
        "pcc_reactive",
        "transformer_loading",
    ):
        assert "chosen hours only" not in table.at[check, "detail_with_measures"]
        assert table.at[check, "hours_judged_with_measures"] == 12


def test_an_hour_without_a_reading_withdraws_the_pass(tmp_path):
    from tests.gridspine.test_campus_compliance import inputs, solved

    given = inputs(**solved())
    hours = [(2030, 1), (2030, 2)]
    assert set(cs.campus_compliance(**given, hours=hours)["status_as_is"]) == {"pass"}
    table = cs.campus_compliance(**given, hours=[*hours, (2030, 3)]).set_index("check")
    for check in (
        "pcc_reactive",
        "pcc_voltage",
        "campus_voltage",
        "transformer_loading",
    ):
        assert (
            table.loc[check, ["status_as_is", "status_with_measures"]].tolist()
            == ["unknown"] * 2
        )
        assert table.at[check, "detail"].endswith("Not judged in 1 hour of 3.")


def test_a_failure_names_its_hour_and_writes_nothing(tmp_path, monkeypatch):
    run = tmp_path / "run"
    motors(run)
    before = {p.name: p.read_bytes() for p in run.iterdir()}
    real = cs.solve_cases

    def broken(campus, rows, **kw):
        if (rows["hour"] == 7).any():
            raise ValueError("a broken table")
        return real(campus, rows, **kw)

    monkeypatch.setattr(cs, "solve_cases", broken)
    with pytest.raises(
        ContractError, match="period 2030 hour 7 failed: a broken table"
    ):
        cs.size_campus(run)
    assert {p.name: p.read_bytes() for p in run.iterdir()} == before


@pytest.mark.parametrize(
    "motors_mw, status, ely_mw, solved",
    [
        (4.0, 1, 0.0, 6),
        (4.0000001, 1, 0.0, 7),
        (0.0, 1, 4.0, 7),
        (4.0, 1, 0.0000001, 7),
        (0.0, 0, 0.0, 7),
    ],
    ids=["alike", "p_mw", "unit_id", "p_mw of the other", "status"],
)
def test_hours_that_differ_in_anything_are_solved_each(
    tmp_path, motors_mw, status, ely_mw, solved
):
    """An hour is its units, their MW and whether each is in service: whatever differs from hour 3, hour 4 is solved."""
    run, said = tmp_path / "run", []
    motors(run)
    hourly = pd.read_csv(run / cs.HOURLY_CSV)
    assert list(hourly.columns) == ["unit_id", "period", "hour", "p_mw", "status"]
    of = hourly["unit_id"] == "MOTORS"
    hourly.loc[of & (hourly["hour"] == 3), "p_mw"] = -4.0
    hourly.loc[~of & (hourly["hour"] == 3), "p_mw"] = 0.0
    hourly.loc[of & (hourly["hour"] == 4), ["p_mw", "status"]] = [-motors_mw, status]
    hourly.loc[~of & (hourly["hour"] == 4), "p_mw"] = 0.0 - ely_mw
    hourly.to_csv(run / cs.HOURLY_CSV, index=False)
    cs.size_campus(run, progress=lambda *at: said.append(at))
    assert said[-1] == (solved, solved)


def test_the_worst_hours_name_the_intact_and_the_outage_peak_and_pass_over_a_bus_without_voltage():
    """Hour 1 is the intact peak, hour 2 the one in an outage; the bus DEAD has no voltage in any hour."""
    at = {"period": 2030, "converged": True}
    trafo = pd.DataFrame(
        [{**at, "hour": h, "case": c, "trafo": "T1", "loading_pct": x}
         for h, c, x in ((0, "intact", 50.0), (1, "intact", 60.0), (2, "intact", 40.0),
                         (0, "N-1:T1", 80.0), (1, "N-1:T1", 70.0), (2, "N-1:T1", 90.0))])  # fmt: skip
    bus = pd.DataFrame([{**at, "hour": h, "case": "intact", "bus": b, "vm_pu": v}
                        for h in range(3) for b, v in (("MV", 1.0), ("DEAD", float("nan")))])  # fmt: skip
    q = pd.DataFrame(
        [{**at, "hour": h, "q0_mvar": 1.0, "q_comp_mvar": 0.0} for h in range(3)]
    )
    pcc = pd.DataFrame([{**at, "hour": h, "case": "intact"} for h in range(3)])
    none = pd.DataFrame()
    found = campus_hours.worst_hours(bus, trafo, none, none, q, pcc)
    assert found[(2030, 1)] == ["largest transformer loading"]
    assert found[(2030, 2)] == ["largest transformer loading in an outage"]
    dead = campus_hours.worst_hours(bus[bus["bus"] == "DEAD"], none, none, none, q, pcc)
    assert not [why for whys in dead.values() for why in whys if "voltage" in why]


@pytest.mark.parametrize("n, more", [(5, False), (6, True)])
def test_a_study_without_any_solution_names_five_hours(n, more):
    pcc = pd.DataFrame(
        {"period": 2030, "hour": range(n), "case": "intact", "converged": False}
    )
    with pytest.raises(ContractError, match="no hour has a load-flow solution") as said:
        require_solved(pcc)
    assert "hour 4" in str(said.value) and "hour 5" not in str(said.value)
    assert ("and 1 more" in str(said.value)) is more
    assert ("more" in str(said.value)) is more


def test_the_power_factor_row_leaves_hours_out_by_its_own_rule():
    """The other rows withdraw their pass for an hour that nothing accounts for; the power factor names its own."""
    none = SimpleNamespace(of=lambda check: ((), ()))
    for check, status in (("pcc_reactive", "unknown"), ("pcc_power_factor", "pass")):
        row = {"check": check, "status_as_is": "pass", "status_with_measures": "pass", "detail": "",
               "_hours": ({(2030, 0)}, set())}  # fmt: skip
        assert count_hours(row, none, [(2030, 0), (2030, 1)])["status_as_is"] == status


def test_an_hour_without_supply_is_not_counted_as_not_judged():
    """``_not_supplied`` names it; any other hour without a reading takes the pass away."""
    none = SimpleNamespace(of=lambda check: ([], None))
    hours = [(2030, 0), (2030, 1)]
    for cut, status in ((frozenset({(2030, 1)}), "pass"), (frozenset(), "unknown")):
        row = {
            "check": "campus_voltage",
            "status_as_is": "pass",
            "status_with_measures": "pass",
            "detail": "",
            "_hours": ({(2030, 0)}, set()),
        }
        assert count_hours(row, none, hours, cut)["status_as_is"] == status


def test_the_check_at_other_power_factors_gets_the_worst_hours_too(
    tmp_path, monkeypatch
):
    run = tmp_path / "run"
    motors(run)
    got = {}

    def cases(spec, hourly, metrics, selection, *args, **more):
        got["hours"] = set(selection["hour"])
        raise ContractError("far enough")

    monkeypatch.setattr(cs, "load_pf_cases", cases)
    with pytest.raises(ContractError, match="far enough"):
        cs.load_pf_campus(run)
    assert got["hours"] == set(cs.study_hours(run)["hour"]) >= {7}


@pytest.mark.parametrize(
    "n, hours_of_run, words",
    [(3, 12, "Judged at the chosen hours only, 3 of 12."), (12, 12, ""), (3, None, "")],
)
def test_a_step_that_judged_every_hour_says_nothing_about_chosen_ones(
    n, hours_of_run, words
):
    assert chosen_hours_only(n, hours_of_run) == words


@pytest.mark.parametrize("step", [cs.island_static_campus, cs.island_frequency_campus])
def test_an_island_step_says_that_it_judged_the_chosen_hours_only(tmp_path, step):
    from tests.gridspine.test_campus_freq_tie_open import empty_battery_run

    run = empty_battery_run(tmp_path / "run", None)
    hours = pd.read_csv(run / cs.PCC_CSV)
    assert step(run)["hours_note"] == "Judged at the chosen hours only, 2 of 3."
    more = [hours.iloc[[0]].assign(hour=h) for h in (3, 4)]
    pd.concat([hours, *more]).to_csv(run / cs.PCC_CSV, index=False)
    assert step(run)["hours_note"] == "Judged at the chosen hours only, 2 of 5."


def _dies(context, at):
    import os

    if at[1] == 7:
        os._exit(1)
    return _SIZE_HOUR(context, at)


_SIZE_HOUR = cs._size_hour


def test_a_process_that_dies_is_named_and_leaves_the_earlier_result(
    tmp_path, monkeypatch, caplog
):
    run = tmp_path / "run"
    motors(run)
    before = {p.name: p.read_bytes() for p in run.iterdir() if p.is_file()}
    monkeypatch.setattr(cs, "_size_hour", _dies)
    with pytest.raises(
        ContractError,
        match=r"^The load flow stopped after \d+ of \d+ hours, .*Any earlier results are kept.*run the study again\.$",
    ):
        cs.size_campus(run, workers=2)
    assert "GRIDSPINE_WORKERS=1" in caplog.text
    assert {p.name: p.read_bytes() for p in run.iterdir() if p.is_file()} == before
