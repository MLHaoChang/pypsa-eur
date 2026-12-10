"""
DC 10: each converter's control mode (GFM droop / GFM VSM / GFL) and tuned
parameters reach PSCAD and PowerFactory in ``converter_controls.csv``, read
back here from the EMT pack, the campus bundle and the PowerFactory export.
The PSS/E REGFM records stay out of the .dyr (owner decision I8).
"""

import io
import json

import pandas as pd
import pytest

from gridspine.drivers.campus_study import powerfactory_campus
from gridspine.handoff import converter_controls as CC
from gridspine.handoff.campus_bundle import export_campus_bundle
from gridspine.handoff.emt_pack import write_emt_pack
from gridspine.ingest.campus import build_campus
from gridspine.readback.results import DGS_NAMES_CSV
from gridspine.schema.contracts import ContractError
from tests.gridspine.test_island_schema import vsm_bess
from tests.gridspine.test_island_sc import two_converters
from tests.gridspine.test_powerfactory_campus import _hour, run  # noqa: F401 (fixture)


def three_modes():
    """B1 GFM droop, B2 GFL (pq), B3 GFM VSM, all 20 MW / 22 MVA."""
    s = two_converters("gfl")
    units = s["campus"]["units"]
    b3 = dict(units["B1"], island=vsm_bess())
    b3["island"]["H_v_s"] = {"value": 5.5, "source": "datasheet"}
    units["B3"] = b3
    return build_campus(s)


def read(text) -> pd.DataFrame:
    return pd.read_csv(io.StringIO(text), keep_default_na=False).set_index("element")


def test_the_table_carries_each_converters_mode_and_its_island_values():
    camp = three_modes()
    t = read(CC.csv_text(camp))
    assert list(t.columns) == list(CC.COLUMNS[1:])
    assert t["mode"].to_dict() == {"B1": "GFM droop", "B2": "GFL", "B3": "GFM VSM"}
    assert t["control"].to_dict() == {"B1": "gfm_droop", "B2": "gfl_pq", "B3": "gfm_vsm"}
    held = camp.params.set_index(["element", "param"])
    for uid in ("B1", "B3"):
        for p in CC._CONTROL_FIELDS[t.at[uid, "control"]]:
            if p in CC.PARAMS:
                col = f"{p} [{CC.PARAMS[p]}]"
                assert float(t.at[uid, col]) == held.at[(uid, p), "value"], (uid, p)
                assert t.at[uid, f"{p} source"] == held.at[(uid, p), "source"], (uid, p)
    assert float(t.at["B3", "H_v_s [s]"]) == 5.5 and t.at["B3", "H_v_s source"] == "datasheet"
    assert float(t.at["B1", "droop_pct [%]"]) == 4.0 and float(t.at["B1", "i_max_pu [pu]"]) == 1.5
    # a parameter the mode does not use is empty, never zero
    assert t.at["B1", "H_v_s [s]"] == "" and t.at["B3", "tau_f_s [s]"] == ""
    assert (t.loc["B2", [c for c in t.columns if c.endswith("]") and "MW" not in c and "MVA" not in c]] == "").all()
    assert float(t.at["B2", "s_mva [MVA]"]) == 22.0 and float(t.at["B2", "p_mw [MW]"]) == 20.0


def test_a_converter_without_island_data_is_not_held():
    s = two_converters("gfl")
    del s["campus"]["units"]["B2"]["island"]
    t = read(CC.csv_text(build_campus(s)))
    assert t.at["B2", "mode"] == "not held" and t.at["B2", "control"] == ""


def test_a_gfm_parameter_the_campus_does_not_hold_is_refused():
    import dataclasses

    camp = three_modes()
    p = camp.params
    keep = ~((p["element"] == "B3") & (p["param"] == "H_v_s"))
    with pytest.raises(ContractError, match="B3: GFM VSM needs H_v_s"):
        CC.converter_controls(dataclasses.replace(camp, params=p[keep]))


def test_the_emt_pack_carries_the_table_hashed_and_named_in_its_readme(tmp_path):
    camp = three_modes()
    p = write_emt_pack(tmp_path, camp)
    on_disk = (p.path / CC.CSV).read_text()
    assert on_disk == CC.csv_text(camp)
    assert read(on_disk)["mode"].to_dict() == {"B1": "GFM droop", "B2": "GFL", "B3": "GFM VSM"}
    assert CC.CSV in p.manifest["files"]
    readme = (p.path / "README.md").read_text()
    assert CC.NOTE in readme and "I8" in readme


def test_the_bundle_keeps_regfm_out_of_the_dyr_and_says_why(tmp_path):
    camp = three_modes()
    rows = pd.DataFrame({"unit_id": ["B1", "B2", "B3"], "p_mw": [5.0, 10.0, 5.0], "status": [1, 1, 1]})
    b = export_campus_bundle(tmp_path, camp, rows, "h1")
    dyr = next(b.path.glob("*.dyr")).read_text()
    assert "REGFM" not in dyr
    readme = (b.path / "README.md").read_text()
    assert "## Converter control" in readme and "owner decision I8" in readme
    emt = read((b.path / "emt" / CC.CSV).read_text())
    assert emt["mode"].to_dict() == {"B1": "GFM droop", "B2": "GFL", "B3": "GFM VSM"}


def test_the_powerfactory_export_carries_the_table_joined_by_dgs_name(run):  # noqa: F811
    (case,) = powerfactory_campus(run, hours=[_hour(run)])
    t = pd.read_csv(case / CC.CSV, keep_default_na=False)
    assert list(t.columns) == ["element", "dgs_name", *CC.COLUMNS[1:]]
    names = pd.read_csv(case / DGS_NAMES_CSV, keep_default_na=False)
    genstat = names[names["dgs_class"] == "ElmGenstat"].set_index("pp_name")["dgs_name"]
    assert len(t) > 0
    for r in t.itertuples():
        assert r.dgs_name == genstat.get(r.element, ""), r.element
    manifest = json.loads((case / "manifest.json").read_text())
    assert CC.CSV in manifest["files"]
    assert "no control attribute" in manifest["converter_controls"] and "I8" in manifest["converter_controls"]


def test_with_dgs_names_leaves_a_converter_the_dgs_never_wrote_empty():
    table = CC.converter_controls(three_modes())
    names = pd.DataFrame([("sgen", 0, "B1", "ElmGenstat", "B1~dgs", None, None, None),
                          ("load", 0, "B2", "ElmLod", "B2~load", None, None, None)],
                         columns=["pp_table", "pp_index", "pp_name", "dgs_class", "dgs_name", "from_bus",
                                  "to_bus", "ckt"])
    out = CC.with_dgs_names(table, names).set_index("element")
    assert out["dgs_name"].to_dict() == {"B1": "B1~dgs", "B2": None, "B3": None}
    assert "dgs_name" not in table.columns
