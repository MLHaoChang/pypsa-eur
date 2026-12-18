# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
GC-01f slice 4: a series capacitor in the PSS/E sequence data (.seq).

Each capacitor and its bypass breaker are ZERO SEQ. NON-TRANSFORMER BRANCH
records on the RAW's (I, J, CKT): the capacitor Z0 = Z1 (a passive series
element, one per phase), the bypass the RAW's zero-impedance tie.

The campus (``cap_spec``): PCC=1, MV1=2, MV2=3, MV1C=4; net sn_mva 1 MVA, so
a capacitor's pu is rebased by 100 to SBASE; Z base at 20 kV on 100 MVA is
4 ohm, so Xc 0.1 ohm is -0.025 pu.
"""

import copy

import pytest

from gridspine.handoff.raw_writer import BYPASS_X_PU, SBASE_MVA, write_raw
from gridspine.handoff.seq_writer import write_seq
from gridspine.ingest.campus import build_campus
from gridspine.ingest.psse_raw_parse import read_raw
from gridspine.schema.contracts import ContractError
from gridspine.static import island_sc_seq as SEQ
from gridspine.static import series_caps as SC
from tests.gridspine.test_campus import t
from tests.gridspine.test_campus_series_capacitors import cap_spec
from tests.gridspine.test_seq_writer import _read

BRANCH = "ZERO SEQ. NON-TRANSFORMER BRANCH"


def _campus(*extra_caps, cable=None):
    """
    ``cap_spec`` (SC1 MV1 -> MV1C, Xc 0.1 ohm, protection none) plus
    ``extra_caps`` ``(name, from, to, xc_ohm)`` and a ``cable`` ``(from, to)``
    beside CB1's data.
    """
    spec = cap_spec(protection="none")
    c = spec["campus"]
    for name, a, b, xc in extra_caps:
        c["series_capacitors"][name] = {
            "from_bus": a,
            "to_bus": b,
            "xc_ohm": t(xc, "datasheet"),
            "protection": "none",
        }
    if cable:
        c["cables"]["CB2"] = dict(
            c["cables"]["CB1"], from_bus=cable[0], to_bus=cable[1]
        )
    return build_campus(spec)


def _seq(campus, tmp_path, version=35):
    write_seq(campus, tmp_path / "c.seq", version=version)
    return _read(tmp_path / "c.seq")[BRANCH]


def _ids(records):
    return [(int(r[0]), int(r[1]), r[2]) for r in records]


def _raw_ids(campus, tmp_path, version):
    write_raw(campus.net, tmp_path / "c.raw", version=version)
    br = read_raw(tmp_path / "c.raw").tables["branch"]
    return [
        (int(i), int(j), str(c).strip()) for i, j, c in zip(br["I"], br["J"], br["CKT"])
    ]


# --- T1, T5: the RAW's identities --------------------------------------------


@pytest.mark.parametrize("version", [33, 35])
def test_every_capacitor_and_bypass_record_carries_the_raws_circuit(tmp_path, version):
    campus = _campus(("SC2", "MV1C", "MV2", 0.2))  # beside CB1 (MV1C -> MV2)
    got = _ids(_seq(campus, tmp_path, version))
    # CB1, then SC1 and SC2, then their bypasses on the next CKT of each pair
    assert got == [(4, 3, "1"), (2, 4, "1"), (4, 3, "2"), (2, 4, "2"), (4, 3, "3")]
    assert got == _raw_ids(campus, tmp_path, version)


@pytest.mark.parametrize("version", [33, 35])
def test_two_capacitors_and_a_line_on_one_pair_take_distinct_circuits(
    tmp_path, version
):
    campus = _campus(("SC2", "MV1", "MV1C", 0.2), cable=("MV1", "MV1C"))
    got = _ids(_seq(campus, tmp_path, version))
    assert got == [
        (4, 3, "1"),
        (2, 4, "1"),
        (2, 4, "2"),
        (2, 4, "3"),
        (2, 4, "4"),
        (2, 4, "5"),
    ]
    assert got == _raw_ids(campus, tmp_path, version)


# --- T2: the capacitor record ------------------------------------------------


@pytest.mark.parametrize("version", [33, 35])
def test_the_capacitor_record_is_its_impedance_rebased_to_sbase(tmp_path, version):
    campus = _campus(("SC2", "MV1C", "MV2", 0.0123456789))
    campus.net.impedance.loc[0, ["rft_pu", "rtf_pu"]] = 0.00002  # on 1 MVA
    assert float(campus.net.sn_mva) == 1.0 != SBASE_MVA
    _, sc1, sc2, _, _ = _seq(campus, tmp_path, version)
    # R 0.00002 pu on 1 MVA is 0.002 on 100; Xc 0.1 ohm / 4 ohm = -0.025 pu
    assert sc1 == ["2", "4", "1", "0.0020000000", "-0.0250000000"] + ["0"] * 7
    # 0.0123456789 / 4 = 0.003086419725: ten decimals, not six significant digits
    assert sc2 == ["4", "3", "2", "0.0000000000", "-0.0030864197"] + ["0"] * 7


# --- T3: the bypass is under THRSHZ ------------------------------------------


@pytest.mark.parametrize("version", [33, 35])
def test_the_bypass_is_a_zero_impedance_tie_under_the_raws_thrshz(tmp_path, version):
    campus = _campus()
    write_raw(campus.net, tmp_path / "c.raw", version=version)
    text = (tmp_path / "c.raw").read_text()
    if version >= 35:
        thrshz = float(text.split("THRSHZ=")[1].split(",")[0])
    else:  # v33 writes no GENERAL record: PSS/E's default
        thrshz = 1e-4
    byp = _seq(campus, tmp_path, version)[-1]
    assert byp == ["2", "4", "2", "0.0", "1.0000E-08"] + ["0"] * 7
    assert float(byp[3]) == 0.0 and 0.0 < float(byp[4]) == BYPASS_X_PU < thrshz


# --- T4: the same admittance the sequence networks use -----------------------


def test_the_written_zero_sequence_is_the_sequence_networks_capacitor(tmp_path):
    campus = _campus()
    campus.net.impedance.loc[0, ["rft_pu", "rtf_pu"]] = 0.00002
    cap = _seq(campus, tmp_path)[1]
    # pu on SBASE back to pu on the net's sn_mva, the sequence networks' base
    z = complex(float(cap[3]), float(cap[4])) * float(campus.net.sn_mva) / SBASE_MVA
    (br,) = [
        b
        for b in SEQ.sequence_net(campus, {}, island=False).branches
        if b.name == "SC1"
    ]
    assert br.kind == "series_cap"
    assert 1.0 / z == pytest.approx(br.y0, rel=1e-9)
    assert z.imag < 0


# --- T6: dead capacitors are still written -----------------------------------


@pytest.mark.parametrize("state", ["bypassed", "out of service"])
def test_a_bypassed_or_dead_capacitor_is_still_written(tmp_path, state):
    campus = _campus()
    live = _seq(campus, tmp_path)
    dead = copy.deepcopy(campus)
    if state == "bypassed":
        SC.bypass(dead.net, 0)
    else:
        dead.net.impedance.at[0, "in_service"] = False
    assert _seq(dead, tmp_path) == live


# --- Q4-5: the RAW's refusals ------------------------------------------------


@pytest.mark.parametrize(
    "col, value, match",
    [
        ("xtf_pu", -0.0003, "is not symmetric"),
        ("bf_pu", 0.001, r"has shunt field\(s\) a BRANCH record cannot carry"),
    ],
)
def test_a_capacitor_the_raw_refuses_is_refused_by_name(tmp_path, col, value, match):
    campus = _campus()
    campus.net.impedance.at[0, col] = value
    # the cap's name and the reason match; the prefix names the writer refusing it
    with pytest.raises(
        ContractError, match=rf"^PSS/E sequence writer: series capacitor SC1 {match}"
    ):
        write_seq(campus, tmp_path / "c.seq")
    with pytest.raises(
        ContractError, match=rf"^PSS/E RAW writer: series capacitor SC1 {match}"
    ):
        write_raw(campus.net, tmp_path / "c.raw")
    assert list(tmp_path.iterdir()) == []


def test_a_capacitor_beside_a_transformer_is_refused_by_the_sequence_writer(tmp_path):
    import pandapower as pp

    campus = _campus()
    bus = {n: i for i, n in campus.net.bus["name"].items()}
    pp.create_transformer_from_parameters(
        campus.net,
        bus["MV1"],
        bus["MV1C"],
        sn_mva=40,
        vn_hv_kv=20,
        vn_lv_kv=20,
        vkr_percent=0.5,
        vk_percent=12,
        pfe_kw=0,
        i0_percent=0,
        name="T9",
    )
    with pytest.raises(
        ContractError,
        match=r"^PSS/E sequence writer: series capacitor SC1 shares buses 2-4 with a transformer",
    ):
        write_seq(campus, tmp_path / "c.seq")
