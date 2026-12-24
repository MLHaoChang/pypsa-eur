"""DC review 08 PR2b: the chosen harmonic filter set in the RAW and DGS hand-off files (GK A (61) E3-E6)."""

import cmath
import hashlib
import math

import pandapower as pp
import pytest

from gridspine.handoff.dgs_writer import (
    FILTER_ATTRIBUTES,
    FILTER_PENDING,
    SHTYPE_RLC,
    SHTYPE_RLC1C2RP,
    write_dgs,
)
from gridspine.handoff.harmonic_filter_export import (
    RAW_COMMENT,
    FilterBranch,
    chosen_branches,
    raw_fixed_shunts,
    with_filter_shunts,
)
from gridspine.handoff.raw_writer import raw_shunts, write_raw
from gridspine.ingest.dgs_import import read_dgs as import_dgs
from gridspine.ingest.dgs_parse import parse_dgs
from gridspine.ingest.psse_raw_parse import read_raw
from gridspine.schema.contracts import ContractError
from tests.gridspine.test_dgs_writer import fixture_net

# Hand-written branches, never computed by the engine (GK A (61) E4).
# Single-tuned at 33 kV: X_C 100, X_L 4 ohm, so h_n = sqrt(100/4) = 5 and Q = 33^2 / (100 - 4) = 11.34375 Mvar.
ST = FilterBranch(
    "F1", "mv_2", 33.0, "single-tuned", 11.34375, 0.5, 100.0, 4.0, None, 0.0
)
# C-type at 33 kV: main X_C1 100, X_L = X_C2 = 12.5 (h_n 3), R 75; at the fundamental L-C2 is a short,
# so Q = 33^2 / 100 = 10.89 Mvar and R takes no loss.
CT = FilterBranch("F2", "mv_2", 33.0, "c-type", 10.89, 75.0, 100.0, 12.5, 12.5, 0.0)


def _records():
    rows = [
        {"candidate": 1, "verdict": "rejected", "bus": "x", "vn_kv": 1.0},
        {"candidate": 2, "verdict": "chosen", "bus": "mv_2", "vn_kv": 33.0},
    ]
    branches = [
        {
            "candidate": 2,
            "branch": 2,
            "kind": "c-type",
            "q_mvar": 10.89,
            "r_ohm": 75.0,
            "x_c_ohm": 100.0,
            "x_l_ohm": 12.5,
            "x_c2_ohm": 12.5,
            "r_loss_fundamental_kw": 0.0,
        },
        {
            "candidate": 2,
            "branch": 1,
            "kind": "single-tuned",
            "q_mvar": 11.34375,
            "r_ohm": 0.5,
            "x_c_ohm": 100.0,
            "x_l_ohm": 4.0,
            "x_c2_ohm": float("nan"),
            "r_loss_fundamental_kw": 0.0,
        },
        {
            "candidate": 1,
            "branch": 1,
            "kind": "single-tuned",
            "q_mvar": 1.0,
            "r_ohm": 1.0,
            "x_c_ohm": 1.0,
            "x_l_ohm": 1.0,
            "x_c2_ohm": None,
            "r_loss_fundamental_kw": 0.0,
        },
    ]
    return rows, branches


def test_the_chosen_candidates_branches_in_branch_order_on_its_bus():
    rows, branches = _records()
    assert chosen_branches(rows, branches) == (ST, CT)
    assert chosen_branches([{**r, "verdict": "rejected"} for r in rows], branches) == ()


@pytest.mark.parametrize(
    "damage",
    [
        ("two chosen", lambda r, b: r.__setitem__(0, {**r[0], "verdict": "chosen"})),
        ("no branch", lambda r, b: b.clear()),
        ("unknown kind", lambda r, b: b[1].__setitem__("kind", "double-tuned")),
        ("C-type without C2", lambda r, b: b[0].__setitem__("x_c2_ohm", float("nan"))),
        ("Mvar not finite", lambda r, b: b[1].__setitem__("q_mvar", float("inf"))),
        ("Mvar zero", lambda r, b: b[1].__setitem__("q_mvar", 0.0)),
        ("negative loss", lambda r, b: b[1].__setitem__("r_loss_fundamental_kw", -1.0)),
        ("vn not a number", lambda r, b: r.__setitem__(1, {**r[1], "vn_kv": "x"})),
    ],
)
def test_a_chosen_set_that_does_not_read_is_refused_by_name(damage):
    rows, branches = _records()
    damage[1](rows, branches)
    with pytest.raises(ContractError, match="harmonic filter export"):
        chosen_branches(rows, branches)


def _drop(rec: dict, key: str) -> None:
    del rec[key]


@pytest.mark.parametrize(
    "damage, field",
    [
        (lambda r, b: _drop(r[1], "bus"), "bus"),
        (lambda r, b: _drop(r[1], "candidate"), "candidate"),
        (lambda r, b: _drop(r[1], "vn_kv"), "vn_kv"),
        (lambda r, b: r.__setitem__(0, "not a row"), "candidate row 0"),
        (lambda r, b: b.__setitem__(0, None), "branch record 0"),
        (lambda r, b: _drop(b[1], "branch"), "no branch"),
        (lambda r, b: b[1].__setitem__("branch", None), "no branch"),
        (lambda r, b: b[1].__setitem__("branch", "one"), "branch is not a number"),
        (
            lambda r, b: b[1].__setitem__("branch", float("nan")),
            "branch must be finite",
        ),
        (lambda r, b: b[1].__setitem__("branch", 1.5), "branch must be an integer"),
        (lambda r, b: b[1].__setitem__("branch", 0), "branch must be an integer"),
        (lambda r, b: _drop(b[1], "q_mvar"), "F1 has no q_mvar"),
        (lambda r, b: _drop(b[1], "r_ohm"), "F1 has no r_ohm"),
        (lambda r, b: _drop(b[1], "x_c_ohm"), "F1 has no x_c_ohm"),
        (lambda r, b: _drop(b[1], "x_l_ohm"), "F1 has no x_l_ohm"),
        (lambda r, b: _drop(b[0], "x_c2_ohm"), "F2 x_c2_ohm"),
        (lambda r, b: _drop(b[1], "r_loss_fundamental_kw"), "F1 r_loss_fundamental_kw"),
    ],
)
def test_a_malformed_record_is_refused_naming_the_field(damage, field):
    """GK A P1: a missing or malformed field is a ContractError naming it, never a KeyError."""
    rows, branches = _records()
    damage(rows, branches)
    with pytest.raises(ContractError, match=f"harmonic filter export: .*{field}"):
        chosen_branches(rows, branches)


def test_a_fundamental_loss_of_zero_is_kept_and_kw_become_mw():
    rows, branches = _records()
    branches[1]["r_loss_fundamental_kw"] = 25.0
    assert chosen_branches(rows, branches)[0].loss_mw == 0.025


# ── RAW (E3) ──


def test_raw_fixed_shunts_are_scaled_to_the_bus_base():
    """
    Hand case: a branch stated at 34.5 kV on a 33 kV bus. BL = 10 * (33 / 34.5)^2 = 9.1493 Mvar and
    GL = 0.02 * (33 / 34.5)^2 = 0.0183 MW, written literals.
    """
    b = FilterBranch("F1", "mv", 34.5, "single-tuned", 10.0, 1.0, 1.0, 1.0, None, 0.02)
    ((bus, sid, status, gl, bl, comment),) = raw_fixed_shunts([b], {"mv": 33.0})
    assert (bus, sid, status, comment) == ("mv", "F1", 1, RAW_COMMENT)
    assert bl == pytest.approx(9.149338374)
    assert gl == pytest.approx(0.018298677)
    assert raw_fixed_shunts([b], {"mv": 34.5})[0][3:5] == (0.02, 10.0)
    with pytest.raises(ContractError, match="does not have"):
        raw_fixed_shunts([b], {"lv": 33.0})


@pytest.mark.parametrize("sid", ["F10", "", "F'"])
def test_a_fixed_shunt_id_the_raw_cannot_carry_is_refused_by_name(tmp_path, sid):
    """GK A (61) P4: PSS/E's shunt ID is one or two characters; F10 is refused, never cut to F1."""
    net = fixture_net()
    bus = net.bus["name"].iloc[0]
    with pytest.raises(ContractError, match=f"fixed shunt ID {sid!r}"):
        write_raw(
            net, tmp_path / "c.raw", fixed_shunts=[(bus, sid, 1, 0.0, 1.0, RAW_COMMENT)]
        )
    assert not (tmp_path / "c.raw").exists()
    write_raw(
        net, tmp_path / "c.raw", fixed_shunts=[(bus, "9", 1, 0.0, 1.0, RAW_COMMENT)]
    )
    assert ",'9 ',1," in (tmp_path / "c.raw").read_text()  # one character is a full ID


@pytest.mark.parametrize("version", [33, 35, 36])
def test_the_raw_carries_each_branch_as_a_capacitive_fixed_shunt_read_back_by_the_repo_reader(
    tmp_path, version
):
    net = fixture_net()
    shunts = raw_fixed_shunts([ST, CT], dict(zip(net.bus["name"], net.bus["vn_kv"])))
    write_raw(net, tmp_path / "c.raw", f_hz=50.0, version=version, fixed_shunts=shunts)
    text = (tmp_path / "c.raw").read_text()
    lines = [ln for ln in text.splitlines() if RAW_COMMENT in ln]
    assert len(lines) == 2 and all(ln.endswith(f"/ {RAW_COMMENT}") for ln in lines)
    case = read_raw(tmp_path / "c.raw")
    fs = case.tables["fixed_shunt"]
    num = list(net.bus["name"]).index("mv_2") + 1
    own, fs = fs[~fs["ID"].str.startswith("F")], fs[fs["ID"].str.startswith("F")]
    assert len(own) == len(net.shunt) == 2  # the network's own shunts (E2-21)
    assert (
        list(fs["I"]) == [num, num]
        and list(fs["ID"]) == ["F1", "F2"]
        and list(fs["STATUS"]) == [1, 1]
    )
    assert list(fs["BL"]) == [
        11.3438,
        10.89,
    ]  # > 0: capacitive, at 1.0 pu of the 33 kV base
    assert list(fs["GL"]) == [0.0, 0.0]
    assert "harmonic filter branch: fundamental only" in text


def test_a_raw_shunt_on_a_missing_bus_or_with_a_value_that_is_not_finite_is_refused(
    tmp_path,
):
    net = fixture_net()
    with pytest.raises(ContractError, match="does not have"):
        write_raw(
            net, tmp_path / "c.raw", fixed_shunts=[("nowhere", "F1", 1, 0.0, 1.0, "x")]
        )
    with pytest.raises(ContractError, match="not finite"):
        write_raw(
            net,
            tmp_path / "c.raw",
            fixed_shunts=[("mv_2", "F1", 1, 0.0, math.nan, "x")],
        )
    with pytest.raises(ContractError, match="not finite"):
        write_raw(
            net,
            tmp_path / "c.raw",
            fixed_shunts=[("mv_2", "F1", 1, math.inf, 1.0, "x")],
        )


# ── files without a filter stay byte-identical (E6): digests of master 8c8610df's output ──

NO_FILTER_SHA256 = {
    "a.dgs": "8eabbd8fc9b1b1a1871275b8c1c9bdb56ca287630dc13cc16c8be79e440cf8c5",
    "a.raw": "26cf7877760e23202d8d445238200fa89469fe2d2eaa6755765a14377972247c",
    "a35.raw": "28ea07817d8f8c844b272d3259175036a518a7445a6145cd265a170efde1d4bf",
    "a36.raw": "3d77ddba6ae90270a1a0849fa345317717e2a99da38a5b140f4b04381b4be5a8",
}


def test_files_without_a_filter_are_byte_identical_to_master(tmp_path):
    net = fixture_net()
    write_dgs(net, tmp_path / "a.dgs", filters=())
    write_raw(net, tmp_path / "a.raw", f_hz=50.0, fixed_shunts=())
    for v in (35, 36):
        write_raw(net, tmp_path / f"a{v}.raw", f_hz=50.0, version=v)
    # The digests are from before the RAW held the network's own shunts (E2-21): without those two records,
    # each found once, every byte is as it was.
    nums = {str(b): i + 1 for i, b in enumerate(net.bus["name"])}
    for raw in tmp_path.glob("*.raw"):
        text = raw.read_bytes().decode()
        for sh in raw_shunts(net):
            record = (
                f"{nums[sh.bus]},'{sh.id:<2s}',{int(sh.on)},"
                f"{sh.gl_mw:10.4f},{sh.bl_mvar:10.4f} / {sh.comment}\n"
            )
            assert text.count(record) == 1
            text = text.replace(record, "")
        raw.write_bytes(text.encode())
    assert {
        n: hashlib.sha256((tmp_path / n).read_bytes()).hexdigest()
        for n in NO_FILTER_SHA256
    } == NO_FILTER_SHA256


# ── DGS (E4-E6) ──


def read_dgs(path) -> dict:
    """
    ``{class: [{attr: value}]}`` of the scalar tables: an empty field is None (the filter columns of a
    plain shunt, qtotn of a filter), a real a float, an integer or pointer an int.
    """
    out, head, cls = {}, None, None
    for line in open(path, encoding="utf-8").read().splitlines():
        cells = line.split(";")
        if line.startswith("$$"):
            cls = cells[0][2:]
            head = [(c.split("(")[0], c.split("(")[1].rstrip(")")) for c in cells[1:]]
            out.setdefault(cls, [])
            continue
        if any(":" in n for n, _ in head):
            continue  # vector tables (TypHmccur) are not needed here
        row = {}
        for (name, kind), v in zip(head, cells):
            row[name] = (
                None
                if v == ""
                else int(v)
                if kind in ("i", "p") or name == "ID"
                else float(v)
                if kind == "r"
                else v
            )
        out[cls].append(row)
    return out


def _filters(tmp_path, f_hz=50.0, filters=(ST, CT)):
    net = fixture_net()
    net.f_hz = f_hz
    exp = write_dgs(net, tmp_path / "f.dgs", filters=filters)
    shnt = read_dgs(tmp_path / "f.dgs")["ElmShnt"]
    return exp, {r["loc_name"]: r for r in shnt}


def test_each_branch_is_an_elmshnt_on_its_bus_listed_and_noted(tmp_path):
    exp, rows = _filters(tmp_path)
    assert rows["harmonic_filter_F1"]["shtype"] == SHTYPE_RLC == 0
    assert rows["harmonic_filter_F2"]["shtype"] == SHTYPE_RLC1C2RP == 4
    for r in (rows["harmonic_filter_F1"], rows["harmonic_filter_F2"]):
        assert (r["ushnm"], r["ncapx"], r["ncapa"], r["outserv"]) == (33.0, 1, 1, 0)
    named = exp.names[exp.names["pp_table"] == "harmonic_filter"]
    assert (
        list(named["pp_name"]) == ["F1", "F2"]
        and list(named["dgs_class"]) == ["ElmShnt"] * 2
    )
    assert (
        FILTER_PENDING in exp.notes
        and "pending verification on first import into PowerFactory" in FILTER_PENDING
    )
    cubic = read_dgs(tmp_path / "f.dgs")["StaCubic"]
    term = {r["ID"]: r["loc_name"] for r in read_dgs(tmp_path / "f.dgs")["ElmTerm"]}
    shnt_id = {r["loc_name"]: r["ID"] for r in read_dgs(tmp_path / "f.dgs")["ElmShnt"]}
    on = {c["obj_id"]: term[c["fold_id"]] for c in cubic}
    assert (
        on[shnt_id["harmonic_filter_F1"]] == on[shnt_id["harmonic_filter_F2"]] == "mv_2"
    )


def _pandapower_z(r, f_hz):
    """
    The pandapower PowerFactory converter's fundamental impedance of an ElmShnt (pp_import_functions.py),
    with its 50 Hz for c1/c2 replaced by ``f_hz``: the independent oracle (GK A (61) E4).
    """
    if r["shtype"] == 0:
        return complex(r["rrea"], -1e6 / r["bcap"] + r["xrea"])
    rp, rs, xl = r["rpara"], r["rrea"], r["xrea"]
    b1 = 2 * math.pi * f_hz * r["c1"] * 1e-6
    b2 = 2 * math.pi * f_hz * r["c2"] * 1e-6
    return rp * (rs + 1j * (xl - 1 / b1)) / (rp + rs + 1j * (xl - 1 / b1)) - 1j / b2


@pytest.mark.parametrize("f_hz", [50.0, 60.0])
def test_the_single_tuned_branch_gives_its_mvar_and_resonates_at_its_tuning_order(
    tmp_path, f_hz
):
    _, rows = _filters(tmp_path, f_hz)
    r = rows["harmonic_filter_F1"]
    assert (r["rrea"], r["xrea"], r["bcap"]) == (0.5, 4.0, 10000.0)  # ohm, ohm, uS
    y = 1 / _pandapower_z(r, f_hz)
    assert y.imag * 33.0**2 == pytest.approx(
        11.34375, rel=1e-4
    )  # Q = B U^2, capacitive
    assert math.sqrt((1e6 / r["bcap"]) / r["xrea"]) == pytest.approx(
        5.0
    )  # the design's h_n


@pytest.mark.parametrize("f_hz", [50.0, 60.0])
def test_the_c_type_tuned_capacitor_cancels_l_so_r_takes_no_fundamental_loss(
    tmp_path, f_hz
):
    _, rows = _filters(tmp_path, f_hz)
    r = rows["harmonic_filter_F2"]
    assert (r["rrea"], r["xrea"], r["rpara"]) == (0.0, 12.5, 75.0)
    assert r["c1"] == pytest.approx(
        1e6 / (2 * math.pi * f_hz * 12.5)
    )  # PowerFactory C1: our tuned C2
    assert r["c2"] == pytest.approx(
        1e6 / (2 * math.pi * f_hz * 100.0)
    )  # PowerFactory C2: our main C1
    z = _pandapower_z(r, f_hz)
    u = 33.0 / math.sqrt(3)  # kV per phase
    i = u / abs(z)  # kA through the main capacitor
    x_lc1 = r["xrea"] - 1e6 / (
        2 * math.pi * f_hz * r["c1"]
    )  # the L-C1 branch at the fundamental
    z_par = (
        r["rpara"] * (r["rrea"] + 1j * x_lc1) / (r["rpara"] + r["rrea"] + 1j * x_lc1)
    )
    assert x_lc1 == pytest.approx(0.0, abs=1e-9)
    assert 3 * (i * abs(z_par)) ** 2 / r["rpara"] == pytest.approx(
        0.0, abs=1e-12
    )  # MW in R
    assert (1 / z).imag * 33.0**2 == pytest.approx(10.89)
    assert cmath.phase(z) == pytest.approx(-math.pi / 2)


def test_a_c_type_with_its_capacitors_swapped_fails_the_oracle(tmp_path):
    """
    The oracle tells the two capacitors apart: with C1 and C2 swapped, R carries fundamental current and
    the Mvar is wrong.
    """
    _, rows = _filters(tmp_path)
    r = dict(rows["harmonic_filter_F2"])
    r["c1"], r["c2"] = r["c2"], r["c1"]
    assert (1 / _pandapower_z(r, 50.0)).imag * 33.0**2 != pytest.approx(10.89, rel=1e-3)


def test_plain_shunts_leave_the_filter_columns_empty_and_filters_leave_qtotn_empty(
    tmp_path,
):
    _, rows = _filters(tmp_path)
    head = next(
        ln
        for ln in (tmp_path / "f.dgs").read_text().splitlines()
        if ln.startswith("$$ElmShnt")
    )
    cols = [c.split("(")[0] for c in head.split(";")]
    assert cols[-len(FILTER_ATTRIBUTES) :] == [a for a, _ in FILTER_ATTRIBUTES]
    plain = [r for n, r in rows.items() if not n.startswith("harmonic_filter")]
    assert len(plain) == 2 and all(
        r[a] is None for r in plain for a, _ in FILTER_ATTRIBUTES
    )
    assert all(r["qtotn"] is not None for r in plain)
    st, ct = rows["harmonic_filter_F1"], rows["harmonic_filter_F2"]
    assert st["qtotn"] is None and ct["qtotn"] is None
    assert (st["c1"], st["c2"], st["rpara"], ct["bcap"]) == (None, None, None, None)


def test_the_repo_importer_reads_the_file_keeps_plain_shunts_and_names_the_filters_not_imported(
    tmp_path,
):
    """
    Round trip through the repo's DGS importer, which stays unchanged (E5): the parser reads the raw
    ElmShnt table; the importer keeps the plain shunts as before and lists each filter, never guessing.
    """
    _filters(tmp_path)
    tables = parse_dgs(tmp_path / "f.dgs").tables["ElmShnt"]
    filt = tables[tables["loc_name"].str.startswith("harmonic_filter")]
    assert sorted(filt["shtype"].astype(int)) == [0, 4]
    assert filt["xrea"].astype(float).tolist() == [4.0, 12.5]
    res = import_dgs([tmp_path / "f.dgs"])
    reasons = [u.reason for u in res.report.unmapped]
    assert sum("(a filter) is not imported" in x for x in reasons) == 2
    write_dgs(fixture_net(), tmp_path / "plain.dgs")
    plain = import_dgs([tmp_path / "plain.dgs"]).network.shunt_impedances
    assert res.network.shunt_impedances[["bus", "b", "g"]].equals(
        plain[["bus", "b", "g"]]
    )  # cap and reactor


def test_a_filter_on_a_missing_bus_is_refused(tmp_path):
    with pytest.raises(ContractError, match="does not have"):
        write_dgs(
            fixture_net(),
            tmp_path / "f.dgs",
            filters=[
                FilterBranch(
                    "F1", "nowhere", 33.0, "single-tuned", 1.0, 1.0, 1.0, 1.0, None, 0.0
                )
            ],
        )


# ── the load flow beside the DGS carries the filter at its fundamental ──


def test_the_load_flow_net_adds_each_branch_as_a_capacitive_pandapower_shunt():
    net = fixture_net()
    assert with_filter_shunts(net, ()) is net
    out = with_filter_shunts(
        net,
        [
            ST,
            FilterBranch(
                "F2", "mv_2", 33.0, "c-type", 10.89, 75.0, 100.0, 12.5, 12.5, 0.004
            ),
        ],
    )
    added = out.shunt[out.shunt["name"].str.startswith("harmonic_filter")]
    assert list(added["q_mvar"]) == [-11.34375, -10.89] and list(added["p_mw"]) == [
        0.0,
        0.004,
    ]
    assert list(added["vn_kv"]) == [33.0, 33.0]
    assert set(added["bus"]) == {int(net.bus.index[net.bus["name"] == "mv_2"][0])}
    assert len(net.shunt) == len(out.shunt) - 2  # the caller's net is untouched
    pp.runpp(out)
    with pytest.raises(ContractError, match="does not have"):
        with_filter_shunts(
            net,
            [
                FilterBranch(
                    "F1", "nowhere", 33.0, "single-tuned", 1.0, 1.0, 1.0, 1.0, None, 0.0
                )
            ],
        )


# ── the campus drivers: both bundles of a run carry the set; without one, nothing changes ──


def _hub_run(tmp_path):
    from gridspine.drivers.campus_study import campus_tables, load_run_campus
    from tests.gridspine.test_harmonics_campus import _hub, _run

    run, _ = _run(tmp_path, _hub())
    hourly, _ = campus_tables(run)
    net = load_run_campus(run).net
    bus = net.bus.loc[net.bus["vn_kv"] > 1.0].iloc[-1]
    branch = FilterBranch(
        "F1",
        str(bus["name"]),
        float(bus["vn_kv"]),
        "single-tuned",
        2.0,
        0.5,
        float(bus["vn_kv"]) ** 2 / 2.0 * 25 / 24,
        float(bus["vn_kv"]) ** 2 / 2.0 / 24,
        None,
        0.001,
    )
    return run, [(int(hourly["period"].iloc[0]), int(hourly["hour"].iloc[0]))], branch


def test_the_powerfactory_bundle_carries_the_set_in_its_dgs_manifest_and_load_flow(
    tmp_path,
):
    import json

    import pandas as pd

    from gridspine.drivers.campus_study import powerfactory_campus

    run, hours, branch = _hub_run(tmp_path)
    (plain,) = powerfactory_campus(run, hours=hours)
    plain_manifest = json.loads((plain / "manifest.json").read_text())
    plain_lf = pd.read_csv(plain / "lf_bus.csv", index_col="bus")
    assert (
        "harmonic_filter" not in plain_manifest
        and FILTER_PENDING not in plain_manifest.get("notes", [])
    )
    (out,) = powerfactory_campus(run, hours=hours, filter_branches=[branch])
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["harmonic_filter"] == ["F1"] and FILTER_PENDING in manifest["notes"]
    rows = read_dgs(out / f"{out.name}.dgs")["ElmShnt"]
    assert [r["shtype"] for r in rows if r["loc_name"] == "harmonic_filter_F1"] == [
        SHTYPE_RLC
    ]
    names = pd.read_csv(out / "dgs_names.csv")
    assert list(names.loc[names["pp_table"] == "harmonic_filter", "dgs_name"]) == [
        "harmonic_filter_F1"
    ]
    lf = pd.read_csv(out / "lf_bus.csv", index_col="bus")
    assert (
        lf["vm_pu"] - plain_lf["vm_pu"]
    ).max() > 0  # 2 Mvar of capacitive shunt lifts the voltage


def test_the_psse_bundle_carries_the_set_in_its_raw_and_manifest(tmp_path):
    import json

    from gridspine.drivers.campus_study import psse_campus
    from gridspine.handoff.harmonic_filter_export import FILTER_NOT_IN_EMT

    run, hours, branch = _hub_run(tmp_path)
    (b,) = psse_campus(run, hours, filter_branches=[branch])
    manifest = json.loads((b.path / "manifest.json").read_text())
    assert manifest["harmonic_filter"] == {
        "raw_fixed_shunts": ["F1"],
        "basis": RAW_COMMENT,
        "emt_pack": FILTER_NOT_IN_EMT,
    }
    raw = next(p for p in b.path.glob("*.raw"))
    fs = read_raw(raw).tables["fixed_shunt"]
    assert (
        list(fs["ID"]) == ["F1"]
        and list(fs["BL"]) == [2.0]
        and list(fs["GL"]) == [0.001]
    )
    (plain,) = psse_campus(run, hours)
    assert "harmonic_filter" not in json.loads(
        (plain.path / "manifest.json").read_text()
    )
    assert read_raw(next(plain.path.glob("*.raw"))).tables["fixed_shunt"].empty


def test_a_filter_branch_of_a_kind_with_no_elmshnt_type_is_refused():
    from gridspine.handoff.dgs_writer import filter_rows

    bad = FilterBranch(
        "F1", "mv_2", 33.0, "double-tuned", 1.0, 1.0, 1.0, 1.0, None, 0.0
    )
    with pytest.raises(ContractError, match="has no ElmShnt type"):
        filter_rows([ST, bad], 50.0)
