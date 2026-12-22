# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The campus sizing judges every hour of the run (E9-01). Each case here fails in one hour whose MW is not among the
extremes the ranking takes, so a sizing of the chosen hours alone passes it.
"""

import pandas as pd
import pytest
import yaml

from gridspine.drivers import campus_study as cs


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
    (run / cs.CAMPUS_MANIFEST).write_text('{"period_weightings": {"2030": 10}}')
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
    names = (cs.LF_TRAFO_CSV, cs.LF_BUS_CSV, cs.LF_PCC_CSV, cs.LF_LINE_CSV, cs.REACTIVE_CSV, cs.COMPLIANCE_CSV)
    one, two = tmp_path / "one", tmp_path / "two"
    feeders(one, 9.0, 0.3)
    feeders(two, 9.0, 0.3)
    cs.size_campus(two, workers=2)
    assert [(one / n).read_bytes() for n in names] == [(two / n).read_bytes() for n in names]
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
    assert counts.loc["switchgear"].isna().all()  # judged per period, with every installed unit in
    low = feeders(tmp_path / "low", 16.0, 0.6)
    assert row(low, "campus_voltage")[["hours_judged", "hours_failing"]].tolist() == [12, 1]
