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
import json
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
from gridspine.handoff.hour_reactive import HourReactive, reactive_manifest
from gridspine.ingest.campus import LOAD_KINDS, LoadKind, build_campus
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
    # andes TGOV1 inputs and GridPACK tgov1.hpp split_line[3..9], all atof: no ICON.
    "TGOV1": ((), ("R", "T1", "VMAX", "VMIN", "T2", "T3", "Dt")),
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
    gt_share = 2 / 3 if mover == "combined_cycle" else 1.0
    assert g["r"] == 0.04
    assert g["trate"] == pytest.approx(
        float(camp.units.at["GEN1", "p_mw"]) * gt_share, abs=5e-6
    )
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
        and d["trate"]
        == (
            "campus P_n (MW)"
            if mover == "gas_turbine"
            else "campus P_n (MW) x the gas turbine's share (assumed)"
        )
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


def _kinds(**kinds):
    """The reference campus with these loads' kinds; a load it lacks is a copy of DC_LOAD."""
    s = spec()
    units = s["campus"]["units"]
    load = units["DC_LOAD"]
    for uid, kind in kinds.items():
        units[uid] = {**load, **({"load_kind": kind} if kind else {})}
    return s


def _hour(s):
    """The reference hour for ``s``: a load it adds draws 1 MW."""
    r = rows()
    more = [{**r[r["unit_id"] == "DC_LOAD"].iloc[0], "unit_id": u, "p_mw": -1.0} for u in s["campus"]["units"]
            if u not in set(r["unit_id"])]
    return pd.concat([r, pd.DataFrame(more)], ignore_index=True)


def _it():
    return _kinds(DC_LOAD="it")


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
    _, b = bundle(tmp_path, _it())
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
    man = json.loads(read(b, "manifest.json"))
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
    _, b = bundle(tmp_path, _it())
    note = _table(b).at["DC_LOAD", "note"]
    assert note.startswith(
        "DC load model (constant-power electronic share): parameters by name in "
        "dc_load_models.csv, record pending (CMLDBLU2: no public parser table"
    )
    text = read(b, "README.md")
    assert f"| DC_LOAD | load | - | pending | {note} |" in text
    assert (
        "The DC load model's electronic-load parameters and their sources are in "
        "dc_load_models.csv, for the IT loads only." in text
    )


def test_the_dc_load_parameters_are_named_and_sourced_per_load(tmp_path):
    _, b = bundle(tmp_path, _it())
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
    source = (
        "name: WECC Composite Load Model Specification (MVS, April 2021), Electronic "
        "Load Model; value: WECC MVS, Interim Data Center Load Representation in the "
        "WECC Composite Load Model, draft, September 2025 (interim), "
        "generic example (assumed)"
    )
    # GK L7: the source's Fel is a whole data centre's, cooling fans beside it
    fel = "Fel 0.90 (assumed) is the source's share of a whole data centre, its cooling fans being the other 0.10; a campus that states cooling as a load of its own counts part of it twice"
    assert dict(zip(t["parameter"], t["source"])) == {
        **dict.fromkeys(("PFel", "Vd1", "Vd2", "frcel"), source),
        "Fel": f"{fel}; {source}",
    }
    assert _table(b).at["DC_LOAD", "note"].endswith(fel)
    assert t["source"].map(CB._placeholder).all()  # a typical value, never "modelled"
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


def test_vd2_must_be_strictly_below_vd1():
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


# --- the load model by load kind (package G, G2) --------------------------------------

NO_MODEL = "static in the .raw, no dynamic model; how it rides through a voltage dip is not represented"


def _files(b):
    return {
        p.relative_to(b.path).as_posix(): p.read_bytes()
        for p in b.path.rglob("*")
        if p.is_file()
    }


@pytest.mark.parametrize("kind", [k for k in LOAD_KINDS if k != "it"])
def test_a_load_of_another_kind_gets_no_load_model_and_names_its_kind(tmp_path, kind):
    _, b = bundle(tmp_path, _kinds(DC_LOAD=kind))
    row = _table(b).loc["DC_LOAD"]
    assert (row["status"], row["records"], row["note"]) == (
        "missing",
        "",
        f"load kind {kind}: {NO_MODEL}",
    )
    man, text = json.loads(read(b, "manifest.json")), read(b, "README.md")
    assert not (b.path / CB.DC_LOAD_CSV).exists()
    assert CB.DC_LOAD_CSV not in man["files"] and CB.DC_LOAD_CSV not in text
    assert man["load_models"] == {
        "DC_LOAD": {"load_kind": kind, "kind_source": "user", "model": None}
    }
    assert "A load with the status missing is a constant load in the .raw." in text


def test_a_load_of_no_stated_kind_says_so_and_is_never_taken_as_it(tmp_path):
    _, b = bundle(tmp_path)  # its name, DC_LOAD, and its bus decide nothing
    assert _table(b).at["DC_LOAD", "note"] == f"load kind not stated: {NO_MODEL}"
    assert json.loads(read(b, "manifest.json"))["load_models"] == {
        "DC_LOAD": {"load_kind": None, "kind_source": None, "model": None}
    }


def test_a_mixed_campus_gives_parameters_to_its_it_loads_only(tmp_path):
    s = _kinds(DC_LOAD="it", IT_2="it", EL1="electrolysis", X=None)
    _, b = bundle(tmp_path, s, _hour(s))
    assert _table(b)["status"][["DC_LOAD", "IT_2", "EL1", "X"]].tolist() == [
        "pending", "pending", "missing", "missing",
    ]  # fmt: skip
    csv = pd.read_csv(b.path / CB.DC_LOAD_CSV)
    assert csv["unit_id"].value_counts().to_dict() == {"DC_LOAD": 5, "IT_2": 5}
    text = read(b, "README.md")
    assert "for the IT loads only." in text and "status missing" in text


def test_the_kind_moves_no_raw_dyr_v35_or_emt_byte(tmp_path):
    a, b = (
        _files(bundle(tmp_path / str(k), _kinds(DC_LOAD=k))[1]) for k in (None, "it")
    )
    assert {f for f in a.keys() | b.keys() if a.get(f) != b.get(f)} == {
        "README.md",
        "manifest.json",
        CB.ASSIGNMENT,
        CB.DC_LOAD_CSV,
    }


def test_the_callers_kinds_fill_in_and_the_campus_files_own_kind_wins(tmp_path):
    given = {"DC_LOAD": "it", "EL1": "it", "OFF": "offices", "NS": "it"}
    s = _kinds(
        DC_LOAD=None,
        EL1="electrolysis",
        OFF={"value": "offices", "source": "template"},
        NS={"value": "not_stated", "source": "user"},
        X=None,
    )
    camp = build_campus(s)
    assert CB.kinds_of_loads(camp, given) == {
        "DC_LOAD": LoadKind("it", "site_facts"),
        "EL1": LoadKind("electrolysis", "user"),
        "OFF": LoadKind("offices", "template"),
        "NS": LoadKind(None, "user"),
        "X": LoadKind(None, None),
    }
    b = CB.export_campus_bundle(tmp_path, camp, _hour(s), "h18", load_kinds=given)
    assert set(pd.read_csv(b.path / CB.DC_LOAD_CSV)["unit_id"]) == {"DC_LOAD"}
    # GK M3: the manifest says of every load what it is and who said so
    assert json.loads(read(b, "manifest.json"))["load_models"] == {
        "DC_LOAD": {"load_kind": "it", "kind_source": "site_facts", "model": "CMLDBLU2", "assumed_fel": 0.9},
        "EL1": {"load_kind": "electrolysis", "kind_source": "user", "model": None},
        "OFF": {"load_kind": "offices", "kind_source": "template", "model": None},
        "NS": {"load_kind": None, "kind_source": "user", "model": None},
        "X": {"load_kind": None, "kind_source": None, "model": None},
    }


@pytest.mark.parametrize("site, used", [("cooling", None), ("it", "it"), (None, "it")])
def test_a_templates_kind_that_the_site_now_contradicts_is_not_used(tmp_path, site, used):
    """GK condition 1: neither kind is used; the source stays as written and the reason names both."""
    s = _kinds(DC_LOAD={"value": "it", "source": "template"})
    given = {"DC_LOAD": site} if site else {}
    b = CB.export_campus_bundle(tmp_path, build_campus(s), rows(), "h18", load_kinds=given)
    model = json.loads(read(b, "manifest.json"))["load_models"]["DC_LOAD"]
    assert (model["load_kind"], model["kind_source"]) == (used, "template")
    assert (b.path / CB.DC_LOAD_CSV).exists() is (used == "it")
    if used:
        assert "contradicts" not in model
        return
    assert model["model"] is None
    assert model["contradicts"] == {"campus_file": "it", "site_facts": "cooling"}
    assert _table(b).at["DC_LOAD", "note"] == (
        "load kind not used, the campus file's template says it and the site's facts say cooling: " + NO_MODEL
    )


def test_a_users_kind_wins_over_a_site_that_says_another(tmp_path):
    s = _kinds(DC_LOAD="it")
    camp = build_campus(s)
    assert CB.kinds_of_loads(camp, {"DC_LOAD": "cooling"}) == {"DC_LOAD": LoadKind("it", "user")}


def test_the_three_ways_to_have_no_kind_stay_apart_and_give_no_parameters(tmp_path):
    """GK condition 4."""
    s = _kinds(
        DC_LOAD=None,
        OPEN={"value": "not_stated", "source": "user"},
        MOVED={"value": "it", "source": "template"},
    )
    given = {"OPEN": "it", "MOVED": "offices"}
    b = CB.export_campus_bundle(tmp_path, build_campus(s), _hour(s), "h18", load_kinds=given)
    assert not (b.path / CB.DC_LOAD_CSV).exists()
    models = json.loads(read(b, "manifest.json"))["load_models"]
    assert {m["load_kind"] for m in models.values()} == {None}
    notes = _table(b)["note"][list(models)]
    assert notes["DC_LOAD"] == f"load kind not stated: {NO_MODEL}"
    assert notes["OPEN"] == f"load kind left open by the user: {NO_MODEL}"
    assert notes["MOVED"].startswith("load kind not used, ")


def test_the_kinds_source_is_no_source_of_a_value():
    """GK condition 2: ``template`` never enters the campus's value list, whose sources are of numbers."""
    camp = build_campus(_kinds(DC_LOAD={"value": "it", "source": "template"}))
    plain = build_campus(spec())
    pd.testing.assert_frame_equal(camp.params, plain.params)
    assert "template" not in set(camp.params["source"]) and camp.assumptions == plain.assumptions


@pytest.mark.parametrize("source", ["user", "template"])
def test_a_stated_it_load_gets_the_model_whoever_stated_it(tmp_path, source):
    _, b = bundle(tmp_path, _kinds(DC_LOAD={"value": "it", "source": source}))
    assert _table(b).at["DC_LOAD", "status"] == "pending"
    assert json.loads(read(b, "manifest.json"))["load_models"] == {
        "DC_LOAD": {"load_kind": "it", "kind_source": source, "model": "CMLDBLU2", "assumed_fel": 0.9}
    }


def test_a_static_load_still_counts_as_open(tmp_path):
    """GK M1: a case with one static load does not read as complete."""
    _, b = bundle(tmp_path, _kinds(DC_LOAD="cooling"))
    assert "missing" in set(_table(b)["status"])
    assert "| DC_LOAD | load | - | missing |" in read(b, "README.md")


@pytest.mark.parametrize(
    "given, match",
    [
        ({"DC_LOAD": "server"}, "unknown load kind 'server'"),
        ({"PV1": "it"}, "not loads of campus"),
        ({"NOPE": "it"}, "not loads of campus"),
    ],
)
def test_a_callers_kind_that_does_not_fit_is_refused(given, match):
    with pytest.raises(ContractError, match=match):
        CB.kinds_of_loads(build_campus(spec()), given)


@pytest.mark.parametrize("kind", ["server", "", None, ["it"], 1, True])
@pytest.mark.parametrize("tagged", [False, True])
def test_a_campus_with_an_unknown_load_kind_is_refused_by_name(kind, tagged):
    s = _kinds(DC_LOAD="it")
    s["campus"]["units"]["DC_LOAD"]["load_kind"] = (
        {"value": kind, "source": "user"} if tagged else kind
    )
    with pytest.raises(ContractError) as e:
        build_campus(s)
    assert str(e.value) == (
        f"units.DC_LOAD.load_kind: unknown load kind {kind!r}; "
        f"allowed {[*LOAD_KINDS, 'not_stated']}"
    )


@pytest.mark.parametrize(
    "stated, words",
    [
        ("x" * 501, "unknown load kind 'xxxxx"),
        ("x" * 60, f"unknown load kind '{'x' * 60}'; "),
        (10**400, "unknown load kind a whole number of about 401 digits; "),
        (2**64, f"unknown load kind {2**64}; "),
        ({"value": {"a": "x" * 9999}, "source": "user"}, "unknown load kind {'a': 'xxxxx"),
        ({"value": "it", "source": "x" * 9999}, "unknown source 'xxxxx"),
        ({"value": "it", "source": [["user"] * 9999]}, "unknown source [['user', 'user', "),
        ({"value": (1,), "source": "user"}, "unknown load kind (1,); "),
        ({}, "nothing else, got neither"),
        ({"value": "it", "x" * 9999: 1}, "nothing else, got 'value', 'xxxxx"),
        ({c: 1 for c in "abcd"}, "nothing else, got 'a', 'b', 'c', 'd'"),
        ({i: 1 for i in range(9999)}, "nothing else, got 0, 1, 2, 3, 9995 more"),
    ],
)
def test_a_refused_load_kind_is_named_in_short(stated, words):
    s = _kinds(DC_LOAD="it")
    s["campus"]["units"]["DC_LOAD"]["load_kind"] = stated
    with pytest.raises(ContractError) as e:
        build_campus(s)
    text = str(e.value)
    assert text.startswith("units.DC_LOAD.load_kind: ") and words in text + "; "
    assert len(text) < 300


@pytest.mark.parametrize(
    "kind, match",
    [
        ({"value": "it", "source": "assumed"}, r"unknown source 'assumed'; allowed \['template', 'user'\]"),
        ({"value": "it", "source": ["user"]}, "unknown source"),
        ({"value": "it"}, "needs a value and a source"),
        ({"source": "user"}, "needs a value and a source"),
        ({}, "needs a value and a source"),
        ({"value": "it", "source": "user", "note": "x"}, "needs a value and a source"),
        ({"value": "not_stated", "source": "template"}, "only the user can state"),
    ],
)
def test_a_malformed_load_kind_is_refused(kind, match):
    s = _kinds(DC_LOAD="it")
    s["campus"]["units"]["DC_LOAD"]["load_kind"] = kind
    with pytest.raises(ContractError, match=rf"units\.DC_LOAD\.load_kind: .*{match}"):
        build_campus(s)


@pytest.mark.parametrize("unit", ["PV1", "BESS1", "GEN1"])
def test_only_a_load_may_state_a_load_kind(unit):
    s = spec()
    s["campus"]["units"][unit]["load_kind"] = "it"
    with pytest.raises(
        ContractError, match=rf"units\.{unit}\.load_kind: only a load has a load kind"
    ):
        build_campus(s)


def test_the_bundle_checks_the_dc_load_set(tmp_path, monkeypatch):
    monkeypatch.setitem(CB.DC_LOAD_PARAMS, "Vd2", 0.9)
    with pytest.raises(ContractError, match="must be below Vd1"):
        bundle(tmp_path)


#: master 3cb8c91b, the reference campus without its load (recorded before DC 48 PR2).
#: DC 47 issue 83 re-recorded manifest.json: the PSS/E pack's manifest it embeds states each genset's ZX
#: (recomputed with DC 50 PR-1 merged).
#: README.md and manifest.json re-recorded: they say that the hour is before its reactive correction.
NO_LOAD_MASTER_SHA256 = {
    "README.md": "060d1b589eb9d9656a8e5fc761e0a6c7178aeb4556f2d505903f0c25caf97995",
    "manifest.json": "1d79c94f6f85b71fef86ecde661972bf9f327c49f5b9732854c9c9d7aacd7119",  # DC 50 PR-1: the EMT data_hash (network files; commits 8a25f1f2, 5b04f9a6, be364467, eb8a03b4)
    "model_assignment.csv": "779d62a8f50647b6d23a9e2412cd92cd2f8a41587af66a1900018c984bf01d32",
    "gfm_models.csv": "bac9e6eabd15162aba26ea15de2cf27d491c150b9b20127dec64e1c743f86077",
}


def test_a_campus_without_loads_gets_no_sidecar_and_is_as_on_master(tmp_path):
    s = spec()
    del s["campus"]["units"]["DC_LOAD"]
    r = rows()
    _, b = bundle(tmp_path, s, r[r["unit_id"] != "DC_LOAD"])
    assert not (b.path / CB.DC_LOAD_CSV).exists()
    assert CB.DC_LOAD_CSV not in json.loads(read(b, "manifest.json"))["files"]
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
    # Swap the dict, not `delitem`: undoing a delete re-inserts "kpv" at the end,
    # which reorders gfm_models.csv for every later test in the process.
    monkeypatch.setattr(
        CB, "REGFM_A1_EXAMPLE", {k: v for k, v in CB.REGFM_A1_EXAMPLE.items() if k != "kpv"}
    )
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
    assert (
        in_readme
        == set(t.index[t["status"] == "placeholder"])
        == {"PV1", "GEN1", "GEN1_ST"}
    )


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
    camp, b = bundle(tmp_path / "b", _it())
    line = "The DC load model's electronic-load parameters and their sources are in"
    gfm = pd.read_csv(b.path / "gfm_models.csv")
    grid_id = tuple(json.loads(read(b, "manifest.json"))["event"]["trip_machine"])
    no_load = b.assignment[b.assignment["kind"] != "load"]
    hour_state = reactive_manifest("h18", HourReactive())
    for table, present in ((b.assignment, True), (no_load, False)):
        out = tmp_path / f"README_{present}.md"
        CB._readme(
            out, camp, "h18", grid_id, b.records, b.drafted, gfm, b.omitted, [], table, hour_state
        )
        assert (line in out.read_text()) is present


# --- the combined-cycle steam turbine (GK A D4) ------------------------------------
#
# Golden RAW and SEQ fixtures from master e5904fe2389fea9788ccdfe01837b40977d107c8,
# where the RAW did not depend on the prime mover: a reciprocating, gas-turbine
# or combined-cycle genset wrote the same bytes.

#: The reference genset's line in the golden RAW (bus 3, 5 MW of 12.5 MVA in h18).
_GEN1_RAW = "3,'1 ',     5.000,"


def _sections(text, start):
    """The RAW's lines, and the index of the first line starting with ``start``."""
    lines = text.splitlines()
    (i,) = [n for n, ln in enumerate(lines) if ln.startswith(start)]
    return lines, i


@pytest.mark.parametrize("mover", ["reciprocating", "gas_turbine"])
def test_a_pack_without_a_combined_cycle_unit_keeps_masters_raw_and_seq(
    tmp_path, mover
):
    _, b = _gas(tmp_path, prime_mover=mover)
    case = b.path.name
    assert (b.path / f"{case}.raw").read_bytes() == (
        DATA / "campus_bundle.raw"
    ).read_bytes()
    v35 = b.path / "psse_v35"
    assert (v35 / f"{case}.raw").read_bytes() == (
        DATA / "campus_bundle_psse_v35.raw"
    ).read_bytes()
    assert (v35 / f"{case}.seq").read_bytes() == (
        DATA / "campus_bundle_psse_v35.seq"
    ).read_bytes()


@pytest.mark.parametrize("raw", ["campus_bundle.raw", "campus_bundle_psse_v35.raw"])
def test_a_combined_cycle_unit_becomes_a_gas_and_a_steam_machine_at_its_bus(
    tmp_path, raw
):
    _, b = _gas(tmp_path, prime_mover="combined_cycle")
    case = b.path.name
    mine = (b.path / ("psse_v35" if "v35" in raw else "") / f"{case}.raw").read_text()
    gold, i = _sections((DATA / raw).read_text(), _GEN1_RAW)
    # The GT keeps two thirds of the dispatch and of MBASE; the ST, the next
    # machine ID at the same bus, the third. Every other line is master's.
    gt = (
        gold[i]
        .replace("     5.000,", "     3.333,")
        .replace("   12.500,", "    8.333,")
    )
    st = (
        gold[i]
        .replace("3,'1 ',", "3,'2 ',")
        .replace("     5.000,", "     1.667,")
        .replace("   12.500,", "    4.167,")
    )
    assert gt != gold[i] and st != gold[i]
    assert mine.splitlines() == gold[:i] + [gt, st] + gold[i + 1 :]


def test_the_split_shares_add_up_and_cite_their_source():
    assert UP.CC_ST_SHARE == pytest.approx(1 / 3)
    assert (
        UP.CC_ST_SHARE_SOURCE.endswith("(assumed)")
        and "one third" in UP.CC_ST_SHARE_SOURCE
    )


def test_a_combined_cycle_steam_turbine_follows_its_gas_turbine_through_a_lag(tmp_path):
    camp, b = _gas(tmp_path, prime_mover="combined_cycle")
    heads = [_parse(ln)[:3] for ln in _dyr(b)]
    assert [h for h in heads if h[0] == 3] == [
        (3, "GENSAL", "1"),
        (3, "GGOV1", "1"),
        (3, "SEXS", "1"),
        (3, "GENSAL", "2"),
        (3, "TGOV1", "2"),
        (3, "SEXS", "2"),
    ]
    g, t = _record(b, "GGOV1"), _record(b, "TGOV1")
    assert g["trate"] == pytest.approx(10.0 * 2 / 3, abs=5e-6)
    # No free droop: the ST's R is its GT's, its limits the GT's valve limits,
    # converted from its P_n to its MBASE (10 MW of 12.5 MVA).
    assert (g["r"], g["vmax"], g["vmin"]) == (0.04, 1.0, 0.15)
    assert (t["r"], t["vmax"], t["vmin"]) == (0.05, 0.8, 0.12)
    assert (t["t1"], t["t2"], t["t3"], t["dt"]) == (30.0, 1.0, 1.0, 0.0)
    d = b.drafted[b.drafted["unit"] == "GEN1_ST"]
    src = d[d["record"] == "TGOV1"].set_index("param")["source"]
    assert src["t1"] == UP.PLACEHOLDER
    assert all(src[k].endswith("(assumed)") for k in ("r", "vmax", "vmin"))
    gs = d[d["record"] == "GENSAL"].set_index("param")["source"]
    assert all(s.endswith("(assumed)") for s in gs)
    gt = b.drafted[(b.drafted["unit"] == "GEN1") & (b.drafted["record"] == "GENSAL")]
    st = d[d["record"] == "GENSAL"]
    assert list(st["value"]) == list(gt["value"])  # per unit on each machine's own base
    assert b.records["TGOV1"] == 1 and b.records["GENSAL"] == 2
    assert (
        "GEN1_ST" not in camp.units.index
    )  # the split is the bundle's, not the campus's


def test_an_isochronous_combined_cycle_blocks_its_steam_turbine(tmp_path):
    _, b = _gas(tmp_path, prime_mover="combined_cycle", governor="isochronous")
    t = _record(b, "TGOV1")
    assert t["vmax"] == t["vmin"] == pytest.approx(1.667 / 4.167, abs=1e-3)
    assert t["r"] == CB.ISO_DROOP
    src = b.drafted[(b.drafted["unit"] == "GEN1_ST") & (b.drafted["record"] == "TGOV1")]
    src = src.set_index("param")["source"]
    assert "blocked" in src["vmax"] and src["vmax"].endswith("(assumed)")


def test_the_steam_turbine_has_its_own_assignment_row(tmp_path):
    _, b = _gas(tmp_path, prime_mover="combined_cycle")
    t = _table(b)
    assert list(t.index[t["kind"] == "genset"]) == ["GEN1", "GEN1_ST"]
    assert (t.at["GEN1_ST", "records"], t.at["GEN1_ST", "status"]) == (
        "GENSAL TGOV1 SEXS",
        "placeholder",
    )
    assert "steam turbine of combined-cycle GEN1" in t.at["GEN1_ST", "note"]
    assert "TGOV1 " in t.at["GEN1_ST", "note"]
    text = read(b, "README.md")
    assert "| GEN1_ST | genset | GENSAL TGOV1 SEXS | placeholder |" in text
    assert CB.LEDGER_CC in text and "not modelled" not in CB.LEDGER_CC
    assert "A combined-cycle unit has two rows" in text


def test_the_steam_turbine_line_is_stated_only_with_a_combined_cycle_unit(tmp_path):
    _, b = _gas(tmp_path, prime_mover="gas_turbine")
    assert "A combined-cycle unit has two rows" not in read(b, "README.md")


def test_a_combined_cycle_unit_leaves_the_emt_pack_as_it_was(tmp_path):
    _, a = _gas(tmp_path / "a", prime_mover="gas_turbine")
    _, b = _gas(tmp_path / "b", prime_mover="combined_cycle")
    files = sorted(
        p.relative_to(a.path) for p in (a.path / "emt").rglob("*") if p.is_file()
    )
    assert files == sorted(
        p.relative_to(b.path) for p in (b.path / "emt").rglob("*") if p.is_file()
    )
    for f in files:
        assert (a.path / f).read_bytes() == (b.path / f).read_bytes(), f


def test_a_steam_turbine_name_already_taken_is_refused():
    s = spec(gen_island=genset() | {"prime_mover": "combined_cycle"})
    other = {k: v for k, v in s["campus"]["units"]["GEN1"].items() if k != "island"}
    s["campus"]["units"]["GEN1_ST"] = other
    with pytest.raises(
        ContractError, match="'GEN1_ST', a name the campus already uses"
    ):
        CB._split_combined_cycle(build_campus(s))


def test_the_steam_turbine_takes_its_units_sequence_values_per_unit(tmp_path):
    _, b = _gas(tmp_path, prime_mover="combined_cycle")
    mine = (b.path / "psse_v35" / f"{b.path.name}.seq").read_text().splitlines()
    gold, i = _sections((DATA / "campus_bundle_psse_v35.seq").read_text(), "3,'1 ',")
    assert (
        mine == gold[: i + 1] + [gold[i].replace("3,'1 ',", "3,'2 ',")] + gold[i + 1 :]
    )


def _cc_campus():
    return build_campus(spec(gen_island=genset() | {"prime_mover": "combined_cycle"}))


def test_the_split_scales_rating_and_dispatch_and_nothing_else():
    camp = _cc_campus()
    split = CB._split_combined_cycle(camp)
    u, p = split.units, split.params.set_index(["element", "param"])
    assert u.loc[
        ["GEN1", "GEN1_ST"], ["p_mw", "s_mva"]
    ].values.ravel().tolist() == pytest.approx(
        [10 * 2 / 3, 12.5 * 2 / 3, 10 / 3, 12.5 / 3]
    )
    for el, share in (("GEN1", 2 / 3), ("GEN1_ST", 1 / 3)):
        assert (
            p.at[(el, "p_mw"), "value"],
            p.at[(el, "s_mva"), "value"],
        ) == pytest.approx((10 * share, 12.5 * share))
        assert p.at[(el, "s_mva"), "source"] == UP.CC_ST_SHARE_SOURCE
        assert p.at[(el, "xd_pp"), "value"] == 0.15  # per unit: unchanged
    head = split.params.iloc[: len(camp.params)]
    keep = camp.params["element"] != "GEN1"
    pd.testing.assert_frame_equal(
        head[keep], camp.params[keep]
    )  # every other element's rows as they were
    assert split.island["units"]["GEN1_ST"][CB._STEAM_OF] == "GEN1"
    assert "prime_mover" not in split.island["units"]["GEN1_ST"]
    assert list(camp.net.sgen["name"]) == [
        "BESS1",
        "PV1",
        "GEN1",
    ]  # the input is not touched
    assert camp.units.at["GEN1", "p_mw"] == 10.0


def test_a_campus_without_a_combined_cycle_unit_is_not_split():
    camp = build_campus(spec())
    assert CB._split_combined_cycle(camp) is camp


def test_a_combined_cycle_unit_missing_from_the_network_is_refused():
    camp = _cc_campus()
    camp.net.sgen = camp.net.sgen[camp.net.sgen["name"] != "GEN1"]
    with pytest.raises(
        ContractError, match="expected one machine in the network, found 0"
    ):
        CB._split_combined_cycle(camp)


def test_a_blocked_steam_turbine_holds_its_scaled_dispatch():
    camp = CB._split_combined_cycle(_cc_campus())
    camp.net.sgen.loc[camp.net.sgen["name"] == "GEN1_ST", "scaling"] = 0.5
    f = CB._steam_governor(camp, "GEN1_ST", "GEN1", True, 0.0, 4.0)
    assert f["vmax"][0] == f["vmin"][0] == pytest.approx(10 / 3 * 0.5 / 4.0)


# --- GK A (57) plan conditions C1, C2, C5 --------------------------------------


def _pv_after_gen1_on_its_bus(mover):
    """The reference campus with PV1 moved to GEN1's bus and listed after it."""
    s = spec(gen_island=genset() | {"prime_mover": mover})
    units = s["campus"]["units"]
    pv = units.pop("PV1")
    units["PV1"] = pv | {"bus": units["GEN1"]["bus"]}
    return s


def _gen_lines(b, v35=False):
    text = (b.path / ("psse_v35" if v35 else "") / f"{b.path.name}.raw").read_text()
    lines, i = _sections(text, "0 / END OF FIXED SHUNT DATA")
    _, j = _sections(text, "0 / END OF GENERATOR DATA")
    return lines[i + 1 : j]


@pytest.mark.parametrize("v35", [False, True])
def test_no_other_machine_on_the_bus_changes_its_line_or_id(tmp_path, v35):
    _, a = bundle(tmp_path / "a", _pv_after_gen1_on_its_bus("gas_turbine"))
    _, b = bundle(tmp_path / "b", _pv_after_gen1_on_its_bus("combined_cycle"))
    before, after = _gen_lines(a, v35), _gen_lines(b, v35)
    gt = [n for n, ln in enumerate(before) if ln.startswith("3,'1 ',")]
    assert len(gt) == 1 and before[gt[0] + 1].startswith(
        "3,'2 ',"
    )  # PV1, after GEN1 on bus 3
    assert len(after) == len(before) + 1
    for n, ln in enumerate(before):
        if n != gt[0]:
            assert after[n] == ln  # PV1 keeps ID 2 and its line
    assert after[gt[0]] != before[gt[0]] and after[-1].startswith(
        "3,'3 ',"
    )  # the ST, last, ID 3


def _raw_machine(line):
    f = [x.strip() for x in line.split(",")]
    return {"p": float(f[2]), "q": float(f[3]), "mbase": float(f[8])}


def test_the_split_conserves_dispatch_inertia_and_fault_infeed(tmp_path):
    _, a = _gas(tmp_path / "a", prime_mover="gas_turbine")
    _, b = _gas(tmp_path / "b", prime_mover="combined_cycle")
    (whole,) = [_raw_machine(ln) for ln in _gen_lines(a) if ln.startswith("3,")]
    parts = [_raw_machine(ln) for ln in _gen_lines(b) if ln.startswith("3,")]
    assert len(parts) == 2
    for k in ("p", "q", "mbase"):
        assert sum(m[k] for m in parts) == pytest.approx(whole[k], abs=2e-3), k
    gensal = {
        (num, mid): dict(zip(DW.DYR_CONS["GENSAL"], map(float, tok)))
        for num, name, mid, tok in map(_parse, _dyr(b))
        if name == "GENSAL" and num == 3
    }
    (g0,) = [
        dict(zip(DW.DYR_CONS["GENSAL"], map(float, tok)))
        for num, name, _, tok in map(_parse, _dyr(a))
        if name == "GENSAL" and num == 3
    ]
    machines = list(zip([gensal[(3, "1")], gensal[(3, "2")]], parts))
    assert sum(g["h_s"] * m["mbase"] for g, m in machines) == pytest.approx(
        g0["h_s"] * whole["mbase"], rel=1e-3
    )
    assert sum(m["mbase"] / g["xd_pp"] for g, m in machines) == pytest.approx(
        whole["mbase"] / g0["xd_pp"], rel=1e-3
    )


def test_the_split_conserves_the_sequence_infeed(tmp_path):
    _, b = _gas(tmp_path, prime_mover="combined_cycle")
    seq = (b.path / "psse_v35" / f"{b.path.name}.seq").read_text().splitlines()
    rows = [ln.split(",") for ln in seq if ln.startswith("3,")]
    assert len(rows) == 2 and rows[0][2:] == rows[1][2:]  # the same per-unit impedances
    parts = [_raw_machine(ln) for ln in _gen_lines(b) if ln.startswith("3,")]
    # per unit on each machine's base: the infeed MBASE / Z sums to the unit's
    assert sum(m["mbase"] for m in parts) == pytest.approx(12.5, abs=2e-3)


def test_an_unknown_tgov1_field_is_refused():
    values = {k: v for k, (v, _) in UP.control_set("TGOV1").items()} | {"pmax": 1.0}
    with pytest.raises(ContractError, match="pmax"):
        format_record(3, "2", "TGOV1", values)


@pytest.mark.parametrize(
    "share", [0.0, 1.0, -0.1, 1.5, float("nan"), float("inf"), "0.3", 1]
)
def test_a_steam_turbine_share_outside_zero_one_is_refused(monkeypatch, share):
    monkeypatch.setattr(CB, "CC_ST_SHARE", share)
    with pytest.raises(ContractError, match="must be a number in \\(0, 1\\)"):
        CB._split_combined_cycle(_cc_campus())


@pytest.mark.parametrize(
    "col,value",
    [
        ("sn_mva", 0.0),
        ("sn_mva", -1.0),
        ("sn_mva", float("nan")),
        ("sn_mva", float("inf")),
    ],
)
def test_a_combined_cycle_unit_without_a_rating_to_split_is_refused(col, value):
    camp = _cc_campus()
    camp.net.sgen.loc[camp.net.sgen["name"] == "GEN1", col] = value
    with pytest.raises(ContractError, match="never a zero-MBASE machine"):
        CB._split_combined_cycle(camp)


@pytest.mark.parametrize("p_n", [0.0, float("nan"), float("inf")])
def test_a_combined_cycle_unit_without_a_rated_power_is_refused(p_n):
    camp = _cc_campus()
    camp.units.at["GEN1", "p_mw"] = p_n
    with pytest.raises(ContractError, match="never a zero-MBASE machine"):
        CB._split_combined_cycle(camp)


def test_the_steam_turbines_genrou_stand_in_is_disclosed(tmp_path):
    _, b = _gas(tmp_path, prime_mover="combined_cycle")
    text = read(b, "README.md")
    # the model-assignment view words the note by this exact prefix (CampusModelAssignment.noteWords)
    assert (
        _table(b)
        .at["GEN1_ST", "note"]
        .startswith(
            "steam turbine of combined-cycle GEN1; GENSAL for a round-rotor GENROU (assumed); typical or assumed values: "
        )
    )
    assert "no generic set exists (assumed)" in CB.LEDGER_CC and CB.LEDGER_CC in text
    assert "The EMT pack keeps the unit as one machine" in text


# --- GK A (57) review N1-N4 ----------------------------------------------------


def test_the_split_scales_finite_q_limits_and_q_dispatch():
    camp = _cc_campus()
    at = camp.net.sgen["name"] == "GEN1"
    camp.net.sgen.loc[at, ["q_mvar", "max_q_mvar", "min_q_mvar"]] = [3.0, 6.0, -4.5]
    sg = CB._split_combined_cycle(camp).net.sgen.set_index("name")
    assert sg.loc[
        "GEN1", ["q_mvar", "max_q_mvar", "min_q_mvar"]
    ].tolist() == pytest.approx([2.0, 4.0, -3.0])
    assert sg.loc[
        "GEN1_ST", ["q_mvar", "max_q_mvar", "min_q_mvar"]
    ].tolist() == pytest.approx([1.0, 2.0, -1.5])


def test_a_combined_cycle_campus_through_plant_and_ratings_counts_the_st_once(tmp_path):
    from gridspine.handoff.test_battery import PackRatings

    plant, ms = _plant_and_model_set()
    r = PackRatings(90.0, 99.0, "plant nameplate (test)", "a" * 64)
    camp = build_campus(spec(gen_island=genset() | {"prime_mover": "combined_cycle"}))
    b = CB.export_campus_bundle(
        tmp_path / "wired",
        camp,
        rows(),
        "h18",
        plant=plant,
        model_set=ms,
        variant="aggregated",
        ratings=r,
    )
    _, plain = _gas(tmp_path / "plain", prime_mover="combined_cycle")
    case = b.path.name
    v35, v35_plain = b.path / "psse_v35", plain.path / "psse_v35"
    # plant= and ratings= add the plant's records and ratings, never a machine: the RAW and seq are the plain CC's
    for ext in ("raw", "seq"):
        assert (v35 / f"{case}.{ext}").read_bytes() == (
            v35_plain / f"{case}.{ext}"
        ).read_bytes(), ext
    dyr = (v35 / f"{case}.dyr").read_text()
    assert (
        dyr.count("'TGOV1'") == 1
        and dyr.count("'GGOV1'") == 1
        and dyr.count("'GENSAL'") == 2
    )
    assert dyr.count("'REPCA1'") == 1
    man = json.loads((v35 / "manifest.json").read_text())
    assert {k: man[k] for k in r.as_dict()} == r.as_dict()
    assert _table(b).equals(_table(plain))


def test_the_ledger_derives_the_split_and_states_the_st_limits_basis(tmp_path):
    assert "split 2:1 by rating and dispatch" in CB.LEDGER_CC
    assert CB._CC_RATIO == 2
    _, b = _gas(tmp_path, prime_mover="combined_cycle")
    text = read(b, "README.md")
    assert CB.LEDGER_CC_LIMITS in text
    assert "per unit of the gas turbine's Trate" in CB.LEDGER_CC_LIMITS
    assert "(assumed) and converted to its MBASE" in CB.LEDGER_CC_LIMITS
    _, g = _gas(tmp_path / "gt", prime_mover="gas_turbine")
    assert CB.LEDGER_CC_LIMITS not in read(g, "README.md")
