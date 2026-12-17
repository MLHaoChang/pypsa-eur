# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
DC 48: the gas-fired, battery-backed campus in the PSS/E pack.

GGOV1 (gas turbine, combined cycle), ESST4B (exciter) and IEEEST (stabiliser)
are written from ``unit_params.CONTROL_SETS`` with a source per field; the
grid-forming REGFM records and the DC load model have no public PSS/E layout
and are refused by name; a fuel cell gets the generic converter set; every
unit is listed in the model assignment as modelled, placeholder, pending or
missing; and a pack without the new models is byte-identical to master
527e1a235c8d16c5fa91ec469d9450771a97a6c6 (fixtures in ``data/``).
"""

import hashlib
import pathlib

import pandas as pd
import pytest

from gridspine.handoff import campus_bundle as CB
from gridspine.handoff import dyr_writer as DW
from gridspine.handoff.dyr_writer import (
    DYR_CONTROLS,
    MODEL_PIN,
    NO_PUBLIC_LAYOUT,
    NoPublicLayout,
    check_model,
    format_record,
)
from gridspine.schema.contracts import ContractError
from gridspine.templates import unit_params as UP
from tests.gridspine.test_campus_bundle import _plant_and_model_set, bundle, read, rows
from tests.gridspine.test_island_flow import spec
from tests.gridspine.test_island_schema import genset, gfm_bess, vsm_bess

DATA = pathlib.Path(__file__).parent / "data"

#: The public parser tables' field order, hand-listed from andes
#: andes/io/psse-dyr.yaml and GridPACK src/parser/parser_classes/{ggov1,esst4b,ieeest}.hpp
#: (the two agree), NOT read from DYR_CONTROLS. ICONs first: the integer
#: fields GridPACK's parser reads with atoi.
PUBLIC_ORDER = {
    "GGOV1": (
        ("Rselect", "Fswitch"),
        (
            "R",
            "Tpelec",
            "maxerr",
            "minerr",
            "Kpgov",
            "KIgov",
            "Kdgov",
            "Tdgov",
            "VMAX",
            "VMIN",
            "Tact",
            "Kturb",
            "Wfnl",
            "Tb",
            "Tc",
            "Teng",
            "Tfload",
            "Kpload",
            "KIload",
            "Ldref",
            "Dm",
            "Ropen",
            "Rclose",
            "KImw",
            "Aset",
            "Ka",
            "Ta",
            "Trate",
            "db",
            "Tsa",
            "Tsb",
            "Rup",
            "Rdown",
        ),
    ),
    "ESST4B": (
        (),
        (
            "TR",
            "KPR",
            "KIR",
            "VRMAX",
            "VRMIN",
            "TA",
            "KPM",
            "KIM",
            "VMMAX",
            "VMMIN",
            "KG",
            "KP",
            "KI",
            "VBMAX",
            "KC",
            "XL",
            "THETAP",
        ),
    ),
    "IEEEST": (
        ("MODE", "BUSR"),
        (
            "A1",
            "A2",
            "A3",
            "A4",
            "A5",
            "A6",
            "T1",
            "T2",
            "T3",
            "T4",
            "T5",
            "T6",
            "KS",
            "LSMAX",
            "LSMIN",
            "VCU",
            "VCL",
        ),
    ),
}
NEW = tuple(PUBLIC_ORDER)


def _parse(line):
    """A single-line record read back as a PSS/E free-format reader does."""
    head, _, rest = line.partition(" /")
    assert rest == ""
    tok = head.replace("'", " ").split()
    return int(tok[0]), tok[1], tok[2], tok[3:]


# --- layouts and pins ------------------------------------------------------------


@pytest.mark.parametrize("model", NEW)
def test_the_layout_is_the_public_parser_order(model):
    icons, cons = PUBLIC_ORDER[model]
    mine_icons, mine_cons = DYR_CONTROLS[model]
    assert [n.lower() for n in icons] == list(mine_icons)
    assert [n.lower() for n in cons] == list(mine_cons)
    assert MODEL_PIN[model][:3] == (len(icons), len(cons), 33)


def test_the_icon_split_is_the_integer_fields_gridpack_parses_with_atoi():
    assert DYR_CONTROLS["GGOV1"][0] == ("rselect", "fswitch")
    assert DYR_CONTROLS["IEEEST"][0] == ("mode", "busr")
    assert DYR_CONTROLS["ESST4B"][0] == ()
    for model in NEW:
        assert {s.split()[0] for s in MODEL_PIN[model][3]} == {"andes", "GridPACK"}, (
            model
        )


@pytest.mark.parametrize("model", NEW)
def test_each_record_round_trips_to_its_parameters(model):
    values = {k: v for k, (v, _) in UP.control_set(model).items()}
    num, name, mid, tok = _parse(format_record(7, "2", model, values))
    assert (num, name, mid) == (7, model, "2")
    icons, cons = DYR_CONTROLS[model]
    assert len(tok) == len(icons) + len(cons)
    back = dict(zip(icons + cons, tok))
    for k in icons:
        assert int(back[k]) == values[k] and "." not in back[k], k
    for k in cons:
        assert float(back[k]) == pytest.approx(values[k], abs=5e-6), k


@pytest.mark.parametrize("model", sorted(NO_PUBLIC_LAYOUT))
def test_a_model_without_a_public_layout_is_refused_by_name(model):
    with pytest.raises(NoPublicLayout, match=f"^{model}: .*; not written$"):
        check_model(model, 35)
    with pytest.raises(NoPublicLayout, match=model):
        format_record(1, "1", model, {})
    assert model not in MODEL_PIN and model not in DYR_CONTROLS


def test_the_dc_load_and_grid_forming_models_are_among_the_refused():
    assert {"REGFM_A1", "REGFM_B1", "CMLDBLU2"} <= set(NO_PUBLIC_LAYOUT)
    assert CB.DC_LOAD_MODEL in NO_PUBLIC_LAYOUT


def test_a_pinned_model_without_a_control_layout_is_refused():
    with pytest.raises(ContractError, match="no .dyr control layout for 'REGCA1'"):
        format_record(1, "1", "REGCA1", {})


def test_an_unknown_model_is_refused_not_guessed():
    with pytest.raises(ContractError, match="no pinned .dyr layout for 'GAST'"):
        format_record(1, "1", "GAST", {})


def test_an_unknown_field_is_refused_not_dropped():
    values = {k: v for k, (v, _) in UP.control_set("ESST4B").items()} | {"kpr2": 1.0}
    with pytest.raises(ContractError, match=r"\['kpr2'\] are not ESST4B fields"):
        format_record(1, "1", "ESST4B", values)


def test_a_missing_field_is_refused_not_zeroed():
    values = {k: v for k, (v, _) in UP.control_set("GGOV1").items() if k != "kigov"}
    with pytest.raises(ContractError, match="kigov"):
        format_record(1, "1", "GGOV1", values)


def test_a_layout_off_its_pin_is_refused(monkeypatch):
    monkeypatch.setitem(MODEL_PIN, "ESST4B", (0, 16, 33, MODEL_PIN["ESST4B"][3]))
    values = {k: v for k, (v, _) in UP.control_set("ESST4B").items()}
    with pytest.raises(ContractError, match="ESST4B: 0 ICONs / 17 CONs, pinned 0 / 16"):
        format_record(1, "1", "ESST4B", values)


def test_the_records_that_predate_the_pins_are_written_as_before():
    assert set(DYR_CONTROLS) - set(MODEL_PIN) == {"DEGOV1", "SEXS", "GENCLS"}
    assert (
        format_record(3, "1", "GENCLS", {"h": 0.0, "d": 0.0})
        == "     3 'GENCLS' '1 '    0.00000   0.00000 /"
    )


# --- parameter sets --------------------------------------------------------------


@pytest.mark.parametrize("model", NEW)
def test_every_parameter_set_covers_its_layout_and_cites_a_source_or_placeholder(model):
    s = UP.control_set(model)
    icons, cons = DYR_CONTROLS[model]
    assert set(s) == set(icons + cons)
    assert all(src == UP.PLACEHOLDER or "(" in src for _, src in s.values())


def test_a_parameter_without_a_source_is_refused(monkeypatch):
    bad = dict(UP.CONTROL_SETS["IEEEST"], ks=(10.0, " "))
    monkeypatch.setitem(UP.CONTROL_SETS, "IEEEST", bad)
    with pytest.raises(ContractError, match="IEEEST.ks: no source"):
        UP.control_set("IEEEST")


@pytest.mark.parametrize("v", [float("nan"), float("inf"), "10", True, None])
def test_a_parameter_that_is_not_a_finite_number_is_refused(monkeypatch, v):
    bad = dict(UP.CONTROL_SETS["IEEEST"], ks=(v, UP.PLACEHOLDER))
    monkeypatch.setitem(UP.CONTROL_SETS, "IEEEST", bad)
    with pytest.raises(ContractError, match="IEEEST.ks: .* is not a finite number"):
        UP.control_set("IEEEST")


@pytest.mark.parametrize("src", [None, "", 3])
def test_a_source_that_is_not_text_is_refused(monkeypatch, src):
    bad = dict(UP.CONTROL_SETS["IEEEST"], ks=(10.0, src))
    monkeypatch.setitem(UP.CONTROL_SETS, "IEEEST", bad)
    with pytest.raises(ContractError, match="IEEEST.ks: no source"):
        UP.control_set("IEEEST")


def test_an_unknown_parameter_set_is_refused():
    with pytest.raises(ContractError, match="no control parameter set for 'GAST'"):
        UP.control_set("GAST")


def test_control_set_returns_a_copy():
    UP.control_set("GGOV1")["r"] = (9.0, "x (y)")
    assert UP.CONTROL_SETS["GGOV1"]["r"] == (0.04, UP.PLACEHOLDER)


# --- the campus bundle -----------------------------------------------------------


def _gas(tmp_path, **island):
    return bundle(tmp_path, spec(gen_island=genset() | island))


def _dyr(b):
    return [ln for ln in read(b, f"{b.path.name}.dyr").splitlines() if ln]


def _record(b, model):
    (line,) = [ln for ln in _dyr(b) if f"'{model}'" in ln]
    _, _, _, tok = _parse(line)
    icons, cons = DYR_CONTROLS[model]
    return dict(zip(icons + cons, map(float, tok)))


@pytest.mark.parametrize("mover", ["gas_turbine", "combined_cycle"])
def test_a_gas_turbine_or_combined_cycle_genset_gets_ggov1_with_its_droop_and_rating(
    tmp_path, mover
):
    camp, b = _gas(tmp_path, prime_mover=mover)
    g = _record(b, "GGOV1")
    assert g["r"] == 0.04 and g["trate"] == float(camp.units.at["GEN1", "p_mw"])
    assert g["kigov"] == 2.0
    assert (g["rselect"], g["fswitch"]) == (
        1,
        0,
    )  # electrical-power feedback; fuel-flow input not switched
    assert not any("'DEGOV1'" in ln for ln in _dyr(b))
    assert (b.records["GGOV1"], b.records["DEGOV1"]) == (1, 0)
    text = read(b, "README.md")
    assert CB.LEDGER_GAS in text and CB.LEDGER[0] not in text
    assert (CB.LEDGER_CC in text) == (mover == "combined_cycle")
    d = b.drafted[b.drafted["record"] == "GGOV1"].set_index("param")["source"]
    assert (
        d["r"].startswith("campus")
        and d["trate"] == "campus P_n (MW)"
        and d["kpgov"] == UP.PLACEHOLDER
    )


def test_an_isochronous_gas_turbine_has_no_droop(tmp_path):
    g = genset() | {"governor": "isochronous", "prime_mover": "gas_turbine"}
    del g["droop_pct"]
    _, b = bundle(tmp_path, spec(gen_island=g))
    assert _record(b, "GGOV1")["r"] == 0.0
    assert (
        b.drafted.set_index(["record", "param"]).at[("GGOV1", "r"), "source"]
        == "campus (isochronous)"
    )


def test_a_modern_exciter_and_stabiliser_follow_the_genset_block(tmp_path):
    _, b = _gas(tmp_path, prime_mover="gas_turbine", exciter="ESST4B", pss=True)
    models = [ln.split("'")[1] for ln in _dyr(b)]
    assert models == ["GENCLS", "GENSAL", "GGOV1", "ESST4B", "IEEEST"]
    assert _record(b, "ESST4B")["kpr"] == 3.15
    s = _record(b, "IEEEST")
    assert (s["mode"], s["busr"]) == (1, 0)


def test_the_new_records_reach_the_psse_pack_too(tmp_path):
    _, b = _gas(tmp_path, prime_mover="combined_cycle", exciter="ESST4B", pss=True)
    pack = (b.path / "psse_v35" / f"{b.path.name}.dyr").read_text()
    for model in NEW:
        assert f"'{model}'" in pack, model


@pytest.mark.parametrize(
    "bad, match",
    [
        ({"prime_mover": "steam"}, "prime_mover is 'steam'"),
        ({"exciter": "ESAC7B"}, "exciter is 'ESAC7B'"),
        ({"pss": "yes"}, "pss must be true or false"),
        (
            {"excitation": "none", "exciter": "ESST4B"},
            "without excitation control has no exciter or stabiliser",
        ),
        (
            {"excitation": "none", "pss": True},
            "without excitation control has no exciter or stabiliser",
        ),
        (
            {"excitation": "none", "exciter": "SEXS"},
            "without excitation control has no exciter or stabiliser",
        ),
    ],
)
def test_the_genset_model_fields_are_checked(tmp_path, bad, match):
    with pytest.raises(ContractError, match=match):
        _gas(tmp_path, **bad)


def test_a_genset_without_excitation_control_and_no_exciter_or_pss_is_accepted(
    tmp_path,
):
    _, b = _gas(tmp_path, excitation="none", prime_mover="gas_turbine", pss=False)
    assert [ln.split("'")[1] for ln in _dyr(b)] == ["GENCLS", "GENSAL", "GGOV1"]


def test_a_genset_block_that_does_not_state_its_models_validates_as_before():
    from gridspine.schema.island import validate_unit_island  # noqa: PLC0415

    with_fields = genset() | {
        "prime_mover": "reciprocating",
        "exciter": "SEXS",
        "pss": False,
    }
    plain = validate_unit_island("G", "genset", genset())
    full = validate_unit_island("G", "genset", with_fields)
    assert not {"prime_mover", "exciter", "pss"} & set(plain)
    assert {
        k: v for k, v in full.items() if k not in ("prime_mover", "exciter", "pss")
    } == plain


# --- byte identity (master 527e1a23) ----------------------------------------------


def _without_assignment(text):
    head, _, rest = text.partition("## Model assignment\n")
    return head + rest[rest.index("## Ledger\n") :]


def test_a_pack_without_the_new_models_is_byte_identical_to_master(tmp_path):
    _, b = bundle(tmp_path)
    case = b.path.name
    assert (b.path / f"{case}.dyr").read_bytes() == (
        DATA / "campus_bundle.dyr"
    ).read_bytes()  # v33
    assert (b.path / "psse_v35" / f"{case}.dyr").read_bytes() == (
        DATA / "campus_bundle_psse_v35.dyr"
    ).read_bytes()
    assert (
        _without_assignment(read(b, "README.md"))
        == (DATA / "campus_bundle.README.md").read_text()
    )


def test_stating_the_default_models_changes_nothing(tmp_path):
    _, a = bundle(tmp_path / "a")
    _, b = _gas(tmp_path / "b", prime_mover="reciprocating", exciter="SEXS", pss=False)
    for name in (f"{a.path.name}.dyr", "README.md", CB.ASSIGNMENT):
        assert read(a, name) == read(b, name), name


# --- the model assignment ----------------------------------------------------------


def _table(b):
    return pd.read_csv(b.path / CB.ASSIGNMENT, keep_default_na=False).set_index(
        "unit_id"
    )


def test_every_unit_has_one_assignment_row_with_a_known_status(tmp_path):
    camp, b = bundle(tmp_path)
    t = _table(b)
    assert list(t.columns) == CB.ASSIGNMENT_COLUMNS[1:]
    assert set(t.index) == set(camp.units.index) | {CB.GRID}
    assert set(t["status"]) <= set(CB.STATUSES)
    pd.testing.assert_frame_equal(t.reset_index(), b.assignment)


def test_the_statuses_of_the_reference_campus(tmp_path):
    _, b = bundle(tmp_path)
    t = _table(b)
    assert t["status"].to_dict() == {
        "GRID": "modelled",
        "BESS1": "pending",
        "PV1": "placeholder",
        "GEN1": "placeholder",
        "DC_LOAD": "pending",
    }
    assert t.at["GEN1", "records"] == "GENSAL DEGOV1 SEXS"
    text = read(b, "README.md")
    assert (
        "| GEN1 | genset | GENSAL DEGOV1 SEXS | placeholder |" in text
        and "| PV1 | pv | - | placeholder |" in text
    )
    man = __import__("json").loads(read(b, "manifest.json"))
    assert man["files"] == [
        f"{b.path.name}.raw",
        f"{b.path.name}.dyr",
        "gfm_models.csv",
        CB.DC_LOAD_CSV,
        CB.ASSIGNMENT,
        "README.md",
        "manifest.json",
    ]
    assert (
        "parameters by name in gfm_models.csv, record pending" in t.at["BESS1", "note"]
    )
    assert (
        "REGFM_A1: the public specification gives its parameters"
        in t.at["BESS1", "note"]
    )


def test_the_dc_load_is_pending_refused_by_name_in_the_table_and_readme(tmp_path):
    _, b = bundle(tmp_path)
    note = _table(b).at["DC_LOAD", "note"]
    assert note.startswith(
        "DC load model (constant-power electronic share): parameters by name in "
        "dc_load_models.csv, record pending (CMLDBLU2: no public parser table"
    )
    text = read(b, "README.md")
    assert f"| DC_LOAD | load | - | pending | {note} |" in text
    assert (
        "The DC load model's electronic-load parameters and their sources are in "
        "dc_load_models.csv." in text
    )


def test_the_dc_load_parameters_are_named_and_sourced_per_load(tmp_path):
    _, b = bundle(tmp_path)
    t = pd.read_csv(b.path / CB.DC_LOAD_CSV)
    assert list(t.columns) == CB.DC_LOAD_COLUMNS
    assert set(t["unit_id"]) == {"DC_LOAD"} and set(t["model"]) == {"CMLDBLU2"}
    assert dict(zip(t["parameter"], t["value"])) == {
        "Fel": 0.90,
        "PFel": 1.0,
        "Vd1": 0.85,
        "Vd2": 0.50,
        "frcel": 0.85,
    }
    assert set(t["source"]) == {
        "name: WECC Composite Load Model Specification (MVS, April 2021), Electronic "
        "Load Model; value: WECC MVS, Interim Data Center Load Representation in the "
        "WECC Composite Load Model, September 2025 (interim; posted as a draft), "
        "generic example (assumed)"
    }
    assert CB._placeholder(t["source"].iloc[0])  # a typical value, never "modelled"
    with pytest.raises(NoPublicLayout, match="CMLDBLU2"):
        DW.check_model("CMLDBLU2", CB.DYR_VERSION)


def test_the_dc_load_set_passes_its_own_check():
    CB.check_dc_load(CB.DC_LOAD_PARAMS)


@pytest.mark.parametrize(
    "field,value,ok",
    [
        ("Fel", 0.0, True),
        ("Fel", 1.0, True),
        ("Fel", -0.01, False),
        ("Fel", 1.01, False),
        ("PFel", 0.0, True),
        ("PFel", 1.0, True),
        ("PFel", -0.01, False),
        ("PFel", 1.01, False),
        ("frcel", 0.0, True),
        ("frcel", 1.0, True),
        ("frcel", -0.01, False),
        ("frcel", 1.01, False),
        ("Vd1", 1.2, True),
        ("Vd1", 1.21, False),
        ("Vd2", 0.0, False),
        ("Vd2", 0.01, True),
        ("Vd2", -0.1, False),
    ],
)
def test_each_dc_load_bound_is_checked(field, value, ok):
    params = dict(CB.DC_LOAD_PARAMS, **{field: value})
    if ok:
        CB.check_dc_load(params)
    else:
        with pytest.raises(ContractError, match=field):
            CB.check_dc_load(params)


def test_vd1_at_its_upper_bound_with_vd2_above_vd1_is_refused():
    CB.check_dc_load(dict(CB.DC_LOAD_PARAMS, Vd1=0.5000001, Vd2=0.5))
    with pytest.raises(ContractError, match="Vd2 = 0.5 pu must be below Vd1"):
        CB.check_dc_load(dict(CB.DC_LOAD_PARAMS, Vd1=0.5, Vd2=0.5))
    with pytest.raises(ContractError, match="must be below Vd1"):
        CB.check_dc_load(dict(CB.DC_LOAD_PARAMS, Vd1=0.6, Vd2=0.85))


@pytest.mark.parametrize("v", [float("nan"), float("inf"), "0.9", True, None])
@pytest.mark.parametrize("field", list(CB.DC_LOAD_PARAMS))
def test_a_dc_load_value_that_is_not_a_finite_number_is_refused(field, v):
    with pytest.raises(ContractError, match=f"{field}: .* is not a finite number"):
        CB.check_dc_load(dict(CB.DC_LOAD_PARAMS, **{field: v}))


@pytest.mark.parametrize("drop,add", [("Fel", None), (None, "Fmd")])
def test_a_dc_load_set_with_a_missing_or_extra_name_is_refused(drop, add):
    params = dict(CB.DC_LOAD_PARAMS)
    if drop:
        del params[drop]
    if add:
        params[add] = 0.1
    with pytest.raises(ContractError, match="are not"):
        CB.check_dc_load(params)


def test_the_bundle_checks_the_dc_load_set(tmp_path, monkeypatch):
    monkeypatch.setitem(CB.DC_LOAD_PARAMS, "Vd2", 0.9)
    with pytest.raises(ContractError, match="must be below Vd1"):
        bundle(tmp_path)


#: master 3cb8c91b, the reference campus without its load (recorded before DC 48 PR2).
NO_LOAD_MASTER_SHA256 = {
    "README.md": "31778c5ddbe57f2765eac92f8f2b019fc76802859ac51dcdc0b8b49ec512ba25",
    "manifest.json": "e855f19fd642a9ca65416f319f0710e559a2fd5b9d3200aa88068851a1eb5092",
    "model_assignment.csv": "779d62a8f50647b6d23a9e2412cd92cd2f8a41587af66a1900018c984bf01d32",
    "gfm_models.csv": "bac9e6eabd15162aba26ea15de2cf27d491c150b9b20127dec64e1c743f86077",
}


def test_a_campus_without_loads_gets_no_sidecar_and_is_as_on_master(tmp_path):
    s = spec()
    del s["campus"]["units"]["DC_LOAD"]
    r = rows()
    _, b = bundle(tmp_path, s, r[r["unit_id"] != "DC_LOAD"])
    assert not (b.path / CB.DC_LOAD_CSV).exists()
    assert (
        CB.DC_LOAD_CSV
        not in __import__("json").loads(read(b, "manifest.json"))["files"]
    )
    assert {
        k: hashlib.sha256((b.path / k).read_bytes()).hexdigest()
        for k in NO_LOAD_MASTER_SHA256
    } == NO_LOAD_MASTER_SHA256


# --- REGFM: the documented parameter lists, record refused ------------------------

#: The specifications' Table 1 symbols, as printed (Greek), without the set
#: points (Vref, Qref, Pref) and w0. PNNL-35110 Sep 2023 (REGFM_A1) and the
#: UNIFI / WECC MVS VSM specification Jan 2024 (REGFM_B1).
REGFM_TABLE_1 = {
    "REGFM_A1": "XL mq kpv kiv Emax Emin mp Pmax Pmin kppmax kipmax TPf TQf TVf Qmax Qmin "
    "VFlag QVFlag kpqmax Kiqmax ImaxF",
    "REGFM_B1": "ωFlag VdrpFlag QVFlag PQFlag FFlag ESFlag Re XL mq kpv kiv mp Δωmax Δωmin "
    "kpPLL kiPLL ΔωPLLmax ΔωPLLmin Tp H D1 D2 ωD ImaxSS kf kI ImaxF Tpf TQf TVf TIf Ke",
}


def _ascii(symbol):
    return symbol.replace("Δω", "dw").replace("ω", "w")


@pytest.mark.parametrize("model,n", [("REGFM_A1", 21), ("REGFM_B1", 32)])
def test_the_regfm_parameter_lists_are_the_specifications(model, n):
    table = [_ascii(s) for s in REGFM_TABLE_1[model].split()]
    assert list(CB.REGFM_PARAMS[model]) == table and len(table) == n
    assert "Table 1" in CB.REGFM_PARAMS_SOURCE[model]


@pytest.mark.parametrize(
    "island,model", [(gfm_bess, "REGFM_A1"), (vsm_bess, "REGFM_B1")]
)
def test_gfm_models_csv_carries_exactly_the_documented_list(tmp_path, island, model):
    _, b = bundle(tmp_path, spec(bess_island=island()))
    g = pd.read_csv(b.path / "gfm_models.csv")
    assert set(g["model"]) == {model}
    assert sorted(g["parameter"]) == sorted(CB.REGFM_PARAMS[model])
    assert g["source"].notna().all() and (g["source"] != "").all()
    assert _table(b).at["BESS1", "status"] == "pending"
    with pytest.raises(NoPublicLayout, match=model):
        DW.check_model(model, CB.DYR_VERSION)


def test_a_regfm_row_set_with_an_extra_name_is_refused(tmp_path, monkeypatch):
    monkeypatch.setitem(CB.REGFM_A1_EXAMPLE, "Xe", 0.15)
    with pytest.raises(ContractError, match="not the documented list"):
        bundle(tmp_path)


def test_a_regfm_row_set_with_a_missing_name_is_refused(tmp_path, monkeypatch):
    monkeypatch.delitem(CB.REGFM_A1_EXAMPLE, "kpv")
    with pytest.raises(ContractError, match="not the documented list"):
        bundle(tmp_path)


def test_the_regfm_lists_are_names_next_to_the_refusal_not_a_layout():
    assert CB.REGFM_PARAMS is DW.REGFM_PARAMS
    assert set(DW.REGFM_PARAMS) <= set(NO_PUBLIC_LAYOUT)
    assert not set(DW.REGFM_PARAMS) & set(MODEL_PIN)
    assert all(
        src.startswith("single source: ") for src in DW.REGFM_PARAMS_SOURCE.values()
    )


def test_b1_tpf_is_the_spec_example_tagged_assumed(tmp_path):
    _, b = bundle(tmp_path, spec(bess_island=vsm_bess()))
    g = pd.read_csv(b.path / "gfm_models.csv").set_index("parameter")
    assert g.at["Tpf", "value"] == 0.02
    assert g.at["Tpf", "source"] == "UNIFI VSM specification example (assumed)"


def test_the_esst4b_stand_in_is_stated_only_when_written(tmp_path):
    line = (
        "ESST4B, a static exciter, stands in for the brushless exciter of avr_pmg and "
        "avr_shunt units (assumed)."
    )
    _, a = _gas(tmp_path / "a", prime_mover="gas_turbine", exciter="ESST4B", pss=False)
    _, b = _gas(tmp_path / "b", prime_mover="gas_turbine", exciter="SEXS", pss=False)
    assert line in read(a, "README.md") and line not in read(b, "README.md")
    # ESST4B is written only on an avr_pmg or avr_shunt genset: the island schema
    # refuses it with excitation "none" (test_the_genset_model_fields_are_checked).


def test_a_unit_without_parameters_is_missing_never_defaulted(tmp_path):
    s = spec()
    del s["campus"]["units"]["GEN1"]["island"]
    _, b = bundle(tmp_path, s)
    t = _table(b)
    assert (t.at["GEN1", "status"], t.at["GEN1", "records"]) == ("missing", "")
    assert "without island data" in t.at["GEN1", "note"]
    assert "| GEN1 | genset | - | missing |" in read(b, "README.md")
    assert not any(
        f" '{m}' " in ln for ln in _dyr(b) for m in ("GENSAL", "DEGOV1", "GGOV1")
    )


def test_a_genset_is_modelled_only_when_every_value_is_sourced(tmp_path, monkeypatch):
    _, b = _gas(tmp_path / "a", prime_mover="gas_turbine")
    assert _table(b).at["GEN1", "status"] == "placeholder"
    assert "GGOV1 34" in _table(b).at["GEN1", "note"]
    monkeypatch.setattr(CB, "_placeholder", lambda source: False)
    _, b = _gas(tmp_path / "b", prime_mover="gas_turbine")
    assert (_table(b).at["GEN1", "status"], _table(b).at["GEN1", "note"]) == (
        "modelled",
        "every value sourced",
    )


def test_the_table_and_readme_list_the_same_placeholder_units(tmp_path):
    _, b = _gas(tmp_path, prime_mover="combined_cycle", exciter="ESST4B", pss=True)
    t = _table(b)
    rows = [
        ln.split(" | ")
        for ln in read(b, "README.md").splitlines()
        if ln.startswith("| ") and " | " in ln
    ]
    in_readme = {
        r[0].removeprefix("| ") for r in rows if len(r) == 5 and r[3] == "placeholder"
    }
    assert in_readme == set(t.index[t["status"] == "placeholder"]) == {"PV1", "GEN1"}


def test_placeholder_reads_the_unit_params_tag_and_assumed():
    assert CB._placeholder(UP.PLACEHOLDER) and CB._placeholder("typical (assumed)")
    assert not CB._placeholder("campus (datasheet)")


def test_listing_a_pinned_model_as_refused_raises(monkeypatch):
    monkeypatch.delitem(NO_PUBLIC_LAYOUT, "CMLDBLU2")
    monkeypatch.setitem(MODEL_PIN, "CMLDBLU2", (0, 1, 33, ("a/b (c)",)))
    with pytest.raises(ContractError, match="CMLDBLU2 is now pinned"):
        CB._refusal("CMLDBLU2")


# --- fuel cell: the generic converter set (D6) ---------------------------------------


def test_a_fuel_cell_gets_exactly_the_generic_converter_pair(tmp_path):
    s = spec()
    s["campus"]["units"]["PV1"]["kind"] = "fuel_cell"
    _, b = bundle(tmp_path, s)
    pack = (b.path / "psse_v35" / f"{b.path.name}.dyr").read_text()
    models = sorted(
        {
            ln.split("'")[1]
            for ln in pack.splitlines()
            if "'" in ln
            and " 'GEN" not in ln
            and ln.split("'")[1] not in DW.DYR_CONTROLS
            and ln.split("'")[1] not in DW.DYR_CONS
        }
    )
    assert models == ["REECA1", "REGCA1"]
    t = _table(b)
    assert (t.at["PV1", "kind"], t.at["PV1", "status"]) == ("fuel_cell", "placeholder")


def test_a_fuel_cell_behind_a_plant_controller_also_gets_repca1(tmp_path):
    from gridspine.ingest.campus import build_campus  # noqa: PLC0415

    s = spec()
    s["campus"]["units"]["PV1"]["kind"] = "fuel_cell"
    plant, ms = _plant_and_model_set()
    b = CB.export_campus_bundle(
        tmp_path,
        build_campus(s),
        rows(),
        "h18",
        plant=plant,
        model_set=ms,
        variant="aggregated",
    )
    pack = (b.path / "psse_v35" / f"{b.path.name}.dyr").read_text()
    models = sorted(
        {
            ln.split("'")[1]
            for ln in pack.splitlines()
            if "'" in ln
            and ln.split("'")[1] not in DW.DYR_CONTROLS
            and ln.split("'")[1] not in DW.DYR_CONS
        }
    )
    assert models == ["REECA1", "REGCA1", "REPCA1"]


def test_the_bundle_checks_the_new_models_at_its_own_version(monkeypatch, tmp_path):
    monkeypatch.setitem(
        MODEL_PIN, "GGOV1", MODEL_PIN["GGOV1"][:2] + (35,) + MODEL_PIN["GGOV1"][3:]
    )
    with pytest.raises(
        ContractError,
        match="GGOV1 is a PSS/E library model from version 35; not in v33",
    ):
        _gas(tmp_path, prime_mover="gas_turbine")


def test_a_compensator_is_listed_as_missing(tmp_path):
    s = spec()
    s["campus"]["compensation"] = [
        {
            "name": "ST1",
            "bus": "MV2",
            "kind": "statcom",
            "q_mvar": {"value": 5.0, "source": "assumed"},
        }
    ]
    _, b = bundle(tmp_path, s)
    t = _table(b)
    assert (t.at["ST1", "kind"], t.at["ST1", "status"]) == ("compensator", "missing")
    assert t.at[CB.GRID, "kind"] == "grid"


def test_the_dc_load_sidecar_line_follows_the_load_rows(tmp_path):
    camp, b = bundle(tmp_path / "b")
    line = "The DC load model's electronic-load parameters and their sources are in"
    gfm = pd.read_csv(b.path / "gfm_models.csv")
    grid_id = tuple(
        __import__("json").loads(read(b, "manifest.json"))["event"]["trip_machine"]
    )
    no_load = b.assignment[b.assignment["kind"] != "load"]
    for table, present in ((b.assignment, True), (no_load, False)):
        out = tmp_path / f"README_{present}.md"
        CB._readme(
            out, camp, "h18", grid_id, b.records, b.drafted, gfm, b.omitted, [], table
        )
        assert (line in out.read_text()) is present
