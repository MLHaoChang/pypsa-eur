# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""GC-08d (GK A2 S4): a series row the scan turned ``check`` for a torsional mode outside its band reads
undecided on the card through the shared ``subsync_judged``, and the card's reason carries the engine's note."""

from __future__ import annotations

import pandapower as pp

from services.adequacy import grid_readiness as G
from tests.test_grid_readiness_ssti import _card, _sub_meta, _write

SAID = (
    "torsional mode(s) G2 3 Hz not judged by the scan: it covers 5-45 Hz only, "
    "so a series resonance whose complement lies at such a mode is not resolved"
)


def _study():
    from gridspine.static import subsync_scan as ss

    net = pp.create_empty_network(sn_mva=100, f_hz=50)
    b0, b1, b2 = (pp.create_bus(net, vn_kv=110.0) for _ in range(3))
    pp.create_ext_grid(
        net, b0, s_sc_max_mva=1210.0, s_sc_min_mva=1210.0, rx_max=0.0, rx_min=0.0
    )
    pp.create_line_from_parameters(
        net,
        b0,
        b1,
        length_km=1.0,
        r_ohm_per_km=0.5,
        x_ohm_per_km=40.0,
        c_nf_per_km=0.0,
        max_i_ka=1.0,
    )
    # G1's 14 Hz mode alone would clear (margin 0.645 Hz > 0.5 Hz); G2's 3 Hz mode lies outside the band
    return ss.subsync_scan(
        net,
        b2,
        {"max": (1210.0, 0.0)},
        series_caps=[(b1, b2, 25.0)],
        torsional_modes={"G1": [14.0], "G2": [3.0]},
        clearance_hz=0.5,
    )


def test_an_out_of_band_check_row_is_not_judged_and_the_card_gives_its_note(tmp_path):
    from gridspine.static import subsync_scan as ss

    study = _study()
    series = study.resonance[study.resonance["kind"] == ss.SERIES]
    assert list(series["verdict"]) == ["check"]
    assert not G.subsync_judged(series).any()
    meta = dict(_sub_meta("check", clearance=0.5), notes=study.notes)
    _write(tmp_path, subsync=meta, resonance=study.resonance.to_dict("records"))
    row = _card(tmp_path)[0]["subsync_series_resonance"]
    assert row["verdict"] == "unknown" and row["project_value"] is None
    assert f"{SAID[0].upper()}{SAID[1:]}" in row["note"]


def test_the_pack_lists_the_out_of_band_check_row_unjudged_with_the_cards_reason(
    tmp_path, monkeypatch
):
    """GK A2 nit on #2300: the pack reads the same row through ``subsync_judged``: listed, not judged, and
    its caption is the card's note, which carries the out-of-band note."""
    from tests.test_grid_compliance_ssti_source import _pack, _project, _saved

    study = _study()
    meta = dict(_sub_meta("check", clearance=0.5), notes=study.notes)
    _write(tmp_path, subsync=meta, resonance=study.resonance.to_dict("records"))
    rows, _ = _card(tmp_path)
    _, t = _pack(_project(monkeypatch, tmp_path))
    table = t["subsync_series_resonance"]
    assert len(table.rows) == 1 and table.rows[0][6] == "not judged"
    assert table.caption == _saved(rows["subsync_series_resonance"]["note"])
    assert f"{SAID[0].upper()}{SAID[1:]}" in table.caption
