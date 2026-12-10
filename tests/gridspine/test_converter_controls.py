"""
DC 10: each converter's control mode (GFM droop / GFM VSM / GFL) and tuned
parameters reach PSCAD and PowerFactory in ``converter_controls.csv``, read
back here from the EMT pack, the campus bundle and the PowerFactory export.
The PSS/E REGFM records stay out of the .dyr (owner decision I8).

Every parameter and unit has its own value (GK A D10-7), so a swapped
column or row changes a literal.
"""

import dataclasses
import hashlib
import io
import json
import math

import pandas as pd
import pytest

from gridspine.drivers.campus_study import powerfactory_campus
from gridspine.handoff import converter_controls as CC
from gridspine.handoff.campus_bundle import export_campus_bundle
from gridspine.handoff.emt_pack import write_emt_pack
from gridspine.ingest.campus import build_campus
from gridspine.readback.results import DGS_NAMES_CSV
from gridspine.schema.contracts import ContractError
from tests.gridspine.test_harmonics_campus import _hub, _run
from tests.gridspine.test_island_flow import spec as island_spec
from tests.gridspine.test_island_sc import two_converters
from tests.gridspine.test_island_schema import t, ups
from tests.gridspine.test_powerfactory_campus import _hour

MODES = {"B1": "GFM droop", "B2": "GFL", "B3": "GFM VSM"}


def three_spec():
    """B1 GFM droop (bess), B2 GFL (pv), B3 GFM VSM (bess); distinct values throughout."""
    s = two_converters("gfl")
    units = s["campus"]["units"]
    units["B1"].update(p_mw=t(20.0), s_mva=t(22.0))
    units["B1"]["island"] = {
        "control": "gfm_droop", "pf_rated": t(0.95), "droop_pct": t(3.1, "datasheet"),
        "q_droop_pct": t(2.7), "tau_f_s": t(0.13), "i_max_pu": t(1.45, "measured"),
        "k_gfm_min": t(1.05),
    }  # fmt: skip
    units["B2"].update(p_mw=t(15.0), s_mva=t(16.5))
    units["B3"] = {
        "kind": "bess", "bus": "A", "p_mw": t(12.0), "e_mwh": t(9.0), "s_mva": t(13.2),
        "k_sc": t(1.1), "rx_sc": t(0.1),
        "island": {
            "control": "gfm_vsm", "pf_rated": t(0.95), "droop_pct": t(5.3), "q_droop_pct": t(6.2),
            "H_v_s": t(4.4, "datasheet"), "i_max_pu": t(1.35), "k_gfm_min": t(0.85),
        },
    }  # fmt: skip
    return s


def three_modes():
    return build_campus(three_spec())


def read(text) -> pd.DataFrame:
    return pd.read_csv(io.StringIO(text), keep_default_na=False).set_index("element")


def test_the_table_carries_each_converters_mode_and_its_island_values():
    t_ = read(CC.csv_text(three_modes()))
    assert list(t_.columns) == list(CC.COLUMNS[1:])
    assert t_["mode"].to_dict() == MODES
    assert t_["control"].to_dict() == {
        "B1": "gfm_droop",
        "B2": "gfl_pq",
        "B3": "gfm_vsm",
    }
    assert t_["kind"].to_dict() == {"B1": "bess", "B2": "pv", "B3": "bess"}
    assert t_["bus"].to_dict() == {"B1": "PCC", "B2": "A", "B3": "A"}
    assert t_["p_n_mw [MW]"].to_dict() == {"B1": 20.0, "B2": 15.0, "B3": 12.0}
    assert t_["s_mva [MVA]"].to_dict() == {"B1": 22.0, "B2": 16.5, "B3": 13.2}
    want = {
        "B1": {"droop_pct [%]": 3.1, "H_v_s [s]": "", "i_max_pu [pu]": 1.45, "q_droop_pct [%]": 2.7,
               "tau_f_s [s]": 0.13, "k_gfm_min [pu]": 1.05},
        "B2": {"droop_pct [%]": "", "H_v_s [s]": "", "i_max_pu [pu]": "", "q_droop_pct [%]": "",
               "tau_f_s [s]": "", "k_gfm_min [pu]": ""},
        "B3": {"droop_pct [%]": 5.3, "H_v_s [s]": 4.4, "i_max_pu [pu]": 1.35, "q_droop_pct [%]": 6.2,
               "tau_f_s [s]": "", "k_gfm_min [pu]": 0.85},
    }  # fmt: skip
    for uid, cols in want.items():
        assert {c: t_.at[uid, c] for c in cols} == {
            c: str(v) for c, v in cols.items()
        }, uid  # text: the CSV cells
    # the source is the campus tag as written (an assumed tuning stays assumed)
    assert t_.at["B1", "droop_pct source"] == "campus (datasheet)"
    assert t_.at["B1", "i_max_pu source"] == "campus (measured)"
    assert t_.at["B1", "q_droop_pct source"] == "campus (assumed)"
    assert t_.at["B3", "H_v_s source"] == "campus (datasheet)"
    assert t_.at["B1", "H_v_s source"] == "" and t_.at["B2", "i_max_pu source"] == ""


def test_a_gfl_current_limit_the_campus_holds_is_carried():
    camp = three_modes()
    extra = pd.DataFrame(
        [{"element": "B2", "param": "i_max_pu", "value": 1.15, "source": "datasheet"}]
    )
    camp = dataclasses.replace(
        camp, params=pd.concat([camp.params, extra], ignore_index=True)
    )
    t_ = read(CC.csv_text(camp))
    assert (
        t_.at["B2", "i_max_pu [pu]"] == 1.15
        and t_.at["B2", "i_max_pu source"] == "campus (datasheet)"
    )
    assert t_.at["B2", "droop_pct [%]"] == ""


def test_a_converter_without_island_data_is_not_held():
    s = three_spec()
    del s["campus"]["units"]["B2"]["island"]
    t_ = read(CC.csv_text(build_campus(s)))
    assert t_.at["B2", "mode"] == "not held" and t_.at["B2", "control"] == ""
    assert t_.at["B1", "mode"] == "GFM droop"


def test_a_ups_is_not_a_row():
    s = island_spec()
    s["campus"]["units"]["UPS1"] = {
        "kind": "ups", "bus": "MV2", "p_mw": t(5.0), "e_mwh": t(2.0), "s_mva": t(6.0),
        "island": {**ups(), "it_load": ["DC_LOAD"]},
    }  # fmt: skip
    t_ = read(CC.csv_text(build_campus(s)))
    assert "UPS1" not in t_.index and {"BESS1", "PV1"} <= set(t_.index)


def without(camp, uid, param):
    p = camp.params
    return dataclasses.replace(
        camp, params=p[~((p["element"] == uid) & (p["param"] == param))]
    )


def test_a_gfm_parameter_the_campus_does_not_hold_is_refused():
    with pytest.raises(ContractError, match=r"B3 \(bess\): GFM VSM needs H_v_s"):
        CC.converter_controls(without(three_modes(), "B3", "H_v_s"))
    with pytest.raises(ContractError, match=r"B1 \(bess\): GFM droop needs tau_f_s"):
        CC.converter_controls(without(three_modes(), "B1", "tau_f_s"))


def test_an_unknown_control_is_refused_by_unit_kind_and_field():
    camp = three_modes()
    camp.island["units"]["B2"] = dict(camp.island["units"]["B2"], control="gfl_magic")
    with pytest.raises(ContractError, match=r"B2 \(pv\): island control 'gfl_magic'"):
        CC.converter_controls(camp)
    camp.island["units"]["B2"] = {
        k: v for k, v in camp.island["units"]["B2"].items() if k != "control"
    }
    with pytest.raises(
        ContractError, match=r"B2 \(pv\): its island entry has no control field"
    ):
        CC.converter_controls(camp)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, True, "1.2"])
def test_a_value_that_is_not_a_finite_number_is_refused(bad):
    camp = three_modes()
    p = camp.params.copy()
    p["value"] = p["value"].astype(object)
    p.loc[(p["element"] == "B3") & (p["param"] == "droop_pct"), "value"] = bad
    with pytest.raises(
        ContractError, match=r"B3 \(bess\): droop_pct = .* is not a finite number"
    ):
        CC.converter_controls(dataclasses.replace(camp, params=p))
    units = camp.units.copy().astype({"s_mva": object})
    units.at["B1", "s_mva"] = bad
    with pytest.raises(
        ContractError, match=r"B1 \(bess\): s_mva = .* is not a finite number"
    ):
        CC.converter_controls(dataclasses.replace(camp, units=units))


def test_the_same_campus_writes_the_same_bytes_and_one_change_moves_the_hash(tmp_path):
    a = write_emt_pack(tmp_path / "a", three_modes())
    b = write_emt_pack(tmp_path / "b", three_modes())
    assert (a.path / CC.CSV).read_bytes() == (b.path / CC.CSV).read_bytes()
    assert a.manifest["files"][CC.CSV] == b.manifest["files"][CC.CSV]
    assert a.manifest["data_hash"] == b.manifest["data_hash"]
    s = three_spec()
    s["campus"]["units"]["B3"]["island"]["H_v_s"] = t(4.5, "datasheet")
    c = write_emt_pack(tmp_path / "c", build_campus(s))
    assert c.manifest["files"][CC.CSV] != a.manifest["files"][CC.CSV]
    assert c.manifest["data_hash"] != a.manifest["data_hash"]
    assert ",0.13," in (a.path / CC.CSV).read_text()  # FLOAT_FORMAT, not repr noise


def test_the_emt_pack_carries_the_table_hashed_and_named_in_its_readme(tmp_path):
    camp = three_modes()
    p = write_emt_pack(tmp_path, camp)
    on_disk = (p.path / CC.CSV).read_bytes()
    assert on_disk.decode() == CC.csv_text(camp)
    assert read(on_disk.decode())["mode"].to_dict() == MODES
    assert p.manifest["files"][CC.CSV] == hashlib.sha256(on_disk).hexdigest()
    readme = (p.path / "README.md").read_text()
    assert CC.TABLE_DOC in readme and "owner decision I8" in readme


def test_the_bundle_keeps_regfm_out_of_the_dyr_and_says_why(tmp_path):
    camp = three_modes()
    rows = pd.DataFrame(
        {"unit_id": ["B1", "B2", "B3"], "p_mw": [5.0, 10.0, 5.0], "status": [1, 1, 1]}
    )
    b = export_campus_bundle(tmp_path, camp, rows, "h1")
    assert "REGFM" not in next(b.path.glob("*.dyr")).read_text()
    gfm = pd.read_csv(b.path / "gfm_models.csv")
    assert set(gfm["unit_id"]) == {"B1", "B3"}  # the PSS/E path keeps its by-name table
    readme = (b.path / "README.md").read_text()
    assert "## Converter control" in readme and "owner decision I8" in readme
    assert read((b.path / "emt" / CC.CSV).read_text())["mode"].to_dict() == MODES


def _pf_edit(spec):
    """The PowerFactory fixture's BESS as GFM VSM and its PV as GFL, distinct values."""
    u = spec["campus"]["units"]
    u["BESS"]["island"] = {
        "control": "gfm_vsm", "pf_rated": t(0.95), "droop_pct": t(3.7), "q_droop_pct": t(2.9),
        "H_v_s": t(6.1, "datasheet"), "i_max_pu": t(1.25), "k_gfm_min": t(0.95),
    }  # fmt: skip
    u["PV"]["island"] = {"control": "gfl_pq", "pf_rated": t(0.95)}


#: The PowerFactory table for that campus, as literal bytes (FLOAT_FORMAT included).
PF_CSV = (
    "element,dgs_name,kind,bus,p_n_mw [MW],s_mva [MVA],control,mode,droop_pct [%],droop_pct source,"
    "H_v_s [s],H_v_s source,i_max_pu [pu],i_max_pu source,q_droop_pct [%],q_droop_pct source,"
    "tau_f_s [s],tau_f_s source,k_gfm_min [pu],k_gfm_min source\n"
    "BESS,BESS,bess,MV,10,10.5263157895,gfm_vsm,GFM VSM,3.7,campus (assumed),6.1,campus (datasheet),"
    "1.25,campus (assumed),2.9,campus (assumed),,,0.95,campus (assumed)\n"
    "PV,PV,pv,MV,20,21.0526315789,gfl_pq,GFL,,,,,,,,,,,,\n"
)


def test_the_powerfactory_export_carries_the_table_joined_by_dgs_name(tmp_path):
    run_dir, _ = _run(tmp_path, _hub(), _pf_edit)
    (case,) = powerfactory_campus(run_dir, hours=[_hour(run_dir)])
    assert (case / CC.CSV).read_text() == PF_CSV
    table = pd.read_csv(case / CC.CSV, keep_default_na=False)
    names = pd.read_csv(case / DGS_NAMES_CSV, keep_default_na=False)
    genstat = names[names["dgs_class"] == "ElmGenstat"].set_index("pp_name")["dgs_name"]
    for r in table.itertuples():
        assert r.dgs_name == genstat[r.element], (
            r.element
        )  # the join is to what the DGS wrote
    manifest = json.loads((case / "manifest.json").read_text())
    assert CC.CSV in manifest["files"]
    note = manifest["converter_controls"]
    assert "no control attribute" in note and "owner decision I8" in note


NAMES = [
    "pp_table",
    "pp_index",
    "pp_name",
    "dgs_class",
    "dgs_name",
    "from_bus",
    "to_bus",
    "ckt",
]


def test_the_dgs_name_join_is_total():
    table = CC.converter_controls(three_modes())
    names = pd.DataFrame(
        [("sgen", 0, "B1", "ElmGenstat", "B1~a", None, None, None),
         ("sgen", 1, "B2", "ElmGenstat", "B2~b", None, None, None),
         ("sgen", 2, "B3", "ElmGenstat", "B3~c", None, None, None)],
        columns=NAMES,
    )  # fmt: skip
    out = CC.with_dgs_names(table, names).set_index("element")
    assert out["dgs_name"].to_dict() == {"B1": "B1~a", "B2": "B2~b", "B3": "B3~c"}
    assert "dgs_name" not in table.columns
    partial = names.copy()
    partial.loc[1, ["pp_table", "dgs_class"]] = ["load", "ElmLod"]
    with pytest.raises(ContractError, match=r"no ElmGenstat in the DGS.*\['B2'\]"):
        CC.with_dgs_names(table, partial)
