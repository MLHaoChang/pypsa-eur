# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
LG-05b: a DGS export of a campus with both a library cable (with ``r_basis``) and a harmonic filter.
The cable's TypLne rline is its R at 20 °C (``cable_r.line_r20``), not the operating R the load flow
uses; the filter's ElmShnt rows are the hand values and the same as in an export with a plain cable;
and the filter does not touch the cable's TypLne row.
"""

import copy

import pytest

from gridspine.handoff.dgs_writer import FILTER_PENDING, SHTYPE_RLC, write_dgs
from gridspine.handoff.harmonic_filter_export import FilterBranch
from gridspine.ingest.campus import build_campus
from gridspine.static import cable_r as CR
from gridspine.templates.campus_assets import load_asset_library, value
from tests.gridspine.test_campus import campus_spec, t
from tests.gridspine.test_harmonic_filter_export import read_dgs

#: The library cable CB1 takes: 20 kV Al 240, IEC 60228 R at 20 °C 0.125 ohm/km.
LIB_CABLE = "CB_20_AL240"
# Hand-written single-tuned branch at 20 kV: X_C 100, X_L 4 ohm (h_n 5), R 0.5 ohm,
# Q = 20^2 / (100 - 4) = 4.1666... Mvar.
ST = FilterBranch(
    "F1", "MV2", 20.0, "single-tuned", 20.0**2 / 96.0, 0.5, 100.0, 4.0, None, 0.0
)


def _library_cable_spec():
    s = campus_spec()
    (entry,) = [c for c in load_asset_library()["cables"] if c["id"] == LIB_CABLE]
    cb = s["campus"]["cables"]["CB1"]
    for f in ("r_ohm_per_km", "x_ohm_per_km", "c_nf_per_km", "max_i_ka"):
        cb[f] = t(value(entry[f]))
    cb["r_basis"] = entry["r_basis"]["value"]
    return s


def _export(tmp_path, spec, name, filters):
    net = build_campus(spec).net
    exp = write_dgs(net, tmp_path / f"{name}.dgs", filters=filters)
    return net, exp, read_dgs(tmp_path / f"{name}.dgs")


def _filter_rows(tables):
    return [
        r
        for r in tables.get("ElmShnt", [])
        if r["loc_name"].startswith("harmonic_filter_")
    ]


def test_the_library_cable_writes_r20_and_the_filter_rows_are_unchanged(tmp_path):
    lib = _library_cable_spec()
    plain = copy.deepcopy(lib)
    del plain["campus"]["cables"]["CB1"]["r_basis"]

    net, exp, both = _export(tmp_path, lib, "both", (ST,))
    _, _, plain_cable = _export(tmp_path, plain, "plain", (ST,))
    _, _, no_filter = _export(tmp_path, lib, "nofilter", ())

    # The cable: the load flow carries the operating R, the file the 20 °C value.
    assert CR.converted_lines(net) == ["CB1"]
    assert net.line.at[0, "r_ohm_per_km"] == pytest.approx(0.125 * 1.2821, rel=0.02)
    assert net.line.at[0, "r_ohm_per_km"] != 0.125
    (typ,) = both["TypLne"]
    assert typ["rline"] == CR.line_r20(net.line.loc[0]) == 0.125
    assert typ["rline"] == plain_cable["TypLne"][0]["rline"]
    assert (
        both["TypLne"] == no_filter["TypLne"]
    )  # the filter leaves the cable's row alone
    assert any(n.startswith("cable R (CB1)") for n in exp.notes)
    assert FILTER_PENDING in exp.notes

    # The filter: the hand values, the same as with a plain cable.
    (f,) = _filter_rows(both)
    assert (f["shtype"], f["ushnm"], f["ncapx"], f["ncapa"], f["outserv"]) == (
        SHTYPE_RLC,
        20.0,
        1,
        1,
        0,
    )
    assert (f["rrea"], f["xrea"], f["bcap"]) == (0.5, 4.0, 1e6 / 100.0)
    assert _filter_rows(both) == _filter_rows(plain_cable)
    assert _filter_rows(no_filter) == []
